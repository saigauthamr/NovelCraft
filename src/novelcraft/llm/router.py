"""Semantic ModelRouter with multi-trigger automatic fallback, circuit breaker, and context re-packing."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from typing import Any, Literal, TypeVar

from langchain_core.messages import BaseMessage, HumanMessage
from pydantic import BaseModel, ValidationError

from novelcraft.domain.models import ModelSlotName, ModelTarget
from novelcraft.llm.providers import ProviderConfig, build_chat_model, build_embedding_model
from novelcraft.observability.langfuse import ObservabilityManager
from novelcraft.storage.sqlite import OperationalStore

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

FailureKind = Literal[
    "transport",
    "timeout",
    "rate_limit",
    "server_error",
    "schema_validation",
    "content_refusal",
    "unknown",
]

REFUSAL_FINISH_REASONS = {
    "content_filter",
    "safety",
    "prohibited_content",
    "recitation",
    "refusal",
    "blocked",
}

REFUSAL_PATTERNS = (
    re.compile(r"^\s*i(?:'m| am) sorry,?\s+(?:but\s+)?i can(?:'t|not)\s+(?:assist|help|fulfill|generate|write|comply)", re.I),
    re.compile(r"^\s*i can(?:'t|not)\s+(?:fulfill|comply with|generate|write)\s+this request", re.I),
    re.compile(r"^\s*as an ai(?:\s+language model)?,?\s+i (?:cannot|can't|am unable to)", re.I),
)


def classify_exception(exc: Exception) -> FailureKind:
    name = type(exc).__name__.lower()
    msg = str(exc).lower()
    status = getattr(exc, "status_code", None) or getattr(getattr(exc, "response", None), "status_code", None)
    if status == 429 or "rate limit" in msg or "429" in msg or "too many requests" in msg:
        return "rate_limit"
    if isinstance(exc, TimeoutError | asyncio.TimeoutError) or "timeout" in name or "timed out" in msg:
        return "timeout"
    if status is not None and 500 <= int(status) <= 599:
        return "server_error"
    if any(k in msg for k in ("connection refused", "connecterror", "failed to connect", "unreachable", "dns", "connection error")):
        return "transport"
    if any(k in msg for k in ("safety", "content_filter", "prohibited", "refusal", "blocked")):
        return "content_refusal"
    if isinstance(exc, ValidationError | json.JSONDecodeError):
        return "schema_validation"
    return "unknown"


def detect_content_refusal(text: str, response_metadata: dict[str, Any] | None = None) -> bool:
    meta = response_metadata or {}
    for key in ("finish_reason", "stop_reason", "block_reason"):
        val = str(meta.get(key) or "").lower()
        if val in REFUSAL_FINISH_REASONS:
            return True
    if meta.get("refusal"):
        return True
    stripped = (text or "").strip()
    if not stripped:
        return False
    # Only apply phrase heuristic to short meta-refusal responses so dialogue inside long scenes doesn't false-trigger
    if len(stripped) < 420:
        for pat in REFUSAL_PATTERNS:
            if pat.search(stripped):
                return True
    return False


class ModelRoutingError(RuntimeError):
    """Raised when every target in a Model Slot's Fallback Chain has failed."""

    def __init__(self, slot_name: str, attempts: list[dict[str, Any]]) -> None:
        self.slot_name = slot_name
        self.attempts = attempts
        summary = "; ".join(f"{a['provider_id']}/{a['model_id']} ({a['failure_kind']}: {a['error']})" for a in attempts)
        super().__init__(f"All targets exhausted for slot '{slot_name}': {summary}")


@dataclass
class RoutedResponse:
    content: str
    provider_id: str
    model_id: str
    slot_name: str
    attempt_index: int
    repacked_context: bool = False
    input_tokens: int | None = None
    output_tokens: int | None = None
    latency_ms: int = 0
    raw_metadata: dict[str, Any] = field(default_factory=dict)


