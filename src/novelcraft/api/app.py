"""FastAPI application factory for NovelCraft REST + SSE API and static Web UI serving."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse

from novelcraft import __version__
from novelcraft.api.run_manager import RunManager
from novelcraft.config import AppSettings, LangfuseConfig
from novelcraft.context import ContextPacker
from novelcraft.craft import CraftRegistry, inspect_project
from novelcraft.domain import (
    Chapter,
    DeliberateOverride,
    EntityRecord,
    ModelTarget,
    OwnershipPreset,
    Promise,
    Scene,
    StyleSample,
    VoiceProfile,
    VoiceRule,
    make_neo4j_db_name,
    new_id,
    slugify,
)
from novelcraft.graphs import GraphRuntime
from novelcraft.kb import InMemoryKnowledgeBase, KnowledgeBaseRepository, Neo4jConnectionManager
from novelcraft.llm import (
    ModelRouter,
    ProviderConfig,
    default_provider_presets,
    discover_provider_models,
)
from novelcraft.observability import ObservabilityManager
from novelcraft.storage.markdown import MarkdownProjectStore, PathEscapeError
from novelcraft.storage.sqlite import OperationalStore


# ------------------------------------------------------------------ Request Schemas
class CreateProjectRequest(BaseModel):
    title: str
    slug: str | None = None
    root_path: str | None = None
    ownership: OwnershipPreset = Field(default_factory=OwnershipPreset)
    git_auto_commit: bool = False
    auto_approve_minor: bool = False


class AttachProjectRequest(BaseModel):
    title: str
    root_path: str
    slug: str | None = None
    git_auto_commit: bool = False
    auto_approve_minor: bool = False


class UpdateProjectRequest(BaseModel):
    title: str | None = None
    git_auto_commit: bool | None = None
    auto_approve_minor: bool | None = None


class CreateChapterRequest(BaseModel):
    number: int
    title: str


class CreateSceneRequest(BaseModel):
    chapter_number: int
    scene_number: int
    title: str
    rough_draft: str = ""
    pov_character_id: str | None = None
    mood_tags: list[str] = Field(default_factory=list)


class UpdateSceneRequest(BaseModel):
    title: str | None = None
    rough_draft: str | None = None
    prose: str | None = None
    pov_character_id: str | None = None
    mood_tags: list[str] | None = None
    needs_continuity_check: bool | None = None


class FileWriteRequest(BaseModel):
    content: str


class UpsertProviderRequest(BaseModel):
    id: str
    name: str
    kind: str
    base_url: str | None = None
    api_key_ref: str | None = None
    default_headers: dict[str, str] = Field(default_factory=dict)
    enabled: bool = True


class SetModelSlotRequest(BaseModel):
    slot_name: str
    chain: list[ModelTarget]
    node_override: str | None = None
    project_id: str | None = None


class UpdateLangfuseRequest(BaseModel):
    enabled: bool = False
    public_key: str | None = None
    secret_key_ref: str | None = None
    base_url: str | None = None


class StartRunRequest(BaseModel):
    input: dict[str, Any] = Field(default_factory=dict)
    thread_id: str | None = None


class ResumeRunRequest(BaseModel):
    payload: dict[str, Any] = Field(default_factory=dict)


class CreateEntityRequest(BaseModel):
    kind: str
    name: str
    aliases: list[str] = Field(default_factory=list)
    summary: str = ""
    attributes: dict[str, Any] = Field(default_factory=dict)


class CreateOverrideRequest(BaseModel):
    check_id: str
    scope: str = "project"
    target_id: str | None = None
    reason: str


# ------------------------------------------------------------------ App Container
class AppContainer:
    def __init__(
        self,
        settings: AppSettings,
        *,
        kb_factory: Callable[[str, str], Any] | None = None,
        router_factory: Callable[[OperationalStore, ObservabilityManager], ModelRouter] | None = None,
    ) -> None:
        self.settings = settings
        self.settings.ensure_dirs()
        self.store = OperationalStore(self.settings.sqlite_db_path)
        self.craft_registry = CraftRegistry.load_default()
        self.run_manager = RunManager()
        self.observability = ObservabilityManager(
            self.store.load_langfuse_config(fallback=self.settings.langfuse_from_env())
        )
        self._neo4j_mgr: Neo4jConnectionManager | None = None
        self._kb_cache: dict[str, Any] = {}
        self._kb_factory = kb_factory
        self._router_factory = router_factory
        self.checkpointer: Any = None
        self._seed_default_providers()

    def _seed_default_providers(self) -> None:
        if not self.store.list_providers():
            for p in default_provider_presets(self.settings):
                self.store.upsert_provider(
                    provider_id=p.id,
                    name=p.name,
                    kind=p.kind,
                    base_url=p.base_url,
                    api_key_ref=p.api_key_ref,
                    default_headers=p.default_headers,
                    enabled=p.enabled,
                )

    @property
    def neo4j_manager(self) -> Neo4jConnectionManager:
        if self._neo4j_mgr is None:
            self._neo4j_mgr = Neo4jConnectionManager(
                uri=self.settings.neo4j_uri,
                user=self.settings.neo4j_user,
                password=self.settings.neo4j_password.get_secret_value(),
                requested_mode=self.settings.neo4j_isolation_mode,
            )
        return self._neo4j_mgr

    def get_project_or_404(self, project_id: str) -> dict[str, Any]:
        proj = self.store.get_project(project_id)
        if proj is None:
            raise HTTPException(status_code=404, detail=f"Project '{project_id}' not found")
        return proj

    def get_md_store(self, project: dict[str, Any]) -> MarkdownProjectStore:
        return MarkdownProjectStore(Path(project["root_path"]))

    def get_kb(self, project: dict[str, Any]) -> Any:
        pid = project["id"]
        if pid in self._kb_cache:
            return self._kb_cache[pid]
        if self._kb_factory is not None:
            kb = self._kb_factory(pid, project["neo4j_database"])
            self._kb_cache[pid] = kb
            return kb
        if self.neo4j_manager.verify_connectivity():
            kb = KnowledgeBaseRepository(
                self.neo4j_manager,
                project_id=pid,
                database_name=project["neo4j_database"],
            )
            kb.bootstrap_schema()
            self._kb_cache[pid] = kb
            return kb
        # Graceful in-memory fallback if Neo4j is temporarily unreachable
        kb = InMemoryKnowledgeBase(pid)
        self._kb_cache[pid] = kb
        return kb

    def build_router(self) -> ModelRouter:
        if self._router_factory is not None:
            return self._router_factory(self.store, self.observability)
        return ModelRouter.from_store(self.store, observability=self.observability)

    def build_graph_runtime(self, project: dict[str, Any]) -> GraphRuntime:
        kb = self.get_kb(project)
        md_store = self.get_md_store(project)
        router = self.build_router()
        packer = ContextPacker(kb=kb, md_store=md_store, craft_registry=self.craft_registry)
        return GraphRuntime(
            project_id=project["id"],
            kb=kb,
            md_store=md_store,
            store=self.store,
            router=router,
            craft_registry=self.craft_registry,
            packer=packer,
            checkpointer=self.checkpointer,
            observability=self.observability,
            git_auto_commit=bool(project.get("git_auto_commit")),
            auto_approve_minor=bool(project.get("auto_approve_minor")),
        )


def create_app(
    settings: AppSettings | None = None,
    *,
    kb_factory: Callable[[str, str], Any] | None = None,
    router_factory: Callable[[OperationalStore, ObservabilityManager], ModelRouter] | None = None,
    frontend_dist_dir: Path | None = None,
) -> FastAPI:
    cfg = settings or AppSettings()
    container = AppContainer(cfg, kb_factory=kb_factory, router_factory=router_factory)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        async with AsyncSqliteSaver.from_conn_string(str(cfg.checkpoints_db_path)) as saver:
            container.checkpointer = saver
            yield
        container.observability.flush()
        if container._neo4j_mgr is not None:
            container._neo4j_mgr.close()

    app = FastAPI(title="NovelCraft API", version=__version__, lifespan=lifespan)
    app.state.container = container

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origin_list(),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # ------------------------------------------------------------------ Health
    @app.get("/api/health")
    def health() -> dict[str, Any]:
        neo4j_ok = False
        isolation = "offline"
        if kb_factory is not None:
            neo4j_ok = True
            isolation = "injected"
        else:
            neo4j_ok = container.neo4j_manager.verify_connectivity()
            if neo4j_ok:
                isolation = container.neo4j_manager.resolve_isolation_mode()
        return {
            "status": "ok",
            "version": __version__,
            "in_docker": cfg.in_docker,
            "neo4j": {"connected": neo4j_ok, "isolation_mode": isolation, "uri": cfg.neo4j_uri},
            "langfuse": container.observability.config.to_safe_dict(),
            "craft_registry": {
                "checks": container.craft_registry.check_count,
                "frameworks": container.craft_registry.framework_count,
            },
        }

    # ------------------------------------------------------------------ Projects
    @app.get("/api/projects")
    def list_projects() -> list[dict[str, Any]]:
        return container.store.list_projects()

    @app.post("/api/projects", status_code=201)
    def create_project(req: CreateProjectRequest) -> dict[str, Any]:
        slug = slugify(req.slug or req.title)
        root = Path(req.root_path).expanduser().resolve() if req.root_path else (cfg.resolved_projects_dir / slug)
        pid = new_id("proj")
        db_name = make_neo4j_db_name(slug)

        md_store = MarkdownProjectStore(root)
        md_store.scaffold(req.title, req.ownership)

        project = container.store.upsert_project(
            project_id=pid,
            slug=slug,
            title=req.title,
            root_path=str(root),
            neo4j_database=db_name,
            git_auto_commit=req.git_auto_commit,
            auto_approve_minor=req.auto_approve_minor,
        )
        kb = container.get_kb(project)
        kb.upsert_story(title=req.title, slug=slug, settings_json=req.ownership.model_dump_json())
        for rel, h in md_store.compute_all_hashes().items():
            container.store.set_sync_hash(pid, rel, h)
        return project

    @app.post("/api/projects/attach", status_code=201)
    def attach_project(req: AttachProjectRequest) -> dict[str, Any]:
        root = Path(req.root_path).expanduser().resolve()
        if not root.is_dir():
            raise HTTPException(status_code=400, detail=f"Directory does not exist: {root}")
        slug = slugify(req.slug or req.title)
        pid = new_id("proj")
        db_name = make_neo4j_db_name(slug)
        project = container.store.upsert_project(
            project_id=pid,
            slug=slug,
            title=req.title,
            root_path=str(root),
            neo4j_database=db_name,
            git_auto_commit=req.git_auto_commit,
            auto_approve_minor=req.auto_approve_minor,
        )
        kb = container.get_kb(project)
        kb.upsert_story(title=req.title, slug=slug)
        return project

    @app.get("/api/projects/{project_id}")
    def get_project(project_id: str) -> dict[str, Any]:
        proj = container.get_project_or_404(project_id)
        md = container.get_md_store(proj)
        return {**proj, "ownership": md.get_ownership().model_dump()}

    @app.patch("/api/projects/{project_id}")
    def update_project(project_id: str, req: UpdateProjectRequest) -> dict[str, Any]:
        proj = container.get_project_or_404(project_id)
        return container.store.upsert_project(
            project_id=project_id,
            slug=proj["slug"],
            title=req.title if req.title is not None else proj["title"],
            root_path=proj["root_path"],
            neo4j_database=proj["neo4j_database"],
            git_auto_commit=req.git_auto_commit if req.git_auto_commit is not None else proj["git_auto_commit"],
            auto_approve_minor=req.auto_approve_minor if req.auto_approve_minor is not None else proj["auto_approve_minor"],
        )

    @app.delete("/api/projects/{project_id}")
    def delete_project(project_id: str, purge_kb: bool = Query(default=False)) -> dict[str, bool]:
        proj = container.get_project_or_404(project_id)
        if purge_kb:
            kb = container.get_kb(proj)
            if hasattr(kb, "purge_project_data"):
                kb.purge_project_data()
            if kb_factory is None and container.neo4j_manager.verify_connectivity():
                container.neo4j_manager.drop_project_database(proj["neo4j_database"])
        container._kb_cache.pop(project_id, None)
        return {"deleted": container.store.delete_project(project_id)}

    @app.get("/api/projects/{project_id}/ownership")
    def get_ownership(project_id: str) -> dict[str, Any]:
        proj = container.get_project_or_404(project_id)
        return container.get_md_store(proj).get_ownership().model_dump()

    @app.put("/api/projects/{project_id}/ownership")
    def update_ownership(project_id: str, preset: OwnershipPreset) -> dict[str, Any]:
        proj = container.get_project_or_404(project_id)
        md = container.get_md_store(proj)
        h = md.save_ownership(preset)
        container.store.set_sync_hash(project_id, "AGENTS.md", h)
        return preset.model_dump()

    @app.get("/api/projects/{project_id}/next")
    def story_next(project_id: str) -> dict[str, Any]:
        proj = container.get_project_or_404(project_id)
        return inspect_project(
            md_store=container.get_md_store(proj),
            kb=container.get_kb(proj),
            recorded_hashes=container.store.get_sync_hashes(project_id),
            delivered_scene_ids=container.store.list_delivered_scene_ids(project_id),
        )

    @app.post("/api/projects/{project_id}/sync/scan")
    def sync_scan(project_id: str) -> dict[str, Any]:
        proj = container.get_project_or_404(project_id)
        md = container.get_md_store(proj)
        drifts = md.detect_sync_drift(container.store.get_sync_hashes(project_id))
        return {"drifts": [d.__dict__ for d in drifts]}

    # ------------------------------------------------------------------ Chapters, Scenes, Files
    @app.get("/api/projects/{project_id}/chapters")
    def list_chapters(project_id: str) -> list[dict[str, Any]]:
        proj = container.get_project_or_404(project_id)
        return [c.model_dump() for c in container.get_kb(proj).list_chapters()]

    @app.post("/api/projects/{project_id}/chapters", status_code=201)
    def create_chapter(project_id: str, req: CreateChapterRequest) -> dict[str, Any]:
        proj = container.get_project_or_404(project_id)
        ch = Chapter(project_id=project_id, number=req.number, title=req.title)
        return container.get_kb(proj).upsert_chapter(ch).model_dump()

    @app.get("/api/projects/{project_id}/scenes")
    def list_scenes(project_id: str, chapter_number: int | None = None) -> list[dict[str, Any]]:
        proj = container.get_project_or_404(project_id)
        kb = container.get_kb(proj)
        md = container.get_md_store(proj)
        out: list[dict[str, Any]] = []
        for sc in kb.list_scenes(chapter_number=chapter_number):
            data = sc.model_dump()
            rel = md.scene_rel_path(sc.chapter_number, sc.scene_number, sc.title)
            if not data["prose"] and md.exists(rel):
                data["prose"] = md.read_text(rel)
            elif not data["prose"] and sc.summary and sc.summary.endswith(".md") and md.exists(sc.summary):
                data["prose"] = md.read_text(sc.summary)
            out.append(data)
        return out

    @app.post("/api/projects/{project_id}/scenes", status_code=201)
    def create_scene(project_id: str, req: CreateSceneRequest) -> dict[str, Any]:
        proj = container.get_project_or_404(project_id)
        kb = container.get_kb(proj)
        existing = kb.list_scenes()
        next_seq = max((s.global_seq for s in existing), default=0) + 1
        sc = Scene(
            project_id=project_id,
            chapter_number=req.chapter_number,
            scene_number=req.scene_number,
            global_seq=next_seq,
            title=req.title,
            rough_draft=req.rough_draft,
            pov_character_id=req.pov_character_id,
            mood_tags=req.mood_tags,
        )
        return kb.upsert_scene(sc).model_dump()

    @app.patch("/api/projects/{project_id}/scenes/{scene_id}")
    def update_scene(project_id: str, scene_id: str, req: UpdateSceneRequest) -> dict[str, Any]:
        proj = container.get_project_or_404(project_id)
        kb = container.get_kb(proj)
        md = container.get_md_store(proj)
        existing = kb.get_scene(scene_id)
        if existing is None:
            raise HTTPException(status_code=404, detail="Scene not found")
        updates = {k: v for k, v in req.model_dump().items() if v is not None}
        if "prose" in updates:
            updates["word_count"] = len(updates["prose"].split())
        updated = existing.model_copy(update=updates)
        kb.upsert_scene(updated)
        if "prose" in updates:
            rel, h = md.write_scene(updated)
            container.store.set_sync_hash(project_id, rel, h)
        return updated.model_dump()

    @app.get("/api/projects/{project_id}/files")
    def list_files(project_id: str) -> list[str]:
        proj = container.get_project_or_404(project_id)
        return container.get_md_store(proj).list_tracked_markdown_files()

    @app.get("/api/projects/{project_id}/files/{rel_path:path}")
    def read_file(project_id: str, rel_path: str) -> dict[str, str]:
        proj = container.get_project_or_404(project_id)
        md = container.get_md_store(proj)
        try:
            if not md.exists(rel_path):
                raise HTTPException(status_code=404, detail=f"File not found: {rel_path}")
            return {"rel_path": rel_path, "content": md.read_text(rel_path)}
        except PathEscapeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.put("/api/projects/{project_id}/files/{rel_path:path}")
    def write_file(project_id: str, rel_path: str, req: FileWriteRequest) -> dict[str, str]:
        proj = container.get_project_or_404(project_id)
        md = container.get_md_store(proj)
        try:
            h = md.write_text(rel_path, req.content)
            container.store.set_sync_hash(project_id, rel_path, h)
            return {"rel_path": rel_path, "sha256": h}
        except PathEscapeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # ------------------------------------------------------------------ Workflow Runs & SSE
    @app.post("/api/projects/{project_id}/runs/{graph_name}", status_code=202)
    async def start_run(project_id: str, graph_name: str, req: StartRunRequest) -> dict[str, Any]:
        proj = container.get_project_or_404(project_id)
        rt = container.build_graph_runtime(proj)
        try:
            return container.run_manager.start_run(
                runtime=rt,
                graph_name=graph_name,
                input_data=req.input,
                thread_id=req.thread_id,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/runs/{run_id}")
    def get_run(run_id: str) -> dict[str, Any]:
        row = container.store.get_run(run_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Run not found")
        return {**row, "llm_events": container.store.list_llm_events(run_id=run_id)}

    @app.get("/api/runs/{run_id}/stream")
    async def stream_run(run_id: str) -> EventSourceResponse:
        row = container.store.get_run(run_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Run not found")

        async def event_gen() -> AsyncIterator[dict[str, str]]:
            session = container.run_manager.get_session(run_id)
            if session is None:
                # Reconnect after server restart: emit persisted snapshot
                yield {"event": "run.snapshot", "data": json.dumps(row)}
                return
            async for ev in container.run_manager.subscribe(run_id):
                yield {"event": str(ev.get("type", "message")), "data": json.dumps(ev)}

        return EventSourceResponse(event_gen())

    @app.post("/api/runs/{run_id}/resume")
    async def resume_run(run_id: str, req: ResumeRunRequest) -> dict[str, Any]:
        row = container.store.get_run(run_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Run not found")
        proj = container.get_project_or_404(row["project_id"])
        rt = container.build_graph_runtime(proj)
        return container.run_manager.resume_run(runtime=rt, run_id=run_id, resume_payload=req.payload)

    @app.post("/api/runs/{run_id}/cancel")
    async def cancel_run(run_id: str) -> dict[str, bool]:
        row = container.store.get_run(run_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Run not found")
        proj = container.get_project_or_404(row["project_id"])
        rt = container.build_graph_runtime(proj)
        return {"cancelled": await container.run_manager.cancel_run(rt, run_id)}

    # ------------------------------------------------------------------ KB, Graph, Promises, Voice, Overrides
    @app.get("/api/projects/{project_id}/kb/entities")
    def list_entities(project_id: str, kind: str | None = None) -> list[dict[str, Any]]:
        proj = container.get_project_or_404(project_id)
        return [e.model_dump() for e in container.get_kb(proj).list_entities(kind=kind)]

    @app.post("/api/projects/{project_id}/kb/entities", status_code=201)
    def create_entity(project_id: str, req: CreateEntityRequest) -> dict[str, Any]:
        proj = container.get_project_or_404(project_id)
        ent = EntityRecord(
            project_id=project_id,
            kind=req.kind,  # type: ignore[arg-type]
            name=req.name,
            aliases=req.aliases,
            summary=req.summary,
            attributes=req.attributes,
        )
        return container.get_kb(proj).upsert_entity(ent).model_dump()

    @app.delete("/api/projects/{project_id}/kb/entities/{entity_id}")
    def delete_entity(project_id: str, entity_id: str) -> dict[str, bool]:
        proj = container.get_project_or_404(project_id)
        return {"deleted": container.get_kb(proj).delete_entity(entity_id)}

    @app.get("/api/projects/{project_id}/kb/graph")
    def kb_graph(project_id: str, as_of_scene_seq: int | None = Query(default=None)) -> dict[str, Any]:
        proj = container.get_project_or_404(project_id)
        return container.get_kb(proj).get_graph_snapshot(as_of_scene_seq=as_of_scene_seq)

    @app.get("/api/projects/{project_id}/kb/continuity")
    def kb_continuity(project_id: str, scene_seq: int = Query(default=999999)) -> list[dict[str, Any]]:
        proj = container.get_project_or_404(project_id)
        return [a.model_dump() for a in container.get_kb(proj).get_state_as_of(scene_seq)]

    @app.get("/api/projects/{project_id}/promises")
    def list_promises(project_id: str, status: str | None = None) -> list[dict[str, Any]]:
        proj = container.get_project_or_404(project_id)
        return [p.model_dump() for p in container.get_kb(proj).list_promises(status=status)]

    @app.post("/api/projects/{project_id}/promises", status_code=201)
    def upsert_promise(project_id: str, promise: Promise) -> dict[str, Any]:
        proj = container.get_project_or_404(project_id)
        kb = container.get_kb(proj)
        saved = kb.upsert_promise(promise.model_copy(update={"project_id": project_id}))
        h = container.get_md_store(proj).write_promise_ledger(kb.list_promises())
        container.store.set_sync_hash(project_id, "work/spec/promise-ledger.md", h)
        return saved.model_dump()

    @app.get("/api/projects/{project_id}/voice")
    def get_voice(project_id: str) -> dict[str, Any]:
        proj = container.get_project_or_404(project_id)
        return container.get_kb(proj).get_voice_profile().model_dump()

    @app.put("/api/projects/{project_id}/voice")
    def update_voice(project_id: str, voice: VoiceProfile) -> dict[str, Any]:
        proj = container.get_project_or_404(project_id)
        kb = container.get_kb(proj)
        saved = kb.upsert_voice_profile(voice.model_copy(update={"project_id": project_id}))
        for r in voice.rules:
            kb.upsert_voice_rule(VoiceRule.model_validate({**r.model_dump(), "project_id": project_id}))
        for s in voice.samples:
            kb.upsert_style_sample(StyleSample.model_validate({**s.model_dump(), "project_id": project_id}))
        if voice.sheet_markdown:
            h = container.get_md_store(proj).write_text("kb/styles/voice.md", voice.sheet_markdown)
            container.store.set_sync_hash(project_id, "kb/styles/voice.md", h)
        return saved.model_dump()

    @app.get("/api/projects/{project_id}/rejected-facts")
    def list_rejected(project_id: str) -> list[dict[str, Any]]:
        proj = container.get_project_or_404(project_id)
        return [r.model_dump() for r in container.get_kb(proj).list_rejected_facts()]

    @app.get("/api/projects/{project_id}/overrides")
    def list_overrides(project_id: str) -> list[dict[str, Any]]:
        proj = container.get_project_or_404(project_id)
        return [o.model_dump() for o in container.get_kb(proj).list_deliberate_overrides()]

    @app.post("/api/projects/{project_id}/overrides", status_code=201)
    def create_override(project_id: str, req: CreateOverrideRequest) -> dict[str, Any]:
        proj = container.get_project_or_404(project_id)
        ov = DeliberateOverride(
            project_id=project_id,
            check_id=req.check_id,
            scope=req.scope,  # type: ignore[arg-type]
            target_id=req.target_id,
            reason=req.reason,
        )
        return container.get_kb(proj).upsert_deliberate_override(ov).model_dump()

    @app.delete("/api/projects/{project_id}/overrides/{override_id}")
    def delete_override(project_id: str, override_id: str) -> dict[str, bool]:
        proj = container.get_project_or_404(project_id)
        return {"deleted": container.get_kb(proj).delete_deliberate_override(override_id)}

    @app.get("/api/craft/frameworks")
    def list_craft_frameworks() -> list[dict[str, Any]]:
        return container.craft_registry.list_frameworks()

    # ------------------------------------------------------------------ Providers, Model Slots, Observability, Telemetry
    @app.get("/api/providers")
    def list_providers() -> list[dict[str, Any]]:
        return container.store.list_providers(include_secret=False)

    @app.post("/api/providers", status_code=201)
    def upsert_provider(req: UpsertProviderRequest) -> dict[str, Any]:
        return container.store.upsert_provider(
            provider_id=req.id,
            name=req.name,
            kind=req.kind,
            base_url=req.base_url,
            api_key_ref=req.api_key_ref,
            default_headers=req.default_headers,
            enabled=req.enabled,
        )

    @app.delete("/api/providers/{provider_id}")
    def delete_provider(provider_id: str) -> dict[str, bool]:
        return {"deleted": container.store.delete_provider(provider_id)}

    @app.post("/api/providers/{provider_id}/test")
    async def test_provider(provider_id: str) -> dict[str, Any]:
        raw = container.store.get_provider(provider_id, include_secret=True)
        if raw is None:
            raise HTTPException(status_code=404, detail="Provider not found")
        pc = ProviderConfig(
            id=raw["id"],
            name=raw["name"],
            kind=raw["kind"],
            base_url=raw["base_url"],
            api_key_ref=raw.get("api_key_ref"),
            default_headers=raw.get("default_headers") or {},
            enabled=raw["enabled"],
        )
        return await discover_provider_models(pc)

    @app.get("/api/model-slots")
    def list_model_slots(project_id: str | None = None) -> list[dict[str, Any]]:
        return container.store.list_model_slots(project_id=project_id)

    @app.put("/api/model-slots")
    def set_model_slot(req: SetModelSlotRequest) -> dict[str, Any]:
        return container.store.set_model_slot(
            slot_name=req.slot_name,
            chain=[t.model_dump() for t in req.chain],
            node_override=req.node_override,
            project_id=req.project_id,
        )

    @app.get("/api/observability/langfuse")
    def get_langfuse_config() -> dict[str, Any]:
        return container.observability.config.to_safe_dict()

    @app.put("/api/observability/langfuse")
    def update_langfuse_config(req: UpdateLangfuseRequest) -> dict[str, Any]:
        current = container.observability.config
        updated = LangfuseConfig(
            enabled=req.enabled,
            public_key=req.public_key if req.public_key is not None else current.public_key,
            secret_key_ref=req.secret_key_ref if req.secret_key_ref is not None else current.secret_key_ref,
            base_url=req.base_url if req.base_url is not None else current.base_url,
        )
        container.store.save_langfuse_config(updated)
        container.observability.reconfigure(updated)
        return updated.to_safe_dict()

    @app.post("/api/observability/langfuse/test")
    def test_langfuse() -> dict[str, Any]:
        return container.observability.test_connection()

    @app.get("/api/telemetry/runs")
    def telemetry_runs(project_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        return container.store.list_runs(project_id=project_id, limit=limit)

    @app.get("/api/telemetry/llm-events")
    def telemetry_llm_events(run_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        return container.store.list_llm_events(run_id=run_id, limit=limit)

    # ------------------------------------------------------------------ Static Frontend Serving
    dist_dir = frontend_dist_dir or (Path.cwd() / "frontend" / "dist")
    if dist_dir.is_dir() and (dist_dir / "index.html").is_file():
        assets_dir = dist_dir / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}")
        def serve_spa(full_path: str) -> FileResponse:
            candidate = (dist_dir / full_path).resolve()
            if full_path and candidate.is_file() and str(candidate).startswith(str(dist_dir.resolve())):
                return FileResponse(candidate)
            return FileResponse(dist_dir / "index.html")

    return app
