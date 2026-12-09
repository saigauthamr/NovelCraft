# Native LangChain Provider Adapters and Semantic Model Routing

Status: accepted

NovelCraft wraps official LangChain provider packages (`langchain-anthropic`, `langchain-google-genai`, `langchain-openai` for OpenAI, OpenRouter, LMStudio, and custom OpenAI-compatible endpoints, plus `langchain-ollama`) behind a single `ModelRouter` organized around six semantic Model Slots (`planner`, `drafter`, `critic`, `reviser`, `extractor`, `embedding`) with optional per-node overrides. Automatic fallback advances down a slot's ordered Fallback Chain not only on transport, timeout, 429, and 5xx errors, but also on structured-output validation exhaustion and detected safety/content refusals—accompanied by a short circuit-breaker cooldown and automatic context-budget re-packing when falling back to a smaller-context model.

## Considered Options

- **`litellm` as a single universal adapter**: Reduces provider imports, but introduces translation quirks with LangChain structured outputs, prompt caching, and provider-specific streaming semantics.
- **Fallback on transport/rate-limit errors only**: Misses two of the most common failure modes in fiction workflows—malformed JSON from local models during extraction and overzealous content refusals on battle, war, or romance scenes.
- **Flat `fast`/`creative`/`reasoning` model tiers**: Blurs the distinct requirements of strict-JSON extraction, analytical continuity critique, and voice-faithful prose drafting.

## Consequences

- Every fallback event (failed target, reason category, replacement target, and any context re-packing) is persisted in SQLite telemetry and streamed to the UI so model usage stays transparent.
- Provider credentials live strictly in environment variables or app-local config (`~/.novelcraft/`), never inside a Project's Git-tracked folder.
