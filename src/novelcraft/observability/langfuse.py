"""Optional Langfuse v3 tracing, span annotation, and Score recording.

Prompts stay versioned in Git and the Craft Registry; Langfuse is used strictly
for non-blocking trace observability, fallback/cost telemetry, and quality/eval Scores.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from novelcraft.config.settings import LangfuseConfig, resolve_secret

logger = logging.getLogger(__name__)


class ObservabilityManager:
    """Manages optional Langfuse v3 client lifecycle with guaranteed non-blocking fallback."""

    def __init__(self, config: LangfuseConfig | None = None) -> None:
        self._config = config or LangfuseConfig()
        self._client: Any | None = None

    @property
    def config(self) -> LangfuseConfig:
        return self._config

    def reconfigure(self, config: LangfuseConfig) -> None:
        self.flush()
        self._config = config
        self._client = None

    @property
    def enabled(self) -> bool:
        return self._config.is_configured()

    def _ensure_client(self) -> Any | None:
        if not self.enabled:
            return None
        if self._client is not None:
            return self._client
        try:
            secret = resolve_secret(self._config.secret_key_ref)
            if not secret or not self._config.public_key or not self._config.base_url:
                return None
            # Set env vars so Langfuse v3 singleton / CallbackHandler picks them up cleanly
            os.environ["LANGFUSE_PUBLIC_KEY"] = self._config.public_key
            os.environ["LANGFUSE_SECRET_KEY"] = secret
            os.environ["LANGFUSE_BASE_URL"] = self._config.base_url
            os.environ["LANGFUSE_HOST"] = self._config.base_url

            from langfuse import Langfuse

            self._client = Langfuse(
                public_key=self._config.public_key,
                secret_key=secret,
                host=self._config.base_url,
            )
            return self._client
        except Exception as exc:
            logger.warning("Langfuse initialization failed (continuing without tracing): %s", exc)
            return None

    def get_langchain_callbacks(
        self,
        *,
        trace_id: str | None = None,
        session_id: str | None = None,
        tags: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> list[Any]:
        """Return a Langfuse v3 LangChain CallbackHandler list when enabled, else empty list."""
        client = self._ensure_client()
        if client is None:
            return []
        try:
            from langfuse.langchain import CallbackHandler

            handler = CallbackHandler()
            # Attach optional context attributes safely if supported
            _ = (trace_id, session_id, tags, metadata)
            return [handler]
        except Exception as exc:
            logger.warning("Could not instantiate Langfuse CallbackHandler: %s", exc)
            return []

    def build_trace_url(self, trace_id: str | None) -> str | None:
        if not self.enabled or not trace_id or not self._config.base_url:
            return None
        base = self._config.base_url.rstrip("/")
        return f"{base}/trace/{trace_id}"

    @contextmanager
    def span(
        self,
        name: str,
        *,
        metadata: dict[str, Any] | None = None,
        input_data: Any = None,
    ) -> Iterator[dict[str, Any]]:
        """Non-blocking span context manager for Neo4j retrieval, ContextPacker, and fallback steps."""
        span_ctx: dict[str, Any] = {"name": name, "metadata": dict(metadata or {})}
        client = self._ensure_client()
        lf_span = None
        if client is not None:
            try:
                start_fn = getattr(client, "start_span", None)
                if callable(start_fn):
                    lf_span = start_fn(name=name, input=input_data, metadata=span_ctx["metadata"])
            except Exception as exc:
                logger.debug("Langfuse span start skipped: %s", exc)
        try:
            yield span_ctx
        finally:
            if lf_span is not None:
                try:
                    if hasattr(lf_span, "update"):
                        lf_span.update(metadata=span_ctx["metadata"], output=span_ctx.get("output"))
                    if hasattr(lf_span, "end"):
                        lf_span.end()
                except Exception as exc:
                    logger.debug("Langfuse span end skipped: %s", exc)

    def record_score(
        self,
        *,
        trace_id: str,
        name: str,
        value: float | str,
        comment: str = "",
    ) -> bool:
        """Record a Langfuse quality or eval Score (non-blocking)."""
        client = self._ensure_client()
        if client is None:
            return False
        try:
            score_fn = getattr(client, "create_score", None) or getattr(client, "score", None)
            if callable(score_fn):
                score_fn(trace_id=trace_id, name=name, value=value, comment=comment)
                return True
        except Exception as exc:
            logger.warning("Langfuse score push failed (ignored): %s", exc)
        return False

    def flush(self) -> None:
        if self._client is not None:
            try:
                self._client.flush()
            except Exception as exc:
                logger.debug("Langfuse flush failed (ignored): %s", exc)

    def test_connection(self) -> dict[str, Any]:
        if not self.enabled:
            return {
                "ok": False,
                "configured": False,
                "message": "Langfuse is not configured (set public key, secret key, and base URL).",
            }
        client = self._ensure_client()
        if client is None:
            return {"ok": False, "configured": True, "message": "Failed to initialize Langfuse client."}
        try:
            ok = bool(client.auth_check())
            return {
                "ok": ok,
                "configured": True,
                "base_url": self._config.base_url,
                "message": "Connected to Langfuse." if ok else "Langfuse authentication failed.",
            }
        except Exception as exc:
            return {
                "ok": False,
                "configured": True,
                "base_url": self._config.base_url,
                "message": f"Langfuse connection error: {exc}",
            }
