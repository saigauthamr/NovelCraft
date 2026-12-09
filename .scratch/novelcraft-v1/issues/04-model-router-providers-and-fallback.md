# 04 · ModelRouter, Native Provider Adapters & Automatic Fallback

Status: ready-for-agent
Blocked by: 01
Spec: `.scratch/novelcraft-v1/spec.md` (Sections 5, 5.4), `docs/adr/0004-native-langchain-adapters-and-semantic-model-routing.md`, `docs/adr/0007-optional-langfuse-observability-and-docker-first-packaging.md`

## Goal

Build the provider abstraction, `ModelRouter`, and optional Langfuse v3 observability adapter supporting OpenRouter, Gemini, OpenAI, Anthropic, Ollama, LMStudio, and arbitrary OpenAI-compatible endpoints across the six semantic Model Slots, with resilient automatic fallback, circuit breaker, local model discovery, and telemetry.

## Scope

- Implement `novelcraft.observability`: optional **Langfuse v3** integration (`langfuse.langchain.CallbackHandler` factory, `@observe` span wrappers, trace-URL helper, and Score recording helper) that activates when `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` / `LANGFUSE_BASE_URL` are configured, degrades cleanly to a zero-overhead no-op when unset, and catches/logs export errors so Langfuse downtime never fails a run.
- Implement native LangChain adapters (`langchain-anthropic`, `langchain-google-genai`, `langchain-openai` for OpenAI/OpenRouter/LMStudio/custom-compat, `langchain-ollama`) plus embedding client factory (`disabled` supported), including Docker-aware default presets (`host.docker.internal:11434` / `host.docker.internal:1234/v1` when running inside a container).
- Implement 6 semantic Model Slots (`planner`, `drafter`, `critic`, `reviser` inheriting `drafter` by default, `extractor`, `embedding`) with resolution order: Project node override → Project slot → Global node override → Global slot.
- Implement `ModelRouter.invoke` / `stream` / `invoke_structured` walking the ordered Fallback Chain:
  - Transport/timeout/429 (brief jittered retry)/5xx/connection-refused fallback.
  - Structured-output Pydantic validation repair loop (default 2 retries) before falling back.
  - Content/safety refusal detection (finish reasons + refusal classifier) triggering fallback.
  - Per-target circuit breaker with configurable cooldown and half-open probe.
  - Dynamic context-repack callback hook (`build_messages(context_window)`) invoked before each fallback attempt.
- Implement provider health check & model discovery (`GET /api/tags` for Ollama, `GET /v1/models` for LMStudio/OpenAI-compatible/OpenRouter) plus Langfuse connection test helper (`auth_check`).
- Persist all attempts, token counts, latencies, and fallback transitions to SQLite `llm_events`, record fallback/repack attributes on the active Langfuse span when enabled, and emit callback events for SSE streaming.

## Acceptance Criteria

- Unit tests with deterministic fake provider clients verify fallback for every failure class (connection refused, timeout, 429, 5xx, schema exhaustion, content refusal), circuit-breaker skipping/recovery, and context-window re-packing invocation on fallback.
- Unit tests verify `novelcraft.observability` runs as a clean no-op when unconfigured, emits expected callback/span/score calls when mocked-enabled, and swallows simulated Langfuse transport failures without breaking router calls.
- Provider discovery helpers cleanly parse Ollama `/api/tags` and OpenAI-compatible `/v1/models` responses and return structured errors when unreachable.
