"""FastAPI-free headless service facade shared by CLI, MCP server, and scripts."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command

from novelcraft import __version__
from novelcraft.config import AppSettings, LangfuseConfig, mask_secret, resolve_secret
from novelcraft.context import ContextPacker
from novelcraft.craft import CraftRegistry, analyze_prose_habits, inspect_project, run_text_checks
from novelcraft.domain import (
    Chapter,
    EntityRecord,
    ModelTarget,
    OwnershipPreset,
    Promise,
    Scene,
    make_neo4j_db_name,
    new_id,
    slugify,
)
from novelcraft.graphs import (
    GraphRuntime,
    build_adopt_sync_graph,
    build_chapter_review_graph,
    build_edit_learning_graph,
    build_interactive_lab_graph,
    build_planning_graph,
    build_scene_pipeline_graph,
)
from novelcraft.kb import InMemoryKnowledgeBase, KnowledgeBaseRepository, Neo4jConnectionManager
from novelcraft.llm import (
    ModelRouter,
    ProviderConfig,
    default_provider_presets,
    discover_provider_models,
)
from novelcraft.observability import ObservabilityManager
from novelcraft.storage.markdown import MarkdownProjectStore
from novelcraft.storage.sqlite import OperationalStore

GRAPH_BUILDERS = {
    "scene_pipeline": build_scene_pipeline_graph,
    "chapter_review": build_chapter_review_graph,
    "planning": build_planning_graph,
    "interactive_lab": build_interactive_lab_graph,
    "adopt_sync": build_adopt_sync_graph,
    "edit_learning": build_edit_learning_graph,
}


VALID_PROVIDER_KINDS = {
    "openrouter",
    "anthropic",
    "gemini",
    "openai",
    "ollama",
    "lmstudio",
    "openai_compat",
}

VALID_SLOT_NAMES = {
    "planner",
    "drafter",
    "critic",
    "reviser",
    "extractor",
    "embedding",
}

LOCAL_PROVIDER_KINDS = {"ollama", "lmstudio"}


def _describe_key_status(api_key_ref: str | None, *, kind: str) -> dict[str, Any]:
    """Return masked-only key resolution metadata without ever exposing raw secrets."""
    if not api_key_ref:
        if kind in LOCAL_PROVIDER_KINDS:
            return {
                "key_source": "none",
                "key_resolved": True,
                "key_status": "not_required",
                "api_key_masked": None,
            }
        return {
            "key_source": "none",
            "key_resolved": False,
            "key_status": "unset",
            "api_key_masked": None,
        }
    if api_key_ref.startswith("env:"):
        resolved = bool(resolve_secret(api_key_ref))
        return {
            "key_source": "env",
            "key_resolved": resolved,
            "key_status": "active_env" if resolved else "missing_env",
            "api_key_masked": mask_secret(api_key_ref),
        }
    return {
        "key_source": "stored",
        "key_resolved": True,
        "key_status": "active_stored",
        "api_key_masked": mask_secret(api_key_ref),
    }


class ProjectNotFoundError(LookupError):
    """Raised when a project ID or slug does not match any registered Project."""


class NovelCraftService:
    """Headless orchestrator exposing NovelCraft capabilities without HTTP/UI dependencies."""

    def __init__(
        self,
        settings: AppSettings | None = None,
        *,
        kb_factory: Callable[[str, str], Any] | None = None,
        router_factory: Callable[[OperationalStore, ObservabilityManager], ModelRouter] | None = None,
    ) -> None:
        self.settings = settings or AppSettings()
        self.settings.ensure_dirs()
        self.store = OperationalStore(self.settings.sqlite_db_path)
        self.craft_registry = CraftRegistry.load_default()
        self.observability = ObservabilityManager(
            self.store.load_langfuse_config(fallback=self.settings.langfuse_from_env())
        )
        self._neo4j_mgr: Neo4jConnectionManager | None = None
        self._kb_cache: dict[str, Any] = {}
        self._kb_factory = kb_factory
        self._router_factory = router_factory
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

    def close(self) -> None:
        self.observability.flush()
        if self._neo4j_mgr is not None:
            self._neo4j_mgr.close()
            self._neo4j_mgr = None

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

    def health(self) -> dict[str, Any]:
        if self._kb_factory is not None:
            neo4j_ok, isolation = True, "injected"
        else:
            neo4j_ok = self.neo4j_manager.verify_connectivity()
            isolation = self.neo4j_manager.resolve_isolation_mode() if neo4j_ok else "offline"
        return {
            "status": "ok",
            "version": __version__,
            "in_docker": self.settings.in_docker,
            "data_dir": str(self.settings.resolved_data_dir),
            "neo4j": {"connected": neo4j_ok, "isolation_mode": isolation, "uri": self.settings.neo4j_uri},
            "langfuse": self.observability.config.to_safe_dict(),
            "craft_registry": {
                "checks": self.craft_registry.check_count,
                "frameworks": self.craft_registry.framework_count,
            },
            "providers_count": len(self.store.list_providers()),
            "model_slots_count": len(self.store.list_model_slots()),
            "projects_count": len(self.store.list_projects()),
        }

    # ------------------------------------------------------------------ Projects
    def resolve_project(self, project_ref: str) -> dict[str, Any]:
        """Resolve a Project by either its ID or its slug."""
        proj = self.store.get_project(project_ref) or self.store.get_project_by_slug(project_ref)
        if proj is None:
            raise ProjectNotFoundError(f"Project '{project_ref}' not found (pass a valid project ID or slug).")
        return proj

    def list_projects(self) -> list[dict[str, Any]]:
        return self.store.list_projects()

    def create_project(
        self,
        *,
        title: str,
        slug: str | None = None,
        root_path: str | None = None,
        ownership: OwnershipPreset | None = None,
        git_auto_commit: bool = False,
        auto_approve_minor: bool = False,
    ) -> dict[str, Any]:
        resolved_slug = slugify(slug or title)
        root = (
            Path(root_path).expanduser().resolve()
            if root_path
            else (self.settings.resolved_projects_dir / resolved_slug)
        )
        pid = new_id("proj")
        db_name = make_neo4j_db_name(resolved_slug)
        preset = ownership or OwnershipPreset()

        md_store = MarkdownProjectStore(root)
        md_store.scaffold(title, preset)

        project = self.store.upsert_project(
            project_id=pid,
            slug=resolved_slug,
            title=title,
            root_path=str(root),
            neo4j_database=db_name,
            git_auto_commit=git_auto_commit,
            auto_approve_minor=auto_approve_minor,
        )
        kb = self.get_kb(project)
        kb.upsert_story(title=title, slug=resolved_slug, settings_json=preset.model_dump_json())
        for rel, digest in md_store.compute_all_hashes().items():
            self.store.set_sync_hash(pid, rel, digest)
        return project

    def attach_project(
        self,
        *,
        title: str,
        root_path: str,
        slug: str | None = None,
        git_auto_commit: bool = False,
        auto_approve_minor: bool = False,
    ) -> dict[str, Any]:
        root = Path(root_path).expanduser().resolve()
        if not root.is_dir():
            raise FileNotFoundError(f"Directory does not exist: {root}")
        resolved_slug = slugify(slug or title)
        pid = new_id("proj")
        db_name = make_neo4j_db_name(resolved_slug)
        project = self.store.upsert_project(
            project_id=pid,
            slug=resolved_slug,
            title=title,
            root_path=str(root),
            neo4j_database=db_name,
            git_auto_commit=git_auto_commit,
            auto_approve_minor=auto_approve_minor,
        )
        kb = self.get_kb(project)
        kb.upsert_story(title=title, slug=resolved_slug)
        return project

    def delete_project(self, project_ref: str, *, purge_kb: bool = False) -> bool:
        proj = self.resolve_project(project_ref)
        pid = proj["id"]
        if purge_kb:
            kb = self.get_kb(proj)
            if hasattr(kb, "purge_project_data"):
                kb.purge_project_data()
            if self._kb_factory is None and self.neo4j_manager.verify_connectivity():
                self.neo4j_manager.drop_project_database(proj["neo4j_database"])
        self._kb_cache.pop(pid, None)
        return self.store.delete_project(pid)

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
        kb = InMemoryKnowledgeBase(pid)
        self._kb_cache[pid] = kb
        return kb

    def build_router(self) -> ModelRouter:
        if self._router_factory is not None:
            return self._router_factory(self.store, self.observability)
        return ModelRouter.from_store(self.store, observability=self.observability)

    # ------------------------------------------------------------------ Story Bible, RAG & Checkers
    def story_next(self, project_ref: str) -> dict[str, Any]:
        proj = self.resolve_project(project_ref)
        return inspect_project(
            md_store=self.get_md_store(proj),
            kb=self.get_kb(proj),
            recorded_hashes=self.store.get_sync_hashes(proj["id"]),
            delivered_scene_ids=self.store.list_delivered_scene_ids(proj["id"]),
        )

    def sync_scan(self, project_ref: str) -> list[dict[str, Any]]:
        proj = self.resolve_project(project_ref)
        md = self.get_md_store(proj)
        drifts = md.detect_sync_drift(self.store.get_sync_hashes(proj["id"]))
        return [d.__dict__ for d in drifts]

    def list_chapters(self, project_ref: str) -> list[dict[str, Any]]:
        proj = self.resolve_project(project_ref)
        return [c.model_dump() for c in self.get_kb(proj).list_chapters()]

    def create_chapter(self, project_ref: str, number: int, title: str) -> dict[str, Any]:
        proj = self.resolve_project(project_ref)
        ch = Chapter(project_id=proj["id"], number=number, title=title)
        return self.get_kb(proj).upsert_chapter(ch).model_dump()

    def list_scenes(self, project_ref: str, chapter_number: int | None = None) -> list[dict[str, Any]]:
        proj = self.resolve_project(project_ref)
        kb = self.get_kb(proj)
        md = self.get_md_store(proj)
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

    def create_scene(
        self,
        project_ref: str,
        *,
        chapter_number: int,
        scene_number: int,
        title: str,
        rough_draft: str = "",
        pov_character_id: str | None = None,
    ) -> dict[str, Any]:
        proj = self.resolve_project(project_ref)
        kb = self.get_kb(proj)
        existing = kb.list_scenes()
        next_seq = max((s.global_seq for s in existing), default=0) + 1
        sc = Scene(
            project_id=proj["id"],
            chapter_number=chapter_number,
            scene_number=scene_number,
            global_seq=next_seq,
            title=title,
            rough_draft=rough_draft,
            pov_character_id=pov_character_id,
        )
        return kb.upsert_scene(sc).model_dump()

    def list_entities(self, project_ref: str, kind: str | None = None) -> list[dict[str, Any]]:
        proj = self.resolve_project(project_ref)
        return [e.model_dump() for e in self.get_kb(proj).list_entities(kind=kind)]

    async def upsert_entity(
        self,
        project_ref: str,
        *,
        kind: str,
        name: str,
        summary: str,
        aliases: list[str] | None = None,
    ) -> dict[str, Any]:
        proj = self.resolve_project(project_ref)
        kb = self.get_kb(proj)
        existing = kb.get_entity_by_name(name, kind=kind)
        ent = EntityRecord(
            id=existing.id if existing else new_id(kind[:3].lower()),
            project_id=proj["id"],
            kind=kind,  # type: ignore[arg-type]
            name=name,
            aliases=aliases or [],
            summary=summary,
        )
        router = self.build_router()
        vecs = await router.aembed_texts([f"{ent.name}: {ent.summary}"], project_id=proj["id"])
        return kb.upsert_entity(ent, embedding=vecs[0] if vecs else None).model_dump()

    def get_continuity(self, project_ref: str, scene_seq: int = 999_999) -> list[dict[str, Any]]:
        proj = self.resolve_project(project_ref)
        return [a.model_dump() for a in self.get_kb(proj).get_state_as_of(scene_seq)]

    async def kb_search(self, project_ref: str, query: str, *, limit: int = 8) -> list[dict[str, Any]]:
        """Run hybrid HNSW vector + Lucene full-text search across the Project's Neo4j KB."""
        proj = self.resolve_project(project_ref)
        kb = self.get_kb(proj)
        router = self.build_router()
        vecs = await router.aembed_texts([query], project_id=proj["id"])
        return kb.search_hybrid(query, query_embedding=vecs[0] if vecs else None, limit=limit)

    def list_promises(self, project_ref: str, status: str | None = None) -> list[dict[str, Any]]:
        proj = self.resolve_project(project_ref)
        return [p.model_dump() for p in self.get_kb(proj).list_promises(status=status)]

    def upsert_promise(self, project_ref: str, promise: Promise) -> dict[str, Any]:
        proj = self.resolve_project(project_ref)
        kb = self.get_kb(proj)
        saved = kb.upsert_promise(promise.model_copy(update={"project_id": proj["id"]}))
        digest = self.get_md_store(proj).write_promise_ledger(kb.list_promises())
        self.store.set_sync_hash(proj["id"], "work/spec/promise-ledger.md", digest)
        return saved.model_dump()

    def get_voice(self, project_ref: str) -> dict[str, Any]:
        proj = self.resolve_project(project_ref)
        return self.get_kb(proj).get_voice_profile().model_dump()

    def check_prose(self, prose: str, *, project_ref: str | None = None) -> dict[str, Any]:
        """Run zero-LLM deterministic prose habit counter + vocabulary/surface checks."""
        avoided: list[str] = []
        if project_ref:
            proj = self.resolve_project(project_ref)
            _, md_avoided = self.get_md_store(proj).read_vocab()
            vp = self.get_kb(proj).get_voice_profile()
            avoided = list(dict.fromkeys([*md_avoided, *vp.vocab_avoided]))
        habits = analyze_prose_habits(prose)
        text_findings = run_text_checks(prose, avoided_terms=avoided)
        return {
            "word_count": habits.word_count,
            "density_per_1k": habits.density_per_1k,
            "habit_counts": habits.counts,
            "hits": [h.__dict__ for h in habits.hits[:40]],
            "findings": [f.model_dump() for f in [*habits.findings, *text_findings]],
        }

    async def pack_context(
        self,
        project_ref: str,
        *,
        scene_id: str | None = None,
        rough_draft: str = "",
        stage: str = "story-draft",
        context_window: int = 128_000,
    ) -> dict[str, Any]:
        """Assemble the 3-tier GraphRAG + Vector + Voice context bundle for a scene or draft."""
        proj = self.resolve_project(project_ref)
        kb = self.get_kb(proj)
        md = self.get_md_store(proj)
        scene = kb.get_scene(scene_id) if scene_id else None
        if scene is None:
            existing = kb.list_scenes()
            next_seq = max((s.global_seq for s in existing), default=0) + 1
            scene = Scene(
                project_id=proj["id"],
                chapter_number=max((c.number for c in kb.list_chapters()), default=1),
                scene_number=1,
                global_seq=next_seq,
                title="Draft Scene",
                rough_draft=rough_draft,
            )
        effective_draft = rough_draft or scene.rough_draft
        router = self.build_router()
        vecs = await router.aembed_texts([f"{scene.title}\n{effective_draft}"], project_id=proj["id"])
        packer = ContextPacker(kb=kb, md_store=md, craft_registry=self.craft_registry)
        packed = packer.pack_for_scene(
            scene=scene,
            rough_draft=effective_draft,
            stage=stage,
            target_context_window=context_window,
            craft_language=md.get_ownership().craft_language,
            query_embedding=vecs[0] if vecs else None,
        )
        return {
            "system_text": packed.system_text,
            "user_text": packed.user_text,
            "budget_tokens": packed.budget_tokens,
            "used_tokens": packed.used_tokens,
            "manifest": packed.manifest,
        }

    # ------------------------------------------------------------------ Providers, API Keys & Slots
    def list_providers_with_status(self) -> list[dict[str, Any]]:
        """List all providers with masked keys and live key resolution status (never raw secrets)."""
        raw_rows = self.store.list_providers(include_secret=True)
        out: list[dict[str, Any]] = []
        for row in raw_rows:
            ref = row.pop("api_key_ref", None)
            status = _describe_key_status(ref, kind=row["kind"])
            out.append({**row, **status})
        return out

    def list_key_statuses(self) -> list[dict[str, Any]]:
        """Return safe masked status entries for every LLM provider plus Langfuse observability."""
        items: list[dict[str, Any]] = []
        for p in self.list_providers_with_status():
            items.append(
                {
                    "target": p["id"],
                    "name": p["name"],
                    "category": "provider",
                    "kind": p["kind"],
                    "source": p["key_source"],
                    "masked": p["api_key_masked"],
                    "resolved": p["key_resolved"],
                    "status": p["key_status"],
                }
            )
        lf = self.store.load_langfuse_config(fallback=self.settings.langfuse_from_env())
        lf_status = _describe_key_status(lf.secret_key_ref, kind="langfuse")
        items.append(
            {
                "target": "langfuse",
                "name": "Langfuse v3",
                "category": "observability",
                "kind": "langfuse",
                "source": lf_status["key_source"],
                "masked": lf_status["api_key_masked"],
                "public_key_masked": mask_secret(lf.public_key),
                "base_url": lf.base_url,
                "enabled": lf.enabled,
                "resolved": lf.is_configured(),
                "status": "active" if lf.is_configured() else ("disabled" if not lf.enabled else lf_status["key_status"]),
            }
        )
        return items

    def upsert_provider(
        self,
        *,
        provider_id: str,
        kind: str,
        name: str | None = None,
        base_url: str | None = None,
        api_key_ref: str | None = None,
        default_headers: dict[str, str] | None = None,
        enabled: bool = True,
    ) -> dict[str, Any]:
        if kind not in VALID_PROVIDER_KINDS:
            raise ValueError(f"Unsupported provider kind '{kind}'. Valid: {sorted(VALID_PROVIDER_KINDS)}")
        existing = self.store.get_provider(provider_id, include_secret=True)
        merged_headers = default_headers if default_headers is not None else (
            existing.get("default_headers", {}) if existing else {}
        )
        self.store.upsert_provider(
            provider_id=provider_id,
            name=name or (existing["name"] if existing else provider_id),
            kind=kind,
            base_url=base_url if base_url is not None else (existing.get("base_url") if existing else None),
            api_key_ref=api_key_ref,
            default_headers=merged_headers,
            enabled=enabled,
        )
        if api_key_ref and not api_key_ref.startswith("env:"):
            try:
                self.store.db_path.chmod(0o600)
            except OSError:
                pass
        return self._get_provider_with_status(provider_id)

    def delete_provider(self, provider_id: str) -> dict[str, Any]:
        deleted = self.store.delete_provider(provider_id)
        if not deleted:
            raise LookupError(f"Provider '{provider_id}' not found")
        return {"deleted": True, "provider_id": provider_id}

    def set_provider_key(self, provider_id: str, api_key_ref: str) -> dict[str, Any]:
        """Set a raw API key or ``env:VAR_NAME`` reference for an existing provider."""
        cleaned = api_key_ref.strip()
        if not cleaned:
            raise ValueError("API key value cannot be empty")
        if cleaned.startswith("env:") and not cleaned[4:].strip():
            raise ValueError("Environment variable name after 'env:' cannot be empty")
        updated = self.store.set_provider_api_key(provider_id, cleaned)
        if updated is None:
            raise LookupError(f"Provider '{provider_id}' not found")
        return self._get_provider_with_status(provider_id)

    def unset_provider_key(self, provider_id: str, *, reset_to_env: bool = False) -> dict[str, Any]:
        """Clear a provider's API key, or restore its built-in default ``env:VAR`` reference."""
        existing = self.store.get_provider(provider_id, include_secret=False)
        if existing is None:
            raise LookupError(f"Provider '{provider_id}' not found")
        new_ref: str | None = None
        if reset_to_env:
            presets = {p.id: p.api_key_ref for p in default_provider_presets(self.settings)}
            new_ref = presets.get(provider_id)
        self.store.set_provider_api_key(provider_id, new_ref)
        return self._get_provider_with_status(provider_id)

    def _get_provider_with_status(self, provider_id: str) -> dict[str, Any]:
        raw = self.store.get_provider(provider_id, include_secret=True)
        if raw is None:
            raise LookupError(f"Provider '{provider_id}' not found")
        ref = raw.pop("api_key_ref", None)
        return {**raw, **_describe_key_status(ref, kind=raw["kind"])}

    def set_model_slot(
        self,
        slot_name: str,
        chain: list[dict[str, Any]],
        *,
        project_ref: str | None = None,
        node_override: str | None = None,
    ) -> dict[str, Any]:
        if slot_name not in VALID_SLOT_NAMES:
            raise ValueError(f"Unknown slot '{slot_name}'. Valid: {sorted(VALID_SLOT_NAMES)}")
        if not chain:
            raise ValueError("Fallback chain must contain at least one provider/model target")
        validated: list[dict[str, Any]] = []
        for entry in chain:
            mt = ModelTarget.model_validate(entry)
            if self.store.get_provider(mt.provider_id, include_secret=False) is None:
                raise LookupError(f"Provider '{mt.provider_id}' is not configured")
            validated.append(mt.model_dump())
        pid = self.resolve_project(project_ref)["id"] if project_ref else None
        return self.store.set_model_slot(
            slot_name=slot_name,
            chain=validated,
            node_override=node_override,
            project_id=pid,
        )

    def configure_langfuse(
        self,
        *,
        secret_key_ref: str | None = None,
        public_key: str | None = None,
        base_url: str | None = None,
        enabled: bool | None = None,
    ) -> dict[str, Any]:
        current = self.store.load_langfuse_config(fallback=self.settings.langfuse_from_env())
        new_cfg = LangfuseConfig(
            enabled=current.enabled if enabled is None else enabled,
            public_key=public_key if public_key is not None else current.public_key,
            secret_key_ref=secret_key_ref if secret_key_ref is not None else current.secret_key_ref,
            base_url=base_url if base_url is not None else current.base_url,
        )
        self.store.save_langfuse_config(new_cfg)
        if new_cfg.secret_key_ref and not new_cfg.secret_key_ref.startswith("env:"):
            try:
                self.store.db_path.chmod(0o600)
            except OSError:
                pass
        self.observability = ObservabilityManager(new_cfg)
        return new_cfg.to_safe_dict()

    def clear_langfuse_keys(self, *, reset_to_env: bool = False) -> dict[str, Any]:
        if reset_to_env:
            new_cfg = self.settings.langfuse_from_env()
        else:
            current = self.store.load_langfuse_config(fallback=self.settings.langfuse_from_env())
            new_cfg = LangfuseConfig(
                enabled=False,
                public_key=None,
                secret_key_ref=None,
                base_url=current.base_url,
            )
        self.store.save_langfuse_config(new_cfg)
        self.observability = ObservabilityManager(new_cfg)
        return new_cfg.to_safe_dict()

    async def test_provider(self, provider_id: str) -> dict[str, Any]:
        raw = self.store.get_provider(provider_id, include_secret=True)
        if raw is None:
            raise LookupError(f"Provider '{provider_id}' not found")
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

    # ------------------------------------------------------------------ LangGraph Execution (CLI & MCP)
    async def start_workflow(
        self,
        project_ref: str,
        graph_name: str,
        input_data: dict[str, Any],
        *,
        thread_id: str | None = None,
        on_event: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        """Run a specialist LangGraph workflow until completion or its next human interrupt() gate."""
        if graph_name not in GRAPH_BUILDERS:
            raise ValueError(f"Unknown workflow '{graph_name}'. Valid: {sorted(GRAPH_BUILDERS)}")
        proj = self.resolve_project(project_ref)
        run_id = new_id("run")
        tid = thread_id or new_id("th")
        trace_url = self.observability.build_trace_url(run_id)
        self.store.upsert_run(
            run_id=run_id,
            thread_id=tid,
            project_id=proj["id"],
            graph_name=graph_name,
            status="running",
            input_data=input_data,
            langfuse_trace_id=run_id if self.observability.enabled else None,
            langfuse_trace_url=trace_url,
        )
        return await self._invoke_graph(
            project=proj,
            run_id=run_id,
            thread_id=tid,
            graph_name=graph_name,
            invoke_arg={**input_data, "run_id": run_id},
            on_event=on_event,
        )

    async def resume_workflow(
        self,
        run_id: str,
        resume_payload: dict[str, Any],
        *,
        on_event: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        """Resume an interrupted LangGraph workflow run from its SQLite checkpoint."""
        row = self.store.get_run(run_id)
        if row is None:
            raise LookupError(f"Run '{run_id}' not found")
        proj = self.resolve_project(row["project_id"])
        self.store.upsert_run(
            run_id=run_id,
            thread_id=row["thread_id"],
            project_id=proj["id"],
            graph_name=row["graph_name"],
            status="running",
            interrupt_data=None,
        )
        return await self._invoke_graph(
            project=proj,
            run_id=run_id,
            thread_id=row["thread_id"],
            graph_name=row["graph_name"],
            invoke_arg=Command(resume=resume_payload),
            on_event=on_event,
        )

    async def _invoke_graph(
        self,
        *,
        project: dict[str, Any],
        run_id: str,
        thread_id: str,
        graph_name: str,
        invoke_arg: Any,
        on_event: Callable[[dict[str, Any]], None] | None,
    ) -> dict[str, Any]:
        kb = self.get_kb(project)
        md = self.get_md_store(project)
        router = self.build_router()
        packer = ContextPacker(kb=kb, md_store=md, craft_registry=self.craft_registry)

        async with AsyncSqliteSaver.from_conn_string(str(self.settings.checkpoints_db_path)) as saver:
            rt = GraphRuntime(
                project_id=project["id"],
                kb=kb,
                md_store=md,
                store=self.store,
                router=router,
                craft_registry=self.craft_registry,
                packer=packer,
                checkpointer=saver,
                observability=self.observability,
                git_auto_commit=bool(project.get("git_auto_commit")),
                auto_approve_minor=bool(project.get("auto_approve_minor")),
                event_sink=on_event,
            )
            graph = GRAPH_BUILDERS[graph_name](rt)
            cfg = rt.build_config(thread_id=thread_id, run_id=run_id, graph_name=graph_name)
            try:
                result = await graph.ainvoke(invoke_arg, config=cfg)
                if isinstance(result, dict) and "__interrupt__" in result and result["__interrupt__"]:
                    intr = result["__interrupt__"][0].value
                    clean = {k: v for k, v in result.items() if k != "__interrupt__"}
                    return self.store.upsert_run(
                        run_id=run_id,
                        thread_id=thread_id,
                        project_id=project["id"],
                        graph_name=graph_name,
                        status="interrupted",
                        output_data=clean,
                        interrupt_data=intr,
                    )
                clean_out = result if isinstance(result, dict) else {"result": result}
                return self.store.upsert_run(
                    run_id=run_id,
                    thread_id=thread_id,
                    project_id=project["id"],
                    graph_name=graph_name,
                    status="completed",
                    output_data=clean_out,
                    interrupt_data=None,
                )
            except Exception as exc:
                self.store.upsert_run(
                    run_id=run_id,
                    thread_id=thread_id,
                    project_id=project["id"],
                    graph_name=graph_name,
                    status="error",
                    error_message=str(exc),
                )
                raise
            finally:
                self.observability.flush()
