"""Async workflow RunManager with SSE replay buffering, interrupt/resume, and cancellation."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

from langgraph.types import Command

from novelcraft.domain.models import new_id
from novelcraft.graphs import (
    GraphRuntime,
    build_adopt_sync_graph,
    build_chapter_review_graph,
    build_edit_learning_graph,
    build_interactive_lab_graph,
    build_planning_graph,
    build_scene_pipeline_graph,
)

logger = logging.getLogger(__name__)

GRAPH_BUILDERS = {
    "scene_pipeline": build_scene_pipeline_graph,
    "chapter_review": build_chapter_review_graph,
    "planning": build_planning_graph,
    "interactive_lab": build_interactive_lab_graph,
    "adopt_sync": build_adopt_sync_graph,
    "edit_learning": build_edit_learning_graph,
}


@dataclass
class RunSession:
    run_id: str
    thread_id: str
    project_id: str
    graph_name: str
    events: list[dict[str, Any]] = field(default_factory=list)
    subscribers: list[asyncio.Queue[dict[str, Any] | None]] = field(default_factory=list)
    task: asyncio.Task[Any] | None = None
    done: bool = False

    def publish(self, event: dict[str, Any]) -> None:
        self.events.append(event)
        for q in list(self.subscribers):
            q.put_nowait(event)

    def close_subscribers(self) -> None:
        self.done = True
        for q in list(self.subscribers):
            q.put_nowait(None)


class RunManager:
    """Manages async LangGraph executions, SSE fan-out, cancellation, and reconnect replay."""

    def __init__(self) -> None:
        self._sessions: dict[str, RunSession] = {}

    def get_session(self, run_id: str) -> RunSession | None:
        return self._sessions.get(run_id)

    def start_run(
        self,
        *,
        runtime: GraphRuntime,
        graph_name: str,
        input_data: dict[str, Any],
        thread_id: str | None = None,
    ) -> dict[str, Any]:
        if graph_name not in GRAPH_BUILDERS:
            raise ValueError(f"Unknown graph '{graph_name}'. Valid: {sorted(GRAPH_BUILDERS)}")

        run_id = new_id("run")
        tid = thread_id or new_id("th")
        trace_url = runtime.observability.build_trace_url(run_id)

        run_row = runtime.store.upsert_run(
            run_id=run_id,
            thread_id=tid,
            project_id=runtime.project_id,
            graph_name=graph_name,
            status="running",
            input_data=input_data,
            langfuse_trace_id=run_id if runtime.observability.enabled else None,
            langfuse_trace_url=trace_url,
        )

        session = RunSession(
            run_id=run_id,
            thread_id=tid,
            project_id=runtime.project_id,
            graph_name=graph_name,
        )
        self._sessions[run_id] = session
        runtime.event_sink = session.publish

        payload = {**input_data, "run_id": run_id}
        session.task = asyncio.create_task(self._execute(runtime, session, payload))
        return run_row

    def resume_run(
        self,
        *,
        runtime: GraphRuntime,
        run_id: str,
        resume_payload: dict[str, Any],
    ) -> dict[str, Any]:
        run_row = runtime.store.get_run(run_id)
        if run_row is None:
            raise KeyError(f"Run '{run_id}' not found")

        session = self._sessions.get(run_id)
        if session is None:
            session = RunSession(
                run_id=run_id,
                thread_id=run_row["thread_id"],
                project_id=run_row["project_id"],
                graph_name=run_row["graph_name"],
            )
            self._sessions[run_id] = session
        else:
            session.done = False

        runtime.event_sink = session.publish
        updated = runtime.store.upsert_run(
            run_id=run_id,
            thread_id=session.thread_id,
            project_id=session.project_id,
            graph_name=session.graph_name,
            status="running",
            interrupt_data=None,
        )
        session.task = asyncio.create_task(self._execute(runtime, session, Command(resume=resume_payload)))
        return updated

    async def cancel_run(self, runtime: GraphRuntime, run_id: str) -> bool:
        session = self._sessions.get(run_id)
        if session and session.task and not session.task.done():
            session.task.cancel()
            try:
                await session.task
            except asyncio.CancelledError:
                pass
            return True
        run_row = runtime.store.get_run(run_id)
        if run_row and run_row["status"] in ("running", "interrupted"):
            runtime.store.upsert_run(
                run_id=run_id,
                thread_id=run_row["thread_id"],
                project_id=run_row["project_id"],
                graph_name=run_row["graph_name"],
                status="cancelled",
            )
            return True
        return False

    async def _execute(self, runtime: GraphRuntime, session: RunSession, invoke_arg: Any) -> None:
        builder = GRAPH_BUILDERS[session.graph_name]
        graph = builder(runtime)
        cfg = runtime.build_config(
            thread_id=session.thread_id,
            run_id=session.run_id,
            graph_name=session.graph_name,
        )
        try:
            result = await graph.ainvoke(invoke_arg, config=cfg)
            if isinstance(result, dict) and "__interrupt__" in result and result["__interrupt__"]:
                interrupt_val = result["__interrupt__"][0].value
                clean_state = {k: v for k, v in result.items() if k != "__interrupt__"}
                runtime.store.upsert_run(
                    run_id=session.run_id,
                    thread_id=session.thread_id,
                    project_id=session.project_id,
                    graph_name=session.graph_name,
                    status="interrupted",
                    output_data=clean_state,
                    interrupt_data=interrupt_val,
                )
                session.publish({"type": "interrupt.required", "run_id": session.run_id, "payload": interrupt_val})
            else:
                clean_out = result if isinstance(result, dict) else {"result": result}
                runtime.store.upsert_run(
                    run_id=session.run_id,
                    thread_id=session.thread_id,
                    project_id=session.project_id,
                    graph_name=session.graph_name,
                    status="completed",
                    output_data=clean_out,
                    interrupt_data=None,
                )
                session.publish({"type": "run.completed", "run_id": session.run_id, "output": clean_out})
        except asyncio.CancelledError:
            runtime.store.upsert_run(
                run_id=session.run_id,
                thread_id=session.thread_id,
                project_id=session.project_id,
                graph_name=session.graph_name,
                status="cancelled",
            )
            session.publish({"type": "run.cancelled", "run_id": session.run_id})
            raise
        except Exception as exc:
            logger.exception("Workflow run %s (%s) failed", session.run_id, session.graph_name)
            runtime.store.upsert_run(
                run_id=session.run_id,
                thread_id=session.thread_id,
                project_id=session.project_id,
                graph_name=session.graph_name,
                status="error",
                error_message=str(exc),
            )
            session.publish({"type": "run.error", "run_id": session.run_id, "error": str(exc)})
        finally:
            runtime.observability.flush()
            session.close_subscribers()

    async def subscribe(self, run_id: str) -> AsyncIterator[dict[str, Any]]:
        session = self._sessions.get(run_id)
        if session is None:
            return
        # Replay all buffered events first for browser-refresh resilience
        replayed = len(session.events)
        for ev in list(session.events):
            yield ev
        if session.done:
            return
        q: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        session.subscribers.append(q)
        try:
            # Emit any events appended between replay snapshot and subscription registration
            for ev in session.events[replayed:]:
                yield ev
            while True:
                item = await q.get()
                if item is None:
                    break
                yield item
        finally:
            if q in session.subscribers:
                session.subscribers.remove(q)