class CircuitBreaker:
    """Short cooldown circuit breaker for flaky local or remote endpoints."""

    def __init__(self, failure_threshold: int = 3, cooldown_seconds: float = 60.0) -> None:
        self.failure_threshold = failure_threshold
        self.cooldown_seconds = cooldown_seconds
        self._failures: dict[str, int] = {}
        self._open_until: dict[str, float] = {}

    @staticmethod
    def _key(provider_id: str, model_id: str) -> str:
        return f"{provider_id}:{model_id}"

    def is_open(self, provider_id: str, model_id: str, now: float | None = None) -> bool:
        key = self._key(provider_id, model_id)
        until = self._open_until.get(key)
        if until is None:
            return False
        t = now if now is not None else time.monotonic()
        if t >= until:
            # Half-open: allow one probe attempt
            return False
        return True

    def record_success(self, provider_id: str, model_id: str) -> None:
        key = self._key(provider_id, model_id)
        self._failures.pop(key, None)
        self._open_until.pop(key, None)

    def record_failure(self, provider_id: str, model_id: str, now: float | None = None) -> None:
        key = self._key(provider_id, model_id)
        count = self._failures.get(key, 0) + 1
        self._failures[key] = count
        if count >= self.failure_threshold:
            t = now if now is not None else time.monotonic()
            self._open_until[key] = t + self.cooldown_seconds


