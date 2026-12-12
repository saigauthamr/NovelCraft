"""Local SQLite operational database for NovelCraft.

Stores registered Projects, LLM provider configs & Model Slot chains, workflow run
metadata, LLM call & fallback telemetry, delivered draft snapshots (for edit learning),
file sync hashes, and app-local observability settings.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from novelcraft.config.settings import LangfuseConfig, mask_secret


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


SCHEMA_SQL = """
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    slug TEXT UNIQUE NOT NULL,
    title TEXT NOT NULL,
    root_path TEXT UNIQUE NOT NULL,
    neo4j_database TEXT NOT NULL,
    git_auto_commit INTEGER NOT NULL DEFAULT 0,
    auto_approve_minor INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    last_opened_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS providers (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    base_url TEXT,
    api_key_ref TEXT,
    default_headers_json TEXT NOT NULL DEFAULT '{}',
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS model_slots (
    id TEXT PRIMARY KEY,
    slot_name TEXT NOT NULL,
    node_override TEXT,
    project_id TEXT,
    chain_json TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(slot_name, node_override, project_id)
);

CREATE TABLE IF NOT EXISTS workflow_runs (
    run_id TEXT PRIMARY KEY,
    thread_id TEXT NOT NULL,
    project_id TEXT NOT NULL,
    graph_name TEXT NOT NULL,
    status TEXT NOT NULL,
    input_json TEXT NOT NULL DEFAULT '{}',
    output_json TEXT,
    interrupt_json TEXT,
    error_message TEXT,
    langfuse_trace_id TEXT,
    langfuse_trace_url TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_workflow_runs_project ON workflow_runs(project_id, created_at DESC);

CREATE TABLE IF NOT EXISTS llm_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT,
    project_id TEXT,
    slot_name TEXT NOT NULL,
    node_name TEXT,
    provider_id TEXT NOT NULL,
    model_id TEXT NOT NULL,
    attempt_index INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    failure_kind TEXT,
    fallback_to_model TEXT,
    repacked_context INTEGER NOT NULL DEFAULT 0,
    input_tokens INTEGER,
    output_tokens INTEGER,
    latency_ms INTEGER,
    error_detail TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_llm_events_run ON llm_events(run_id, created_at);

CREATE TABLE IF NOT EXISTS delivered_snapshots (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    scene_id TEXT NOT NULL,
    chapter_number INTEGER NOT NULL,
    scene_number INTEGER NOT NULL,
    delivered_text TEXT NOT NULL,
    delivered_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(project_id, scene_id)
);

CREATE TABLE IF NOT EXISTS sync_hashes (
    project_id TEXT NOT NULL,
    rel_path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    last_synced_at TEXT NOT NULL,
    PRIMARY KEY(project_id, rel_path)
);

CREATE TABLE IF NOT EXISTS app_kv (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


class OperationalStore:
    """Thread-safe SQLite repository for NovelCraft operational state."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(SCHEMA_SQL)

    # ------------------------------------------------------------------ Projects
    def upsert_project(
        self,
        *,
        project_id: str,
        slug: str,
        title: str,
        root_path: str,
        neo4j_database: str,
        git_auto_commit: bool = False,
        auto_approve_minor: bool = False,
    ) -> dict[str, Any]:
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO projects (
                    id, slug, title, root_path, neo4j_database,
                    git_auto_commit, auto_approve_minor, created_at, last_opened_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    title = excluded.title,
                    root_path = excluded.root_path,
                    neo4j_database = excluded.neo4j_database,
                    git_auto_commit = excluded.git_auto_commit,
                    auto_approve_minor = excluded.auto_approve_minor,
                    last_opened_at = excluded.last_opened_at
                """,
                (
                    project_id,
                    slug,
                    title,
                    root_path,
                    neo4j_database,
                    int(git_auto_commit),
                    int(auto_approve_minor),
                    now,
                    now,
                ),
            )
        return self.get_project(project_id)  # type: ignore[return-value]

    def get_project(self, project_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
            return self._row_to_project(row) if row else None

    def get_project_by_slug(self, slug: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM projects WHERE slug = ?", (slug,)).fetchone()
            return self._row_to_project(row) if row else None

    def list_projects(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM projects ORDER BY last_opened_at DESC"
            ).fetchall()
            return [self._row_to_project(r) for r in rows]

    def delete_project(self, project_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
            conn.execute("DELETE FROM sync_hashes WHERE project_id = ?", (project_id,))
            conn.execute("DELETE FROM delivered_snapshots WHERE project_id = ?", (project_id,))
            conn.execute("DELETE FROM model_slots WHERE project_id = ?", (project_id,))
            return cur.rowcount > 0

    @staticmethod
    def _row_to_project(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "slug": row["slug"],
            "title": row["title"],
            "root_path": row["root_path"],
            "neo4j_database": row["neo4j_database"],
            "git_auto_commit": bool(row["git_auto_commit"]),
            "auto_approve_minor": bool(row["auto_approve_minor"]),
            "created_at": row["created_at"],
            "last_opened_at": row["last_opened_at"],
        }

    # ------------------------------------------------------------------ Providers
    def upsert_provider(
        self,
        *,
        provider_id: str,
        name: str,
        kind: str,
        base_url: str | None = None,
        api_key_ref: str | None = None,
        default_headers: dict[str, str] | None = None,
        enabled: bool = True,
    ) -> dict[str, Any]:
        now = _utc_now()
        headers_json = json.dumps(default_headers or {})
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO providers (
                    id, name, kind, base_url, api_key_ref,
                    default_headers_json, enabled, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name = excluded.name,
                    kind = excluded.kind,
                    base_url = excluded.base_url,
                    api_key_ref = CASE
                        WHEN excluded.api_key_ref IS NOT NULL THEN excluded.api_key_ref
                        ELSE providers.api_key_ref
                    END,
                    default_headers_json = excluded.default_headers_json,
                    enabled = excluded.enabled,
                    updated_at = excluded.updated_at
                """,
                (
                    provider_id,
                    name,
                    kind,
                    base_url,
                    api_key_ref,
                    headers_json,
                    int(enabled),
                    now,
                    now,
                ),
            )
        return self.get_provider(provider_id, include_secret=False)  # type: ignore[return-value]

    def get_provider(self, provider_id: str, *, include_secret: bool = False) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM providers WHERE id = ?", (provider_id,)).fetchone()
            return self._row_to_provider(row, include_secret=include_secret) if row else None

    def list_providers(self, *, include_secret: bool = False) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM providers ORDER BY name ASC").fetchall()
            return [self._row_to_provider(r, include_secret=include_secret) for r in rows]

    def set_provider_api_key(self, provider_id: str, api_key_ref: str | None) -> dict[str, Any] | None:
        """Explicitly set, update, or clear (None) a provider's api_key_ref."""
        now = _utc_now()
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE providers SET api_key_ref = ?, updated_at = ? WHERE id = ?",
                (api_key_ref, now, provider_id),
            )
            if cur.rowcount == 0:
                return None
        if api_key_ref and not api_key_ref.startswith("env:"):
            try:
                self.db_path.chmod(0o600)
            except OSError:
                pass
        return self.get_provider(provider_id, include_secret=False)

    def delete_provider(self, provider_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM providers WHERE id = ?", (provider_id,))
            return cur.rowcount > 0

    @staticmethod
    def _row_to_provider(row: sqlite3.Row, *, include_secret: bool) -> dict[str, Any]:
        data: dict[str, Any] = {
            "id": row["id"],
            "name": row["name"],
            "kind": row["kind"],
            "base_url": row["base_url"],
            "api_key_masked": mask_secret(row["api_key_ref"]),
            "default_headers": json.loads(row["default_headers_json"] or "{}"),
            "enabled": bool(row["enabled"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
        if include_secret:
            data["api_key_ref"] = row["api_key_ref"]
        return data

    # ------------------------------------------------------------------ Model Slots
    def set_model_slot(
        self,
        *,
        slot_name: str,
        chain: list[dict[str, Any]],
        node_override: str | None = None,
        project_id: str | None = None,
    ) -> dict[str, Any]:
        key_id = f"{project_id or 'global'}:{slot_name}:{node_override or '*'}"
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO model_slots (id, slot_name, node_override, project_id, chain_json, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    chain_json = excluded.chain_json,
                    updated_at = excluded.updated_at
                """,
                (key_id, slot_name, node_override, project_id, json.dumps(chain), now),
            )
        return {
            "id": key_id,
            "slot_name": slot_name,
            "node_override": node_override,
            "project_id": project_id,
            "chain": chain,
            "updated_at": now,
        }

    def list_model_slots(self, project_id: str | None = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if project_id is None:
                rows = conn.execute("SELECT * FROM model_slots ORDER BY slot_name, node_override").fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM model_slots
                    WHERE project_id IS NULL OR project_id = ?
                    ORDER BY project_id IS NULL, slot_name, node_override
                    """,
                    (project_id,),
                ).fetchall()
            return [
                {
                    "id": r["id"],
                    "slot_name": r["slot_name"],
                    "node_override": r["node_override"],
                    "project_id": r["project_id"],
                    "chain": json.loads(r["chain_json"]),
                    "updated_at": r["updated_at"],
                }
                for r in rows
            ]

    # ------------------------------------------------------------------ Workflow Runs & Telemetry
    def upsert_run(
        self,
        *,
        run_id: str,
        thread_id: str,
        project_id: str,
        graph_name: str,
        status: str,
        input_data: dict[str, Any] | None = None,
        output_data: dict[str, Any] | None = None,
        interrupt_data: dict[str, Any] | None = None,
        error_message: str | None = None,
        langfuse_trace_id: str | None = None,
        langfuse_trace_url: str | None = None,
    ) -> dict[str, Any]:
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO workflow_runs (
                    run_id, thread_id, project_id, graph_name, status,
                    input_json, output_json, interrupt_json, error_message,
                    langfuse_trace_id, langfuse_trace_url, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(run_id) DO UPDATE SET
                    status = excluded.status,
                    output_json = COALESCE(excluded.output_json, workflow_runs.output_json),
                    interrupt_json = excluded.interrupt_json,
                    error_message = excluded.error_message,
                    langfuse_trace_id = COALESCE(excluded.langfuse_trace_id, workflow_runs.langfuse_trace_id),
                    langfuse_trace_url = COALESCE(excluded.langfuse_trace_url, workflow_runs.langfuse_trace_url),
                    updated_at = excluded.updated_at
                """,
                (
                    run_id,
                    thread_id,
                    project_id,
                    graph_name,
                    status,
                    json.dumps(input_data or {}),
                    json.dumps(output_data) if output_data is not None else None,
                    json.dumps(interrupt_data) if interrupt_data is not None else None,
                    error_message,
                    langfuse_trace_id,
                    langfuse_trace_url,
                    now,
                    now,
                ),
            )
        return self.get_run(run_id)  # type: ignore[return-value]

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM workflow_runs WHERE run_id = ?", (run_id,)).fetchone()
            return self._row_to_run(row) if row else None

    def list_runs(self, project_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if project_id:
                rows = conn.execute(
                    "SELECT * FROM workflow_runs WHERE project_id = ? ORDER BY created_at DESC LIMIT ?",
                    (project_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM workflow_runs ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            return [self._row_to_run(r) for r in rows]

    @staticmethod
    def _row_to_run(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "run_id": row["run_id"],
            "thread_id": row["thread_id"],
            "project_id": row["project_id"],
            "graph_name": row["graph_name"],
            "status": row["status"],
            "input": json.loads(row["input_json"] or "{}"),
            "output": json.loads(row["output_json"]) if row["output_json"] else None,
            "interrupt": json.loads(row["interrupt_json"]) if row["interrupt_json"] else None,
            "error_message": row["error_message"],
            "langfuse_trace_id": row["langfuse_trace_id"],
            "langfuse_trace_url": row["langfuse_trace_url"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def record_llm_event(
        self,
        *,
        slot_name: str,
        provider_id: str,
        model_id: str,
        status: str,
        run_id: str | None = None,
        project_id: str | None = None,
        node_name: str | None = None,
        attempt_index: int = 0,
        failure_kind: str | None = None,
        fallback_to_model: str | None = None,
        repacked_context: bool = False,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        latency_ms: int | None = None,
        error_detail: str | None = None,
    ) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO llm_events (
                    run_id, project_id, slot_name, node_name, provider_id, model_id,
                    attempt_index, status, failure_kind, fallback_to_model,
                    repacked_context, input_tokens, output_tokens, latency_ms,
                    error_detail, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    project_id,
                    slot_name,
                    node_name,
                    provider_id,
                    model_id,
                    attempt_index,
                    status,
                    failure_kind,
                    fallback_to_model,
                    int(repacked_context),
                    input_tokens,
                    output_tokens,
                    latency_ms,
                    error_detail,
                    _utc_now(),
                ),
            )
            return int(cur.lastrowid or 0)

    def list_llm_events(self, run_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if run_id:
                rows = conn.execute(
                    "SELECT * FROM llm_events WHERE run_id = ? ORDER BY id ASC LIMIT ?",
                    (run_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM llm_events ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            return [dict(r) for r in rows]

    # ------------------------------------------------------------------ Delivered Snapshots
    def save_delivered_snapshot(
        self,
        *,
        project_id: str,
        scene_id: str,
        chapter_number: int,
        scene_number: int,
        delivered_text: str,
        delivered_hash: str,
    ) -> None:
        snap_id = f"{project_id}:{scene_id}"
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO delivered_snapshots (
                    id, project_id, scene_id, chapter_number, scene_number,
                    delivered_text, delivered_hash, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(project_id, scene_id) DO UPDATE SET
                    delivered_text = excluded.delivered_text,
                    delivered_hash = excluded.delivered_hash,
                    created_at = excluded.created_at
                """,
                (
                    snap_id,
                    project_id,
                    scene_id,
                    chapter_number,
                    scene_number,
                    delivered_text,
                    delivered_hash,
                    _utc_now(),
                ),
            )

    def get_delivered_snapshot(self, project_id: str, scene_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM delivered_snapshots WHERE project_id = ? AND scene_id = ?",
                (project_id, scene_id),
            ).fetchone()
            return dict(row) if row else None

    def delete_delivered_snapshot(self, project_id: str, scene_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM delivered_snapshots WHERE project_id = ? AND scene_id = ?",
                (project_id, scene_id),
            )
            return cur.rowcount > 0

    def list_delivered_scene_ids(self, project_id: str) -> list[str]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT scene_id FROM delivered_snapshots WHERE project_id = ? ORDER BY created_at DESC",
                (project_id,),
            ).fetchall()
            return [r["scene_id"] for r in rows]

    # ------------------------------------------------------------------ Sync Hashes
    def set_sync_hash(self, project_id: str, rel_path: str, sha256: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO sync_hashes (project_id, rel_path, sha256, last_synced_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(project_id, rel_path) DO UPDATE SET
                    sha256 = excluded.sha256,
                    last_synced_at = excluded.last_synced_at
                """,
                (project_id, rel_path, sha256, _utc_now()),
            )

    def get_sync_hashes(self, project_id: str) -> dict[str, str]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT rel_path, sha256 FROM sync_hashes WHERE project_id = ?",
                (project_id,),
            ).fetchall()
            return {r["rel_path"]: r["sha256"] for r in rows}

    # ------------------------------------------------------------------ App KV (Langfuse etc.)
    def set_kv(self, key: str, value: dict[str, Any]) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO app_kv (key, value_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value_json = excluded.value_json,
                    updated_at = excluded.updated_at
                """,
                (key, json.dumps(value), _utc_now()),
            )

    def get_kv(self, key: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT value_json FROM app_kv WHERE key = ?", (key,)).fetchone()
            return json.loads(row["value_json"]) if row else None

    def save_langfuse_config(self, cfg: LangfuseConfig) -> None:
        self.set_kv("langfuse", cfg.model_dump())

    def load_langfuse_config(self, fallback: LangfuseConfig | None = None) -> LangfuseConfig:
        raw = self.get_kv("langfuse")
        if raw is None:
            return fallback or LangfuseConfig()
        return LangfuseConfig.model_validate(raw)
