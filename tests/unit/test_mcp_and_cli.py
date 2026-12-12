"""Unit tests for the NovelCraft MCP server (MCP SDK v2) and Typer CLI."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from typer.testing import CliRunner

import novelcraft.cli as cli_module
from novelcraft.config import AppSettings
from novelcraft.domain import ModelTarget
from novelcraft.kb import InMemoryKnowledgeBase
from novelcraft.llm import ModelRouter, ProviderConfig
from novelcraft.mcp import create_mcp_server
from novelcraft.service import NovelCraftService


@dataclass
class _FakeResp:
    content: str
    response_metadata: dict[str, Any]
    usage_metadata: dict[str, Any]


class _FakeModel:
    async def ainvoke(self, messages: list[Any], config: Any = None) -> _FakeResp:
        prompt = "\n".join(str(getattr(m, "content", m)) for m in messages)
        if "Audit this drafted scene" in prompt:
            return _FakeResp(
                content=json.dumps({"alive_elements": ["Lantern glow"], "findings": []}),
                response_metadata={},
                usage_metadata={},
            )
        if "Extract structured Story Bible" in prompt:
            return _FakeResp(
                content=json.dumps(
                    {
                        "scene_summary": "Mara checks the harbor beacon.",
                        "candidate_facts": [
                            {
                                "tier": "major",
                                "entity_kind": "StateAssertion",
                                "subject_name": "Mara",
                                "predicate": "LOCATION",
                                "value": "North Beacon",
                                "summary": "Mara arrived at North Beacon.",
                            }
                        ],
                        "proposed_voice_rules": [],
                    }
                ),
                response_metadata={},
                usage_metadata={},
            )
        return _FakeResp(
            content="Salt wind rattled the shutter as Mara lit the brass lantern at North Beacon.",
            response_metadata={},
            usage_metadata={},
        )


class _FakeEmbeddings:
    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        return [[0.8, 0.2, 0.0, 0.0] for _ in texts]


def _make_test_service(tmp_path: Path) -> NovelCraftService:
    settings = AppSettings(
        NOVELCRAFT_DATA_DIR=tmp_path / "data",
        NOVELCRAFT_PROJECTS_DIR=tmp_path / "projects",
    )
    kbs: dict[str, InMemoryKnowledgeBase] = {}

    def kb_factory(pid: str, _db: str) -> InMemoryKnowledgeBase:
        kbs.setdefault(pid, InMemoryKnowledgeBase(pid))
        return kbs[pid]

    def router_factory(store: Any, obs: Any) -> ModelRouter:
        providers = {"fake": ProviderConfig(id="fake", name="Fake", kind="openai_compat", base_url="http://fake")}
        chain = [ModelTarget(provider_id="fake", model_id="fake-1", context_window=32_000)]
        slots = {
            (None, s, None): chain
            for s in ("planner", "drafter", "critic", "reviser", "extractor", "embedding")
        }
        return ModelRouter(
            providers=providers,
            slots=slots,
            store=store,
            observability=obs,
            chat_model_factory=lambda _p, _t: _FakeModel(),
            embedding_model_factory=lambda _p, _t: _FakeEmbeddings(),
        )

    return NovelCraftService(settings, kb_factory=kb_factory, router_factory=router_factory)


def _decode_tool_result(res: Any) -> Any:
    """Decode MCP SDK v2 CallToolResult into Python data."""
    sc = getattr(res, "structured_content", None) or getattr(res, "structuredContent", None)
    if sc is not None:
        return sc.get("result", sc) if isinstance(sc, dict) else sc
    blocks = getattr(res, "content", res)
    if isinstance(blocks, list) and blocks:
        decoded = []
        for blk in blocks:
            txt = getattr(blk, "text", None)
            if isinstance(txt, str):
                try:
                    decoded.append(json.loads(txt))
                except json.JSONDecodeError:
                    decoded.append(txt)
        return decoded[0] if len(decoded) == 1 else decoded
    return res


async def test_mcp_server_tools_resources_and_workflow_roundtrip(tmp_path: Path) -> None:
    svc = _make_test_service(tmp_path)
    mcp = create_mcp_server(service=svc)

    tools = await mcp.list_tools()
    tool_names = {t.name for t in tools}
    assert {
        "novelcraft_health",
        "novelcraft_create_project",
        "novelcraft_kb_search",
        "novelcraft_kb_continuity",
        "novelcraft_check_prose",
        "novelcraft_pack_context",
        "novelcraft_start_workflow",
        "novelcraft_resume_run",
    } <= tool_names

    # Health & Create project via MCP
    health = _decode_tool_result(await mcp.call_tool("novelcraft_health", {}))
    assert health["status"] == "ok"
    assert health["craft_registry"]["checks"] > 200

    proj = _decode_tool_result(await mcp.call_tool("novelcraft_create_project", {"title": "North Beacon"}))
    slug = proj["slug"]
    assert slug == "north-beacon"

    # Upsert entity (with vector embedding) & run Hybrid GraphRAG search
    await mcp.call_tool(
        "novelcraft_kb_upsert_entity",
        {"project": slug, "kind": "Character", "name": "Mara", "summary": "Harbor lighthouse keeper."},
    )
    hits = _decode_tool_result(
        await mcp.call_tool("novelcraft_kb_search", {"project": slug, "query": "lighthouse keeper"})
    )
    assert any(h["title"] == "Mara" for h in hits)

    # Deterministic prose check via MCP
    chk = _decode_tool_result(
        await mcp.call_tool("novelcraft_check_prose", {"prose": "His chest tightened like a drum.", "project": slug})
    )
    assert chk["habit_counts"]["body_reports"] == 1

    # ContextPacker via MCP
    packed = _decode_tool_result(
        await mcp.call_tool(
            "novelcraft_pack_context",
            {"project": slug, "rough_draft": "Mara checks North Beacon.", "context_window": 16000},
        )
    )
    assert packed["used_tokens"] > 0
    assert "Mara" in packed["system_text"]

    # Interrupt-gated scene_pipeline over MCP
    sc = svc.create_scene(slug, chapter_number=1, scene_number=1, title="Lantern Watch", rough_draft="Mara lights the lamp.")
    run1 = _decode_tool_result(
        await mcp.call_tool(
            "novelcraft_start_workflow",
            {
                "project": slug,
                "graph_name": "scene_pipeline",
                "input_data": {
                    "scene_id": sc["id"],
                    "chapter_number": 1,
                    "scene_number": 1,
                    "global_seq": 1,
                    "scene_title": "Lantern Watch",
                    "rough_draft": "Mara lights the lamp.",
                    "mode": "quick",
                },
            },
        )
    )
    assert run1["status"] == "interrupted"
    assert run1["interrupt"]["gate"] == "human_review"

    run2 = _decode_tool_result(
        await mcp.call_tool(
            "novelcraft_resume_run",
            {"run_id": run1["run_id"], "payload": {"decision": "accept", "edited_text": run1["interrupt"]["draft_text"]}},
        )
    )
    assert run2["status"] == "interrupted"
    assert run2["interrupt"]["gate"] == "kb_approval"

    fact_ids = [c["id"] for c in run2["interrupt"]["candidate_facts"]]
    run3 = _decode_tool_result(
        await mcp.call_tool(
            "novelcraft_resume_run",
            {"run_id": run1["run_id"], "payload": {"approved_fact_ids": fact_ids}},
        )
    )
    assert run3["status"] == "completed"
    assert run3["output"]["commit_result"]["committed_facts"] == 1

    # Verify MCP resources
    res_projects = await mcp.read_resource("novelcraft://projects")
    raw_txt = res_projects[0].content if isinstance(res_projects, list) else str(res_projects)
    assert "north-beacon" in raw_txt


def test_cli_full_command_surface(tmp_path: Path, monkeypatch: Any) -> None:
    svc = _make_test_service(tmp_path)
    monkeypatch.setattr(cli_module, "_SERVICE_FACTORY", lambda: svc)
    # Prevent svc.close() from wiping our shared test double between CLI calls
    monkeypatch.setattr(svc, "close", lambda: None)

    runner = CliRunner()

    # doctor
    r_doc = runner.invoke(cli_module.app, ["doctor", "--json"])
    assert r_doc.exit_code == 0, r_doc.output
    assert json.loads(r_doc.output)["status"] == "ok"

    # project create + list + next + sync-scan
    r_create = runner.invoke(cli_module.app, ["project", "create", "Beacon Tales", "--json"])
    assert r_create.exit_code == 0, r_create.output
    proj = json.loads(r_create.output)
    slug = proj["slug"]

    r_list = runner.invoke(cli_module.app, ["project", "list", "--json"])
    assert r_list.exit_code == 0 and len(json.loads(r_list.output)) == 1

    r_next = runner.invoke(cli_module.app, ["project", "next", slug, "--json"])
    assert r_next.exit_code == 0 and "recommended" in json.loads(r_next.output)

    # scene create + list + non-interactive draft + resume
    r_sc = runner.invoke(
        cli_module.app,
        ["scene", "create", slug, "-c", "1", "-n", "1", "-t", "Pier Fog", "-r", "Mara checks the pier.", "--json"],
    )
    assert r_sc.exit_code == 0, r_sc.output
    sc_id = json.loads(r_sc.output)["id"]

    r_draft = runner.invoke(
        cli_module.app,
        ["scene", "draft", slug, sc_id, "--mode", "quick", "--non-interactive", "--json"],
    )
    assert r_draft.exit_code == 0, r_draft.output
    draft_run = json.loads(r_draft.output)
    assert draft_run["status"] == "interrupted"
    assert draft_run["interrupt"]["gate"] == "human_review"

    r_res = runner.invoke(
        cli_module.app,
        [
            "scene",
            "resume",
            draft_run["run_id"],
            "--payload-json",
            json.dumps({"decision": "accept", "edited_text": draft_run["interrupt"]["draft_text"]}),
            "--json",
        ],
    )
    assert r_res.exit_code == 0, r_res.output
    kb_run = json.loads(r_res.output)
    assert kb_run["interrupt"]["gate"] == "kb_approval"

    # deterministic file check
    sample_md = tmp_path / "draft.md"
    sample_md.write_text("She felt cold and her chest tightened.", encoding="utf-8")
    r_chk = runner.invoke(cli_module.app, ["check", str(sample_md), "--project", slug, "--json"])
    assert r_chk.exit_code == 0, r_chk.output
    assert json.loads(r_chk.output)["habit_counts"]["body_reports"] == 1

    # kb + provider commands
    assert runner.invoke(cli_module.app, ["kb", "entities", slug, "--json"]).exit_code == 0
    assert runner.invoke(cli_module.app, ["kb", "search", slug, "beacon", "--json"]).exit_code == 0
    assert runner.invoke(cli_module.app, ["kb", "promises", slug, "--json"]).exit_code == 0
    assert runner.invoke(cli_module.app, ["kb", "voice", slug, "--json"]).exit_code == 0
    assert runner.invoke(cli_module.app, ["provider", "list", "--json"]).exit_code == 0
    assert runner.invoke(cli_module.app, ["provider", "slots", "--json"]).exit_code == 0


def test_cli_api_key_and_provider_management(tmp_path: Path, monkeypatch: Any) -> None:
    svc = _make_test_service(tmp_path)
    monkeypatch.setattr(cli_module, "_SERVICE_FACTORY", lambda: svc)
    monkeypatch.setattr(svc, "close", lambda: None)

    runner = CliRunner()

    # 1. List keys (providers + langfuse, no raw secrets)
    r_list = runner.invoke(cli_module.app, ["key", "list", "--json"])
    assert r_list.exit_code == 0, r_list.output
    keys = json.loads(r_list.output)
    targets = {k["target"] for k in keys}
    assert {"gemini", "openrouter", "openai", "anthropic", "ollama", "lmstudio", "langfuse"} <= targets

    # 2. Set raw key via --value (ensure raw secret is NEVER echoed in stdout)
    secret_val = "sk-test-super-secret-value-987654"
    r_set = runner.invoke(cli_module.app, ["key", "set", "gemini", "--value", secret_val, "--json"])
    assert r_set.exit_code == 0, r_set.output
    assert secret_val not in r_set.output
    set_data = json.loads(r_set.output)
    assert set_data["key_status"] == "active_stored"
    assert set_data["api_key_masked"] == "sk-t...7654"
    assert svc.store.get_provider("gemini", include_secret=True)["api_key_ref"] == secret_val  # type: ignore[index]

    # 3. Set key via --stdin (avoids shell history)
    stdin_secret = "sk-stdin-another-secret-4321"
    r_stdin = runner.invoke(cli_module.app, ["key", "set", "openai", "--stdin", "--json"], input=stdin_secret + "\n")
    assert r_stdin.exit_code == 0, r_stdin.output
    assert stdin_secret not in r_stdin.output
    assert json.loads(r_stdin.output)["api_key_masked"] == "sk-s...4321"

    # 4. Bind to env var
    monkeypatch.setenv("CUSTOM_GEMINI_TOKEN", "fake-env-token")
    r_env = runner.invoke(cli_module.app, ["provider", "set-key", "gemini", "--env-var", "CUSTOM_GEMINI_TOKEN", "--json"])
    assert r_env.exit_code == 0, r_env.output
    env_data = json.loads(r_env.output)
    assert env_data["api_key_masked"] == "env:CUSTOM_GEMINI_TOKEN"
    assert env_data["key_status"] == "active_env"
    assert env_data["key_resolved"] is True

    # 5. Unset key and restore default env binding
    r_unset = runner.invoke(cli_module.app, ["key", "unset", "gemini", "--json"])
    assert r_unset.exit_code == 0, r_unset.output
    assert json.loads(r_unset.output)["key_status"] == "unset"

    r_reset = runner.invoke(cli_module.app, ["provider", "unset-key", "gemini", "--use-env", "--json"])
    assert r_reset.exit_code == 0, r_reset.output
    assert json.loads(r_reset.output)["api_key_masked"] == "env:GOOGLE_API_KEY"

    # 6. Langfuse key management
    lf_secret = "sk-lf-secret-token-12345678"
    r_lf = runner.invoke(
        cli_module.app,
        [
            "key",
            "set",
            "langfuse",
            "--value",
            lf_secret,
            "--public-key",
            "pk-lf-public-12345678",
            "--base-url",
            "http://localhost:3000",
            "--json",
        ],
    )
    assert r_lf.exit_code == 0, r_lf.output
    assert lf_secret not in r_lf.output
    lf_data = json.loads(r_lf.output)
    assert lf_data["enabled"] is True
    assert lf_data["configured"] is True

    r_lf_clear = runner.invoke(cli_module.app, ["key", "unset", "langfuse", "--json"])
    assert r_lf_clear.exit_code == 0, r_lf_clear.output
    assert json.loads(r_lf_clear.output)["configured"] is False

    # 7. Custom provider CRUD + Model Slot Fallback Chain (preserving OpenRouter slashes)
    r_add = runner.invoke(
        cli_module.app,
        [
            "provider",
            "add",
            "local-vllm",
            "--kind",
            "openai_compat",
            "--name",
            "Local vLLM",
            "--base-url",
            "http://localhost:9000/v1",
            "--env-var",
            "VLLM_API_KEY",
            "--header",
            "X-Client=NovelCraft",
            "--json",
        ],
    )
    assert r_add.exit_code == 0, r_add.output
    add_data = json.loads(r_add.output)
    assert add_data["id"] == "local-vllm"
    assert add_data["default_headers"] == {"X-Client": "NovelCraft"}

    r_slot = runner.invoke(
        cli_module.app,
        [
            "provider",
            "set-slot",
            "drafter",
            "local-vllm/qwen-32b",
            "openrouter/anthropic/claude-sonnet-4",
            "--context-window",
            "64000",
            "--json",
        ],
    )
    assert r_slot.exit_code == 0, r_slot.output
    slot_data = json.loads(r_slot.output)
    assert slot_data["slot_name"] == "drafter"
    assert slot_data["chain"][0]["provider_id"] == "local-vllm"
    assert slot_data["chain"][0]["model_id"] == "qwen-32b"
    assert slot_data["chain"][1]["provider_id"] == "openrouter"
    assert slot_data["chain"][1]["model_id"] == "anthropic/claude-sonnet-4"

    r_rm = runner.invoke(cli_module.app, ["provider", "remove", "local-vllm", "--json"])
    assert r_rm.exit_code == 0, r_rm.output
    assert json.loads(r_rm.output)["deleted"] is True