def _extract_text_content(content: Any) -> str:
    """Normalize plain strings or LangChain multimodal content-block lists into clean text."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                block_type = str(item.get("type", "text")).lower()
                if block_type in ("thinking", "thought", "reasoning"):
                    continue
                if isinstance(item.get("text"), str):
                    parts.append(item["text"])
        return "".join(parts)
    return str(content) if content is not None else ""


def _extract_json_block(text: str) -> str:
    stripped = text.strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", stripped)
    if fence:
        return fence.group(1).strip()
    # Find outermost {...} or [...]
    start_obj = stripped.find("{")
    start_arr = stripped.find("[")
    starts = [i for i in (start_obj, start_arr) if i != -1]
    if not starts:
        return stripped
    start = min(starts)
    end = max(stripped.rfind("}"), stripped.rfind("]"))
    if end > start:
        return stripped[start : end + 1]
    return stripped


class ModelRouter:
    """Routes LangGraph step calls across semantic Model Slots with automatic fallback."""

    def __init__(
        self,
        *,
        providers: dict[str, ProviderConfig],
        slots: dict[tuple[str | None, str, str | None], list[ModelTarget]],
        store: OperationalStore | None = None,
        observability: ObservabilityManager | None = None,
        circuit_breaker: CircuitBreaker | None = None,
        chat_model_factory: Callable[[ProviderConfig, ModelTarget], Any] | None = None,
        embedding_model_factory: Callable[[ProviderConfig, ModelTarget], Any] | None = None,
        rate_limit_retry_delay_s: float = 0.25,
    ) -> None:
        self.providers = providers
        self.slots = slots
        self.store = store
        self.observability = observability or ObservabilityManager()
        self.circuit_breaker = circuit_breaker or CircuitBreaker()
        self._chat_factory = chat_model_factory or (lambda p, t: build_chat_model(p, t))
        self._emb_factory = embedding_model_factory or (lambda p, t: build_embedding_model(p, t))
        self.rate_limit_retry_delay_s = rate_limit_retry_delay_s

    @classmethod
    def from_store(
        cls,
        store: OperationalStore,
        observability: ObservabilityManager | None = None,
    ) -> ModelRouter:
        providers = {
            p["id"]: ProviderConfig(
                id=p["id"],
                name=p["name"],
                kind=p["kind"],
                base_url=p["base_url"],
                api_key_ref=p.get("api_key_ref"),
                default_headers=p.get("default_headers") or {},
                enabled=p["enabled"],
            )
            for p in store.list_providers(include_secret=True)
        }
        slots: dict[tuple[str | None, str, str | None], list[ModelTarget]] = {}
        for row in store.list_model_slots():
            key = (row["project_id"], row["slot_name"], row["node_override"])
            slots[key] = [ModelTarget.model_validate(item) for item in row["chain"]]
        return cls(providers=providers, slots=slots, store=store, observability=observability)

    def resolve_chain(
        self,
        slot_name: ModelSlotName,
        *,
        project_id: str | None = None,
        node_name: str | None = None,
    ) -> list[ModelTarget]:
        lookup_order: list[tuple[str | None, str, str | None]] = []
        if project_id and node_name:
            lookup_order.append((project_id, slot_name, node_name))
        if project_id:
            lookup_order.append((project_id, slot_name, None))
        if node_name:
            lookup_order.append((None, slot_name, node_name))
        lookup_order.append((None, slot_name, None))
        # Reviser inherits drafter if unconfigured
        if slot_name == "reviser":
            if project_id:
                lookup_order.append((project_id, "drafter", None))
            lookup_order.append((None, "drafter", None))

        for key in lookup_order:
            chain = self.slots.get(key)
            if chain:
                return list(chain)
        return []

    def _emit_event(
        self,
        on_event: Callable[[dict[str, Any]], None] | None,
        payload: dict[str, Any],
    ) -> None:
        if on_event is not None:
            try:
                on_event(payload)
            except Exception:
                logger.debug("on_event callback error ignored", exc_info=True)

    def _record_telemetry(self, **kwargs: Any) -> None:
        if self.store is not None:
            try:
                self.store.record_llm_event(**kwargs)
            except Exception:
                logger.debug("telemetry record error ignored", exc_info=True)

    async def ainvoke(
        self,
        slot_name: ModelSlotName,
        build_messages: Callable[[int], list[BaseMessage]],
        *,
        project_id: str | None = None,
        node_name: str | None = None,
        run_id: str | None = None,
        callbacks: list[Any] | None = None,
        on_event: Callable[[dict[str, Any]], None] | None = None,
    ) -> RoutedResponse:
        chain = self.resolve_chain(slot_name, project_id=project_id, node_name=node_name)
        if not chain:
            raise ModelRoutingError(slot_name, [{"provider_id": "-", "model_id": "-", "failure_kind": "unknown", "error": "No targets configured"}])

        attempts: list[dict[str, Any]] = []
        prev_context_window: int | None = None
        all_callbacks = list(callbacks or [])

        for idx, target in enumerate(chain):
            provider = self.providers.get(target.provider_id)
            if provider is None or not provider.enabled:
                attempts.append(
                    {"provider_id": target.provider_id, "model_id": target.model_id, "failure_kind": "transport", "error": "Provider missing or disabled"}
                )
                continue

            if self.circuit_breaker.is_open(target.provider_id, target.model_id):
                attempts.append(
                    {"provider_id": target.provider_id, "model_id": target.model_id, "failure_kind": "transport", "error": "Circuit breaker open"}
                )
                continue

            repacked = prev_context_window is not None and target.context_window < prev_context_window
            prev_context_window = target.context_window
            messages = build_messages(target.context_window)

            max_local_tries = 2  # allow 1 brief retry on 429 rate limit before failing over
            for local_try in range(max_local_tries):
                started = time.perf_counter()
                try:
                    with self.observability.span(
                        f"router.{slot_name}.{node_name or 'invoke'}",
                        metadata={
                            "slot": slot_name,
                            "provider_id": target.provider_id,
                            "model_id": target.model_id,
                            "attempt_index": idx,
                            "repacked_context": repacked,
                        },
                    ):
                        model = self._chat_factory(provider, target)
                        cfg = {"callbacks": all_callbacks} if all_callbacks else None
                        resp = await model.ainvoke(messages, config=cfg) if cfg else await model.ainvoke(messages)
                        latency_ms = int((time.perf_counter() - started) * 1000)

                        text = _extract_text_content(resp.content)
                        meta = dict(getattr(resp, "response_metadata", {}) or {})
                        usage = dict(getattr(resp, "usage_metadata", {}) or {})

                        if detect_content_refusal(text, meta):
                            raise RuntimeError("content_refusal: model refused creative prompt")

                        self.circuit_breaker.record_success(target.provider_id, target.model_id)
                        self._record_telemetry(
                            run_id=run_id,
                            project_id=project_id,
                            slot_name=slot_name,
                            node_name=node_name,
                            provider_id=target.provider_id,
                            model_id=target.model_id,
                            attempt_index=idx,
                            status="success",
                            repacked_context=repacked,
                            input_tokens=usage.get("input_tokens"),
                            output_tokens=usage.get("output_tokens"),
                            latency_ms=latency_ms,
                        )
                        return RoutedResponse(
                            content=text,
                            provider_id=target.provider_id,
                            model_id=target.model_id,
                            slot_name=slot_name,
                            attempt_index=idx,
                            repacked_context=repacked,
                            input_tokens=usage.get("input_tokens"),
                            output_tokens=usage.get("output_tokens"),
                            latency_ms=latency_ms,
                            raw_metadata=meta,
                        )
                except Exception as exc:
                    latency_ms = int((time.perf_counter() - started) * 1000)
                    failure_kind = classify_exception(exc)
                    if failure_kind == "rate_limit" and local_try == 0:
                        await asyncio.sleep(self.rate_limit_retry_delay_s)
                        continue
                    if failure_kind in ("transport", "timeout", "server_error"):
                        self.circuit_breaker.record_failure(target.provider_id, target.model_id)

                    next_target = chain[idx + 1] if idx + 1 < len(chain) else None
                    self._record_telemetry(
                        run_id=run_id,
                        project_id=project_id,
                        slot_name=slot_name,
                        node_name=node_name,
                        provider_id=target.provider_id,
                        model_id=target.model_id,
                        attempt_index=idx,
                        status="fallback" if next_target else "failed",
                        failure_kind=failure_kind,
                        fallback_to_model=(f"{next_target.provider_id}/{next_target.model_id}" if next_target else None),
                        repacked_context=repacked,
                        latency_ms=latency_ms,
                        error_detail=str(exc)[:500],
                    )
                    if next_target:
                        self._emit_event(
                            on_event,
                            {
                                "type": "model.fallback",
                                "slot": slot_name,
                                "node": node_name,
                                "failed_model": f"{target.provider_id}/{target.model_id}",
                                "failure_kind": failure_kind,
                                "replacement_model": f"{next_target.provider_id}/{next_target.model_id}",
                                "will_repack_context": next_target.context_window < target.context_window,
                            },
                        )
                    attempts.append(
                        {
                            "provider_id": target.provider_id,
                            "model_id": target.model_id,
                            "failure_kind": failure_kind,
                            "error": str(exc)[:300],
                        }
                    )
                    break

        raise ModelRoutingError(slot_name, attempts)

    async def astream(
        self,
        slot_name: ModelSlotName,
        build_messages: Callable[[int], list[BaseMessage]],
        *,
        project_id: str | None = None,
        node_name: str | None = None,
        run_id: str | None = None,
        callbacks: list[Any] | None = None,
        on_event: Callable[[dict[str, Any]], None] | None = None,
    ) -> AsyncIterator[str]:
        """Stream tokens from the highest-priority working target, falling back if a target fails before emitting."""
        chain = self.resolve_chain(slot_name, project_id=project_id, node_name=node_name)
        if not chain:
            raise ModelRoutingError(slot_name, [{"provider_id": "-", "model_id": "-", "failure_kind": "unknown", "error": "No targets configured"}])

        attempts: list[dict[str, Any]] = []
        prev_ctx: int | None = None

        for idx, target in enumerate(chain):
            provider = self.providers.get(target.provider_id)
            if provider is None or not provider.enabled or self.circuit_breaker.is_open(target.provider_id, target.model_id):
                continue

            repacked = prev_ctx is not None and target.context_window < prev_ctx
            prev_ctx = target.context_window
            messages = build_messages(target.context_window)
            started = time.perf_counter()
            emitted_any = False
            buffer: list[str] = []

            try:
                model = self._chat_factory(provider, target)
                cfg = {"callbacks": callbacks} if callbacks else None
                stream_iter = model.astream(messages, config=cfg) if cfg else model.astream(messages)
                async for chunk in stream_iter:
                    piece = _extract_text_content(chunk.content)
                    if not piece:
                        continue
                    buffer.append(piece)
                    if not emitted_any and len("".join(buffer)) >= 200:
                        if detect_content_refusal("".join(buffer)):
                            raise RuntimeError("content_refusal: model refused creative prompt")
                        emitted_any = True
                        yield "".join(buffer)
                        buffer.clear()
                    elif emitted_any:
                        yield piece

                if buffer:
                    tail = "".join(buffer)
                    if not emitted_any and detect_content_refusal(tail):
                        raise RuntimeError("content_refusal: model refused creative prompt")
                    yield tail

                self.circuit_breaker.record_success(target.provider_id, target.model_id)
                self._record_telemetry(
                    run_id=run_id,
                    project_id=project_id,
                    slot_name=slot_name,
                    node_name=node_name,
                    provider_id=target.provider_id,
                    model_id=target.model_id,
                    attempt_index=idx,
                    status="success",
                    repacked_context=repacked,
                    latency_ms=int((time.perf_counter() - started) * 1000),
                )
                return
            except Exception as exc:
                if emitted_any:
                    raise
                fk = classify_exception(exc)
                if fk in ("transport", "timeout", "server_error"):
                    self.circuit_breaker.record_failure(target.provider_id, target.model_id)
                next_target = chain[idx + 1] if idx + 1 < len(chain) else None
                if next_target:
                    self._emit_event(
                        on_event,
                        {
                            "type": "model.fallback",
                            "slot": slot_name,
                            "node": node_name,
                            "failed_model": f"{target.provider_id}/{target.model_id}",
                            "failure_kind": fk,
                            "replacement_model": f"{next_target.provider_id}/{next_target.model_id}",
                            "will_repack_context": next_target.context_window < target.context_window,
                        },
                    )
                attempts.append({"provider_id": target.provider_id, "model_id": target.model_id, "failure_kind": fk, "error": str(exc)[:300]})

        raise ModelRoutingError(slot_name, attempts)

    async def ainvoke_structured(
        self,
        slot_name: ModelSlotName,
        schema: type[T],
        build_messages: Callable[[int], list[BaseMessage]],
        *,
        max_schema_retries: int = 2,
        project_id: str | None = None,
        node_name: str | None = None,
        run_id: str | None = None,
        callbacks: list[Any] | None = None,
        on_event: Callable[[dict[str, Any]], None] | None = None,
    ) -> tuple[T, RoutedResponse]:
        """Invoke expecting strict JSON conforming to ``schema``, repairing N times before falling back."""
        chain = self.resolve_chain(slot_name, project_id=project_id, node_name=node_name)
        if not chain:
            raise ModelRoutingError(slot_name, [{"provider_id": "-", "model_id": "-", "failure_kind": "unknown", "error": "No targets configured"}])

        attempts: list[dict[str, Any]] = []
        prev_ctx: int | None = None

        for idx, target in enumerate(chain):
            provider = self.providers.get(target.provider_id)
            if provider is None or not provider.enabled or self.circuit_breaker.is_open(target.provider_id, target.model_id):
                continue

            repacked = prev_ctx is not None and target.context_window < prev_ctx
            prev_ctx = target.context_window
            base_messages = list(build_messages(target.context_window))
            schema_hint = (
                f"\n\nRespond ONLY with valid JSON matching this JSON Schema:\n"
                f"{json.dumps(schema.model_json_schema())}"
            )
            messages = list(base_messages)
            messages.append(HumanMessage(content=schema_hint))

            last_err: Exception | None = None
            for repair_try in range(max_schema_retries + 1):
                started = time.perf_counter()
                try:
                    model = self._chat_factory(provider, target)
                    cfg = {"callbacks": callbacks} if callbacks else None
                    resp = await model.ainvoke(messages, config=cfg) if cfg else await model.ainvoke(messages)
                    latency_ms = int((time.perf_counter() - started) * 1000)
                    text = _extract_text_content(resp.content)
                    meta = dict(getattr(resp, "response_metadata", {}) or {})
                    if detect_content_refusal(text, meta):
                        raise RuntimeError("content_refusal: model refused structured prompt")

                    extracted = _extract_json_block(text)
                    parsed = schema.model_validate_json(extracted)

                    self.circuit_breaker.record_success(target.provider_id, target.model_id)
                    self._record_telemetry(
                        run_id=run_id,
                        project_id=project_id,
                        slot_name=slot_name,
                        node_name=node_name,
                        provider_id=target.provider_id,
                        model_id=target.model_id,
                        attempt_index=idx,
                        status="success",
                        repacked_context=repacked,
                        latency_ms=latency_ms,
                    )
                    return parsed, RoutedResponse(
                        content=text,
                        provider_id=target.provider_id,
                        model_id=target.model_id,
                        slot_name=slot_name,
                        attempt_index=idx,
                        repacked_context=repacked,
                        latency_ms=latency_ms,
                        raw_metadata=meta,
                    )
                except (ValidationError, json.JSONDecodeError) as exc:
                    last_err = exc
                    if repair_try < max_schema_retries:
                        messages.append(
                            HumanMessage(
                                content=f"Your JSON failed schema validation: {exc}. Return ONLY corrected valid JSON."
                            )
                        )
                        continue
                    break
                except Exception as exc:
                    last_err = exc
                    fk = classify_exception(exc)
                    if fk in ("transport", "timeout", "server_error"):
                        self.circuit_breaker.record_failure(target.provider_id, target.model_id)
                    break

            fk = classify_exception(last_err) if last_err else "schema_validation"
            next_target = chain[idx + 1] if idx + 1 < len(chain) else None
            self._record_telemetry(
                run_id=run_id,
                project_id=project_id,
                slot_name=slot_name,
                node_name=node_name,
                provider_id=target.provider_id,
                model_id=target.model_id,
                attempt_index=idx,
                status="fallback" if next_target else "failed",
                failure_kind=fk,
                fallback_to_model=(f"{next_target.provider_id}/{next_target.model_id}" if next_target else None),
                repacked_context=repacked,
                error_detail=str(last_err)[:500] if last_err else None,
            )
            if next_target:
                self._emit_event(
                    on_event,
                    {
                        "type": "model.fallback",
                        "slot": slot_name,
                        "node": node_name,
                        "failed_model": f"{target.provider_id}/{target.model_id}",
                        "failure_kind": fk,
                        "replacement_model": f"{next_target.provider_id}/{next_target.model_id}",
                        "will_repack_context": next_target.context_window < target.context_window,
                    },
                )
            attempts.append(
                {"provider_id": target.provider_id, "model_id": target.model_id, "failure_kind": fk, "error": str(last_err)[:300]}
            )

        raise ModelRoutingError(slot_name, attempts)

    async def aembed_texts(
        self,
        texts: list[str],
        *,
        project_id: str | None = None,
    ) -> list[list[float]] | None:
        """Compute embeddings via the 'embedding' slot, returning None cleanly when disabled."""
        chain = self.resolve_chain("embedding", project_id=project_id)
        if not chain or not texts:
            return None
        for target in chain:
            if target.model_id.lower() == "disabled":
                return None
            provider = self.providers.get(target.provider_id)
            if provider is None or not provider.enabled:
                continue
            try:
                emb = self._emb_factory(provider, target)
                if hasattr(emb, "aembed_documents"):
                    return await emb.aembed_documents(texts)
                return await asyncio.to_thread(emb.embed_documents, texts)
            except Exception as exc:
                logger.warning("Embedding target %s/%s failed, trying fallback: %s", target.provider_id, target.model_id, exc)
                continue
        return None
