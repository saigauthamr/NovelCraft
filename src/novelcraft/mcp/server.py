"""NovelCraft MCP Server (MCP SDK v2 / MCPServer).

Exposes NovelCraft's DozerDB/Neo4j Hybrid GraphRAG, point-in-time continuity engine,
3-layer Voice Profile, deterministic prose checkers, model-aware ContextPacker, and
interrupt-gated LangGraph workflows to any MCP client (Claude Code, Codex, Antigravity,
Cursor, Gemini CLI, OpenCode).
"""

from __future__ import annotations

import json
from typing import Any

from mcp.server.mcpserver import MCPServer

from novelcraft import __version__
from novelcraft.config import AppSettings
from novelcraft.domain import Promise
from novelcraft.service import NovelCraftService


def create_mcp_server(
    service: NovelCraftService | None = None,
    settings: AppSettings | None = None,
) -> MCPServer:
    """Create and configure the NovelCraft MCPServer instance."""
    svc = service or NovelCraftService(settings=settings)
    mcp = MCPServer(
        name="NovelCraft",
        title="NovelCraft — Story Bible, Continuity & LangGraph Engine",
        version=__version__,
        instructions=(
            "NovelCraft manages long-form novel continuity in DozerDB/Neo4j alongside "
            "fiction-craft-skills Markdown repositories. Always respect human approval gates "
            "returned by `novelcraft_start_workflow` before calling `novelcraft_resume_run`."
        ),
    )

    # ------------------------------------------------------------------ Health & Projects
    @mcp.tool()
    def novelcraft_health() -> dict[str, Any]:
        """Check NovelCraft runtime status, DozerDB/Neo4j isolation mode, Craft Registry, and Langfuse."""
        return svc.health()

    @mcp.tool()
    def novelcraft_list_projects() -> list[dict[str, Any]]:
        """List all registered NovelCraft story projects."""
        return svc.list_projects()

    @mcp.tool()
    def novelcraft_create_project(
        title: str,
        root_path: str | None = None,
        git_auto_commit: bool = False,
        auto_approve_minor: bool = False,
    ) -> dict[str, Any]:
        """Create and scaffold a new NovelCraft story project with a dedicated DozerDB database."""
        return svc.create_project(
            title=title,
            root_path=root_path,
            git_auto_commit=git_auto_commit,
            auto_approve_minor=auto_approve_minor,
        )

    @mcp.tool()
    def novelcraft_attach_project(
        title: str,
        root_path: str,
        git_auto_commit: bool = False,
    ) -> dict[str, Any]:
        """Attach an existing Markdown or fiction-craft-skills story folder on disk."""
        return svc.attach_project(title=title, root_path=root_path, git_auto_commit=git_auto_commit)

    @mcp.tool()
    def novelcraft_story_next(project: str) -> dict[str, Any]:
        """Run the zero-LLM deterministic project inspector (`story-next`) for a project ID or slug."""
        return svc.story_next(project)

    @mcp.tool()
    def novelcraft_sync_scan(project: str) -> list[dict[str, Any]]:
        """Scan a project's Markdown files for SHA-256 hash drift since the last Neo4j sync."""
        return svc.sync_scan(project)

    # ------------------------------------------------------------------ Story Bible, Continuity & Hybrid GraphRAG
    @mcp.tool()
    async def novelcraft_kb_search(project: str, query: str, limit: int = 8) -> list[dict[str, Any]]:
        """Run Hybrid GraphRAG search (Neo4j HNSW cosine vector + Lucene full-text) across entities & scenes."""
        return await svc.kb_search(project, query, limit=limit)

    @mcp.tool()
    def novelcraft_kb_continuity(project: str, scene_seq: int = 999999) -> list[dict[str, Any]]:
        """Return deterministic point-in-time StateAssertions valid as of `scene_seq`."""
        return svc.get_continuity(project, scene_seq=scene_seq)

    @mcp.tool()
    def novelcraft_kb_entities(project: str, kind: str | None = None) -> list[dict[str, Any]]:
        """List Story Bible entities (optionally filtered by Character, Location, Faction, Item, WorldRule, Event)."""
        return svc.list_entities(project, kind=kind)

    @mcp.tool()
    async def novelcraft_kb_upsert_entity(
        project: str,
        kind: str,
        name: str,
        summary: str,
        aliases: list[str] | None = None,
    ) -> dict[str, Any]:
        """Create or update a Story Bible entity in Neo4j (automatically computing HNSW embeddings if enabled)."""
        return await svc.upsert_entity(project, kind=kind, name=name, summary=summary, aliases=aliases)

    @mcp.tool()
    def novelcraft_kb_promises(project: str, status: str | None = None) -> list[dict[str, Any]]:
        """List narrative Promises from the Promise Ledger (filterable by planned/planted/advancing/paid/dropped)."""
        return svc.list_promises(project, status=status)

    @mcp.tool()
    def novelcraft_kb_upsert_promise(
        project: str,
        code: str,
        description: str,
        status: str = "planted",
        planted_in: str = "",
        advances: str = "",
        payoff: str = "",
    ) -> dict[str, Any]:
        """Create or update a Promise in Neo4j and sync `work/spec/promise-ledger.md`."""
        proj = svc.resolve_project(project)
        return svc.upsert_promise(
            project,
            Promise(
                project_id=proj["id"],
                code=code,
                description=description,
                status=status,  # type: ignore[arg-type]
                planted_in=planted_in,
                advances=advances,
                payoff=payoff,
            ),
        )

    @mcp.tool()
    def novelcraft_kb_voice(project: str) -> dict[str, Any]:
        """Return the project's 3-layer Voice Profile (Voice Sheet, Learned Style Rules, Style Exemplars)."""
        return svc.get_voice(project)

    # ------------------------------------------------------------------ Chapters, Scenes, Checkers & ContextPacker
    @mcp.tool()
    def novelcraft_list_chapters_and_scenes(project: str) -> dict[str, Any]:
        """List all Chapters and ordered Scenes for a project."""
        return {
            "chapters": svc.list_chapters(project),
            "scenes": svc.list_scenes(project),
        }

    @mcp.tool()
    def novelcraft_check_prose(prose: str, project: str | None = None) -> dict[str, Any]:
        """Run zero-LLM deterministic prose habit counter and vocabulary/surface checks on a draft."""
        return svc.check_prose(prose, project_ref=project)

    @mcp.tool()
    async def novelcraft_pack_context(
        project: str,
        rough_draft: str = "",
        scene_id: str | None = None,
        stage: str = "story-draft",
        context_window: int = 128000,
    ) -> dict[str, Any]:
        """Build the 3-tier model-aware GraphRAG + Vector + Voice context bundle and manifest for drafting/review."""
        return await svc.pack_context(
            project,
            scene_id=scene_id,
            rough_draft=rough_draft,
            stage=stage,
            context_window=context_window,
        )

    # ------------------------------------------------------------------ LangGraph Workflows (Interrupt-Gated)
    @mcp.tool()
    async def novelcraft_start_workflow(
        project: str,
        graph_name: str,
        input_data: dict[str, Any],
        thread_id: str | None = None,
    ) -> dict[str, Any]:
        """Start a NovelCraft LangGraph workflow (scene_pipeline, chapter_review, planning, interactive_lab, adopt_sync, edit_learning).

        Returns the run record; if `status == 'interrupted'`, inspect `interrupt` and ask the human before calling `novelcraft_resume_run`.
        """
        return await svc.start_workflow(project, graph_name, input_data, thread_id=thread_id)

    @mcp.tool()
    def novelcraft_get_run(run_id: str) -> dict[str, Any]:
        """Inspect a persisted LangGraph workflow run, its interrupt payload, and LLM/fallback telemetry."""
        row = svc.store.get_run(run_id)
        if row is None:
            raise LookupError(f"Run '{run_id}' not found")
        return {**row, "llm_events": svc.store.list_llm_events(run_id=run_id)}

    @mcp.tool()
    async def novelcraft_resume_run(run_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Resume an interrupted LangGraph workflow with the writer's review or KB approval decision."""
        return await svc.resume_workflow(run_id, payload)

    # ------------------------------------------------------------------ MCP Resources
    @mcp.resource("novelcraft://projects")
    def resource_projects() -> str:
        """JSON list of registered NovelCraft projects."""
        return json.dumps(svc.list_projects(), indent=2)

    @mcp.resource("novelcraft://project/{project}/voice")
    def resource_voice(project: str) -> str:
        """JSON 3-layer Voice Profile for the specified project ID or slug."""
        return json.dumps(svc.get_voice(project), indent=2)

    @mcp.resource("novelcraft://project/{project}/promises")
    def resource_promises(project: str) -> str:
        """JSON Promise Ledger for the specified project ID or slug."""
        return json.dumps(svc.list_promises(project), indent=2)

    @mcp.resource("novelcraft://project/{project}/story-next")
    def resource_story_next(project: str) -> str:
        """JSON deterministic story-next inspection report for the specified project ID or slug."""
        return json.dumps(svc.story_next(project), indent=2)

    return mcp
