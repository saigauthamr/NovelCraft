"""Shared GraphRuntime dependency container and LangGraph checkpointer wiring."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from novelcraft.context.packer import ContextPacker
from novelcraft.craft.registry import CraftRegistry
from novelcraft.llm.router import ModelRouter
from novelcraft.observability.langfuse import ObservabilityManager
from novelcraft.storage.markdown import MarkdownProjectStore
from novelcraft.storage.sqlite import OperationalStore


@dataclass
class GraphRuntime:
    """Shared runtime injected into every specialist LangGraph workflow."""

    project_id: str
    kb: Any
    md_store: MarkdownProjectStore
    store: OperationalStore
    router: ModelRouter
    craft_registry: CraftRegistry
    packer: ContextPacker
    checkpointer: Any
    observability: ObservabilityManager = field(default_factory=ObservabilityManager)
    git_auto_commit: bool = False
    auto_approve_minor: bool = False
    max_auto_revisions: int = 2
    event_sink: Callable[[dict[str, Any]], None] | None = None

    def emit(self, event: dict[str, Any]) -> None:
        if self.event_sink is not None:
            self.event_sink(event)

    def build_config(
        self,
        *,
        thread_id: str,
        run_id: str,
        graph_name: str,
        extra_metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        meta = {
            "project_id": self.project_id,
            "run_id": run_id,
            "graph_name": graph_name,
            **(extra_metadata or {}),
        }
        callbacks = self.observability.get_langchain_callbacks(
            trace_id=run_id,
            session_id=thread_id,
            tags=[graph_name, self.project_id],
            metadata=meta,
        )
        cfg: dict[str, Any] = {
            "configurable": {"thread_id": thread_id},
            "metadata": meta,
        }
        if callbacks:
            cfg["callbacks"] = callbacks
        return cfg
