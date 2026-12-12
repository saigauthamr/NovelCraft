"""NovelCraft CLI (Typer + Rich) over the headless NovelCraftService core."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Annotated, Any

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from novelcraft import __version__
from novelcraft.config import AppSettings
from novelcraft.service import NovelCraftService, ProjectNotFoundError

console = Console()

app = typer.Typer(name="novelcraft", help="NovelCraft novel-writing assistant CLI & MCP server.", no_args_is_help=True)
project_app = typer.Typer(help="Manage NovelCraft story projects.")
scene_app = typer.Typer(help="Create, draft, review, resume, and assemble scenes & chapters.")
kb_app = typer.Typer(help="Query Neo4j/DozerDB Story Bible, continuity, Hybrid GraphRAG, promises, and voice.")
provider_app = typer.Typer(help="Configure and test LLM/embedding providers, API keys, and Model Slot chains.")
key_app = typer.Typer(help="Manage provider and Langfuse API keys securely (stored locally, never in story folders).")

app.add_typer(project_app, name="project")
app.add_typer(scene_app, name="scene")
app.add_typer(kb_app, name="kb")
app.add_typer(provider_app, name="provider")
app.add_typer(key_app, name="key")

# Optional service factory hook for deterministic CLI testing
_SERVICE_FACTORY: Any = None


def _get_service() -> NovelCraftService:
    if callable(_SERVICE_FACTORY):
        return _SERVICE_FACTORY()
    return NovelCraftService(AppSettings())


def _print_json(data: Any) -> None:
    typer.echo(json.dumps(data, indent=2, default=str))


def _fail(msg: str) -> None:
    typer.secho(f"Error: {msg}", fg=typer.colors.RED, err=True)
    raise typer.Exit(code=1)


# ------------------------------------------------------------------ Top-level commands
@app.command()
def version() -> None:
    """Print NovelCraft version."""
    typer.echo(f"novelcraft {__version__}")


@app.command()
def serve(
    host: str = typer.Option("127.0.0.1", help="Host interface to bind."),
    port: int = typer.Option(8000, help="Port to bind."),
    reload: bool = typer.Option(False, help="Enable uvicorn auto-reload for development."),
) -> None:
    """Run the NovelCraft FastAPI server and Web UI."""
    import uvicorn

    uvicorn.run(
        "novelcraft.api.app:create_app",
        factory=True,
        host=host,
        port=port,
        reload=reload,
    )


@app.command()
def mcp(
    transport: str = typer.Option("stdio", help="MCP transport: stdio | streamable-http | sse"),
    host: str = typer.Option("127.0.0.1", help="Bind host for HTTP transports."),
    port: int = typer.Option(8001, help="Bind port for HTTP transports."),
) -> None:
    """Start the NovelCraft Model Context Protocol (MCP) server."""
    from novelcraft.mcp import create_mcp_server

    svc = _get_service()
    server = create_mcp_server(service=svc)
    try:
        if transport == "stdio":
            server.run(transport="stdio")
        elif transport == "streamable-http":
            import uvicorn

            uvicorn.run(server.streamable_http_app(), host=host, port=port)
        elif transport == "sse":
            import uvicorn

            uvicorn.run(server.sse_app(), host=host, port=port)
        else:
            _fail(f"Unsupported transport '{transport}'. Choose stdio, streamable-http, or sse.")
    finally:
        svc.close()


@app.command()
def doctor(as_json: bool = typer.Option(False, "--json", help="Emit JSON output.")) -> None:
    """Check DozerDB/Neo4j connectivity, Craft Registry, providers, Model Slots, and Langfuse."""
    svc = _get_service()
    try:
        info = svc.health()
        if as_json:
            _print_json(info)
            return
        neo = info["neo4j"]
        lf = info["langfuse"]
        reg = info["craft_registry"]
        table = Table(title=f"NovelCraft Doctor (v{info['version']})", show_header=True)
        table.add_column("Component", style="cyan")
        table.add_column("Status", style="bold")
        table.add_column("Details")
        table.add_row(
            "Neo4j / DozerDB",
            "[green]Connected[/green]" if neo["connected"] else "[yellow]Offline[/yellow]",
            f"mode={neo['isolation_mode']} uri={neo['uri']}",
        )
        table.add_row(
            "Craft Registry",
            "[green]Loaded[/green]",
            f"{reg['checks']} checks across {reg['frameworks']} frameworks",
        )
        table.add_row(
            "Langfuse v3",
            "[green]Active[/green]" if lf["configured"] else "[dim]Disabled[/dim]",
            str(lf.get("base_url") or "not configured"),
        )
        table.add_row(
            "Local Store",
            "[green]Ready[/green]",
            f"{info['projects_count']} projects · {info['providers_count']} providers · {info['model_slots_count']} slots",
        )
        console.print(table)
    finally:
        svc.close()


@app.command()
def check(
    file: Annotated[Path, typer.Argument(exists=True, readable=True, help="Path to a Markdown scene or chapter file.")],
    project: str | None = typer.Option(None, "--project", "-p", help="Optional project ID/slug for kb/vocab.md terms."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Run zero-LLM deterministic prose habit counter and vocabulary/surface checks on a file."""
    svc = _get_service()
    try:
        prose = file.read_text(encoding="utf-8")
        report = svc.check_prose(prose, project_ref=project)
        if as_json:
            _print_json(report)
            return
        console.print(
            Panel(
                f"[bold]{file.name}[/bold] · {report['word_count']} words · "
                f"Habit density: [yellow]{report['density_per_1k']}/1k[/yellow]\n"
                + "  ".join(f"{k}={v}" for k, v in report["habit_counts"].items()),
                title="Deterministic Prose Check",
            )
        )
        if not report["findings"]:
            console.print("[green]No deterministic findings.[/green]")
        else:
            for f in report["findings"]:
                loc = f"L{f['line_number']} " if f.get("line_number") else ""
                console.print(f"- [{f['severity']}] {loc}{f['message']}")
    except ProjectNotFoundError as exc:
        _fail(str(exc))
    finally:
        svc.close()


# ------------------------------------------------------------------ Project commands
@project_app.command("list")
def project_list(as_json: bool = typer.Option(False, "--json", help="Emit JSON output.")) -> None:
    """List registered story projects."""
    svc = _get_service()
    try:
        rows = svc.list_projects()
        if as_json:
            _print_json(rows)
            return
        if not rows:
            console.print("No projects yet. Run `novelcraft project create <title>` or `attach`.")
            return
        table = Table(title="NovelCraft Projects")
        table.add_column("ID", style="dim")
        table.add_column("Slug", style="cyan")
        table.add_column("Title", style="bold")
        table.add_column("DozerDB")
        table.add_column("Path")
        for r in rows:
            table.add_row(r["id"], r["slug"], r["title"], r["neo4j_database"], r["root_path"])
        console.print(table)
    finally:
        svc.close()


@project_app.command("create")
def project_create(
    title: str = typer.Argument(..., help="Story title."),
    path: str | None = typer.Option(None, "--path", help="Optional target folder path."),
    git_auto_commit: bool = typer.Option(False, "--git-auto-commit", help="Auto-commit accepted scenes to Git."),
    auto_approve_minor: bool = typer.Option(False, "--auto-approve-minor", help="Auto-approve minor facts."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Create and scaffold a new story project."""
    svc = _get_service()
    try:
        proj = svc.create_project(
            title=title,
            root_path=path,
            git_auto_commit=git_auto_commit,
            auto_approve_minor=auto_approve_minor,
        )
        if as_json:
            _print_json(proj)
            return
        console.print(f"[green]Created project[/green] {proj['title']} ({proj['id']}, slug={proj['slug']}) at {proj['root_path']}")
    finally:
        svc.close()


@project_app.command("attach")
def project_attach(
    title: str = typer.Argument(..., help="Story title."),
    path: str = typer.Argument(..., help="Existing folder path on disk."),
    git_auto_commit: bool = typer.Option(False, "--git-auto-commit"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Attach an existing Markdown or fiction-craft-skills story folder."""
    svc = _get_service()
    try:
        proj = svc.attach_project(title=title, root_path=path, git_auto_commit=git_auto_commit)
        if as_json:
            _print_json(proj)
            return
        console.print(f"[green]Attached project[/green] {proj['title']} ({proj['id']}, slug={proj['slug']})")
    except FileNotFoundError as exc:
        _fail(str(exc))
    finally:
        svc.close()


@project_app.command("next")
def project_next(
    project: str = typer.Argument(..., help="Project ID or slug."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Run the zero-LLM deterministic `story-next` recommender."""
    svc = _get_service()
    try:
        report = svc.story_next(project)
        if as_json:
            _print_json(report)
            return
        rec = report.get("recommended")
        stats = report.get("stats", {})
        if rec:
            console.print(
                Panel(
                    f"[bold]{rec['title']}[/bold]\n{rec['reason']}\nWorkflow: [cyan]{rec['workflow']}[/cyan]",
                    title="Story Next Recommendation",
                )
            )
        console.print(
            f"Chapters: {stats.get('chapters', 0)} · Scenes accepted: {stats.get('scenes_accepted', 0)}/{stats.get('scenes_total', 0)} · "
            f"Flagged: {stats.get('scenes_flagged', 0)} · Open promises: {stats.get('open_promises', 0)} · "
            f"External drifts: {stats.get('external_sync_drifts', 0)}"
        )
    except ProjectNotFoundError as exc:
        _fail(str(exc))
    finally:
        svc.close()


@project_app.command("sync-scan")
def project_sync_scan(
    project: str = typer.Argument(..., help="Project ID or slug."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Detect external Markdown edits since the last Neo4j sync."""
    svc = _get_service()
    try:
        drifts = svc.sync_scan(project)
        if as_json:
            _print_json(drifts)
            return
        if not drifts:
            console.print("[green]All tracked Markdown files are in sync.[/green]")
            return
        for d in drifts:
            console.print(f"- [{d['status']}] {d['rel_path']}")
    except ProjectNotFoundError as exc:
        _fail(str(exc))
    finally:
        svc.close()


@project_app.command("adopt")
def project_adopt(
    project: str = typer.Argument(..., help="Project ID or slug."),
    mode: str = typer.Option("adopt", help="adopt | sync"),
    auto_approve: bool = typer.Option(False, "--auto-approve", help="Approve extracted entities without prompting."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Import/index an attached story folder (or sync drifted Markdown files) into Neo4j."""
    svc = _get_service()
    try:
        res = asyncio.run(svc.start_workflow(project, "adopt_sync", {"mode": mode}))
        if res["status"] == "interrupted" and (auto_approve or (sys.stdin.isatty() and not as_json)):
            intr = res.get("interrupt") or {}
            ents = intr.get("proposed_entities") or []
            if auto_approve:
                approved = True
            else:
                console.print(f"Found {len(ents)} entities and {len(intr.get('proposed_scenes') or [])} chapters.")
                approved = typer.confirm("Approve and commit to Neo4j?", default=True)
            res = asyncio.run(svc.resume_workflow(res["run_id"], {"approved": approved}))
        if as_json:
            _print_json(res)
            return
        console.print(f"adopt_sync ({mode}) status: [bold]{res['status']}[/bold] (run_id={res['run_id']})")
    except ProjectNotFoundError as exc:
        _fail(str(exc))
    finally:
        svc.close()


@project_app.command("delete")
def project_delete(
    project: str = typer.Argument(..., help="Project ID or slug."),
    purge_kb: bool = typer.Option(False, "--purge-kb", help="Also drop the project's DozerDB/Neo4j data."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Remove a project from NovelCraft (leaves Markdown files on disk intact)."""
    svc = _get_service()
    try:
        deleted = svc.delete_project(project, purge_kb=purge_kb)
        if as_json:
            _print_json({"deleted": deleted, "purge_kb": purge_kb})
            return
        console.print(f"Deleted project '{project}' (purge_kb={purge_kb}).")
    except ProjectNotFoundError as exc:
        _fail(str(exc))
    finally:
        svc.close()


# ------------------------------------------------------------------ Scene commands
@scene_app.command("list")
def scene_list(
    project: str = typer.Argument(..., help="Project ID or slug."),
    chapter: int | None = typer.Option(None, "--chapter", "-c"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """List scenes in a project."""
    svc = _get_service()
    try:
        scenes = svc.list_scenes(project, chapter_number=chapter)
        if as_json:
            _print_json(scenes)
            return
        table = Table(title=f"Scenes ({project})")
        table.add_column("ID", style="dim")
        table.add_column("Ch.Sc", style="cyan")
        table.add_column("Title", style="bold")
        table.add_column("Status")
        table.add_column("Words", justify="right")
        for s in scenes:
            flag = " [!]" if s.get("needs_continuity_check") else ""
            table.add_row(
                s["id"],
                f"{s['chapter_number']}.{s['scene_number']}",
                s["title"],
                f"{s['status']}{flag}",
                str(s.get("word_count", 0)),
            )
        console.print(table)
    except ProjectNotFoundError as exc:
        _fail(str(exc))
    finally:
        svc.close()


@scene_app.command("create")
def scene_create(
    project: str = typer.Argument(..., help="Project ID or slug."),
    chapter: int = typer.Option(..., "--chapter", "-c"),
    number: int = typer.Option(1, "--number", "-n"),
    title: str = typer.Option(..., "--title", "-t"),
    rough_draft: str = typer.Option("", "--rough-draft", "-r"),
    pov_character_id: str | None = typer.Option(None, "--pov"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Create a new scene inside a chapter."""
    svc = _get_service()
    try:
        sc = svc.create_scene(
            project,
            chapter_number=chapter,
            scene_number=number,
            title=title,
            rough_draft=rough_draft,
            pov_character_id=pov_character_id,
        )
        if as_json:
            _print_json(sc)
            return
        console.print(f"[green]Created scene[/green] Ch {sc['chapter_number']}.{sc['scene_number']} '{sc['title']}' ({sc['id']})")
    except ProjectNotFoundError as exc:
        _fail(str(exc))
    finally:
        svc.close()


@scene_app.command("draft")
def scene_draft(
    project: str = typer.Argument(..., help="Project ID or slug."),
    scene_id: str = typer.Argument(..., help="Scene ID."),
    mode: str = typer.Option("full", "--mode", help="full | quick"),
    rough_draft: str | None = typer.Option(None, "--rough-draft", "-r", help="Override rough idea draft."),
    non_interactive: bool = typer.Option(False, "--non-interactive", help="Stop at first interrupt() and print run JSON."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Run the 10-node LangGraph scene_pipeline for a scene."""
    svc = _get_service()
    try:
        proj = svc.resolve_project(project)
        kb = svc.get_kb(proj)
        sc = kb.get_scene(scene_id)
        if sc is None:
            _fail(f"Scene '{scene_id}' not found in project '{project}'.")
        payload = {
            "scene_id": sc.id,
            "chapter_number": sc.chapter_number,
            "scene_number": sc.scene_number,
            "global_seq": sc.global_seq,
            "scene_title": sc.title,
            "pov_character_id": sc.pov_character_id,
            "rough_draft": rough_draft if rough_draft is not None else sc.rough_draft,
            "draft_text": sc.prose,
            "mode": mode,
        }

        def _on_event(ev: dict[str, Any]) -> None:
            if as_json or non_interactive:
                return
            etype = ev.get("type")
            if etype == "node.start":
                console.print(f"[dim]→ {ev.get('node')}[/dim]")
            elif etype == "model.fallback":
                console.print(
                    f"[yellow]Fallback:[/yellow] {ev.get('failed_model')} → {ev.get('replacement_model')} ({ev.get('failure_kind')})"
                )

        res = asyncio.run(svc.start_workflow(project, "scene_pipeline", payload, on_event=_on_event))

        while res["status"] == "interrupted" and not non_interactive and sys.stdin.isatty() and not as_json:
            intr = res.get("interrupt") or {}
            gate = intr.get("gate")
            if gate == "human_review":
                drafted = str(intr.get("draft_text") or "")
                console.print(Panel(drafted[:3000], title=f"Drafted Scene ({len(drafted.split())} words)"))
                choice = typer.prompt("Decision [accept / revise / redraft / pause]", default="accept").strip().lower()
                if choice == "pause":
                    break
                notes = typer.prompt("Revision notes", default="") if choice == "revise" else ""
                res = asyncio.run(
                    svc.resume_workflow(
                        res["run_id"],
                        {"decision": choice, "edited_text": drafted, "revision_notes": notes or None},
                        on_event=_on_event,
                    )
                )
            elif gate == "kb_approval":
                facts = intr.get("candidate_facts") or []
                console.print(f"[bold]KB Approval Gate:[/bold] {len(facts)} candidate fact(s)")
                for f in facts:
                    console.print(f"  - [{f.get('tier')}] {f.get('subject_name')}: {f.get('summary')}")
                if typer.confirm("Approve all candidate facts and commit to Neo4j?", default=True):
                    res = asyncio.run(
                        svc.resume_workflow(
                            res["run_id"],
                            {
                                "approved_fact_ids": [f["id"] for f in facts],
                                "approved_retraction_ids": [
                                    r["assertion_id"] for r in (intr.get("retraction_candidates") or [])
                                ],
                                "approved_voice_rules": list(intr.get("proposed_voice_rules") or []),
                            },
                            on_event=_on_event,
                        )
                    )
                else:
                    break
            else:
                break

        if as_json or non_interactive:
            _print_json(res)
            return
        console.print(f"Run [cyan]{res['run_id']}[/cyan] status: [bold]{res['status']}[/bold]")
    except (ProjectNotFoundError, LookupError) as exc:
        _fail(str(exc))
    finally:
        svc.close()


@scene_app.command("resume")
def scene_resume(
    run_id: str = typer.Argument(..., help="Interrupted workflow run ID."),
    payload_json: str = typer.Option(..., "--payload-json", help="JSON resume payload."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Resume any interrupted LangGraph workflow run from its SQLite checkpoint."""
    svc = _get_service()
    try:
        payload = json.loads(payload_json)
        res = asyncio.run(svc.resume_workflow(run_id, payload))
        if as_json:
            _print_json(res)
            return
        console.print(f"Resumed [cyan]{run_id}[/cyan] -> status: [bold]{res['status']}[/bold]")
    except (LookupError, json.JSONDecodeError) as exc:
        _fail(str(exc))
    finally:
        svc.close()


@scene_app.command("assemble")
def scene_assemble(
    project: str = typer.Argument(..., help="Project ID or slug."),
    chapter: int = typer.Argument(..., help="Chapter number to assemble & review."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Assemble accepted scenes into a Chapter file, run chapter checks, and rebuild its Chapter Card."""
    svc = _get_service()
    try:
        res = asyncio.run(svc.start_workflow(project, "chapter_review", {"chapter_number": chapter}))
        if as_json:
            _print_json(res)
            return
        out = res.get("output") or {}
        console.print(f"[green]Chapter {chapter} assembled[/green]: {out.get('assembled_path')} (card: {out.get('card_path')})")
    except ProjectNotFoundError as exc:
        _fail(str(exc))
    finally:
        svc.close()


# ------------------------------------------------------------------ Knowledge Base commands
@kb_app.command("entities")
def kb_entities(
    project: str = typer.Argument(..., help="Project ID or slug."),
    kind: str | None = typer.Option(None, "--kind", "-k"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """List Story Bible entities in Neo4j."""
    svc = _get_service()
    try:
        ents = svc.list_entities(project, kind=kind)
        if as_json:
            _print_json(ents)
            return
        table = Table(title=f"Story Bible Entities ({len(ents)})")
        table.add_column("Kind", style="cyan")
        table.add_column("Name", style="bold")
        table.add_column("Summary")
        for e in ents:
            table.add_row(e["kind"], e["name"], (e.get("summary") or "")[:90])
        console.print(table)
    except ProjectNotFoundError as exc:
        _fail(str(exc))
    finally:
        svc.close()


@kb_app.command("continuity")
def kb_continuity(
    project: str = typer.Argument(..., help="Project ID or slug."),
    scene_seq: int = typer.Option(999_999, "--scene-seq", "-s", help="Point-in-time scene sequence number."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Query deterministic point-in-time continuity state valid as of scene_seq."""
    svc = _get_service()
    try:
        rows = svc.get_continuity(project, scene_seq=scene_seq)
        if as_json:
            _print_json(rows)
            return
        if not rows:
            console.print("No active StateAssertions found for this point in time.")
            return
        for a in rows:
            console.print(f"- [bold]{a.get('subject_name') or a['subject_id']}[/bold] [{a['predicate']}] = {a['value']} (seq {a['from_scene_seq']}..{a.get('to_scene_seq') or 'now'})")
    except ProjectNotFoundError as exc:
        _fail(str(exc))
    finally:
        svc.close()


@kb_app.command("search")
def kb_search(
    project: str = typer.Argument(..., help="Project ID or slug."),
    query: str = typer.Argument(..., help="Natural-language query for Hybrid GraphRAG search."),
    limit: int = typer.Option(8, "--limit", "-l"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Run live Hybrid HNSW Vector + Lucene Full-Text search across the Story Bible and Scenes."""
    svc = _get_service()
    try:
        hits = asyncio.run(svc.kb_search(project, query, limit=limit))
        if as_json:
            _print_json(hits)
            return
        table = Table(title=f"Hybrid Search: {query}")
        table.add_column("Score", justify="right", style="yellow")
        table.add_column("Source", style="cyan")
        table.add_column("Title", style="bold")
        table.add_column("Summary")
        for h in hits:
            table.add_row(f"{h['score']:.2f}", h["source"], h["title"], (h.get("summary") or "")[:90])
        console.print(table)
    except ProjectNotFoundError as exc:
        _fail(str(exc))
    finally:
        svc.close()


@kb_app.command("promises")
def kb_promises(
    project: str = typer.Argument(..., help="Project ID or slug."),
    status: str | None = typer.Option(None, "--status"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """List narrative Promises from the Promise Ledger."""
    svc = _get_service()
    try:
        rows = svc.list_promises(project, status=status)
        if as_json:
            _print_json(rows)
            return
        table = Table(title=f"Promise Ledger ({len(rows)})")
        table.add_column("Code", style="cyan")
        table.add_column("Status")
        table.add_column("Promise")
        for p in rows:
            table.add_row(p["code"], p["status"], p["description"])
        console.print(table)
    except ProjectNotFoundError as exc:
        _fail(str(exc))
    finally:
        svc.close()


@kb_app.command("voice")
def kb_voice(
    project: str = typer.Argument(..., help="Project ID or slug."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Show the project's 3-layer Voice Profile."""
    svc = _get_service()
    try:
        vp = svc.get_voice(project)
        if as_json:
            _print_json(vp)
            return
        console.print(
            Panel(
                f"POV: [bold]{vp['pov']}[/bold] ({vp['tense']}, {vp['distance']})\n"
                f"Tone: {vp.get('tone') or '—'}\n"
                f"Confirmed Rules: {sum(1 for r in vp.get('rules', []) if r.get('status') == 'confirmed')} · "
                f"Style Exemplars: {len(vp.get('samples', []))}",
                title="Voice Profile",
            )
        )
    except ProjectNotFoundError as exc:
        _fail(str(exc))
    finally:
        svc.close()


# ------------------------------------------------------------------ Secret Input & Status Helpers
def _format_key_status(status: str) -> str:
    colors = {
        "active_env": "green",
        "active_stored": "green",
        "active": "green",
        "not_required": "cyan",
        "missing_env": "yellow",
        "disabled": "dim",
        "unset": "red",
    }
    labels = {
        "active_env": "active (env)",
        "active_stored": "active (stored)",
        "active": "active",
        "not_required": "local (no key)",
        "missing_env": "missing env var",
        "disabled": "disabled",
        "unset": "not set",
    }
    color = colors.get(status, "white")
    label = labels.get(status, status)
    return f"[{color}]{label}[/{color}]"


def _resolve_secret_input(
    *,
    value: str | None,
    env_var: str | None,
    from_stdin: bool,
    prompt_label: str,
    allow_empty: bool = False,
) -> str | None:
    provided = sum(bool(x) for x in (value is not None, env_var is not None, from_stdin))
    if provided > 1:
        _fail("Specify only one of --value/--api-key, --env-var, or --stdin.")
    if env_var is not None:
        cleaned = env_var.strip()
        if cleaned.startswith("env:"):
            cleaned = cleaned[4:].strip()
        if not cleaned:
            _fail("Environment variable name cannot be empty.")
        return f"env:{cleaned}"
    if from_stdin:
        secret = sys.stdin.read().strip()
        if not secret:
            _fail("No API key received on stdin.")
        return secret
    if value is not None:
        secret = value.strip()
        if not secret:
            _fail("API key value cannot be empty.")
        return secret
    if allow_empty:
        return None
    secret = typer.prompt(prompt_label, hide_input=True).strip()
    if not secret:
        _fail("API key value cannot be empty.")
    return secret


# ------------------------------------------------------------------ API Key commands
@key_app.command("list")
def key_list(as_json: bool = typer.Option(False, "--json")) -> None:
    """List API key status for all LLM providers and Langfuse (raw keys are never printed)."""
    svc = _get_service()
    try:
        rows = svc.list_key_statuses()
        if as_json:
            _print_json(rows)
            return
        table = Table(title="NovelCraft API Keys")
        table.add_column("Target", style="cyan")
        table.add_column("Category")
        table.add_column("Source")
        table.add_column("Masked Key")
        table.add_column("Status")
        for r in rows:
            table.add_row(
                r["target"],
                r["category"],
                r["source"],
                r.get("masked") or "—",
                _format_key_status(r["status"]),
            )
        console.print(table)
    finally:
        svc.close()


@key_app.command("set")
def key_set(
    target: Annotated[str, typer.Argument(help="Provider ID (e.g. gemini, openrouter, openai, anthropic) or 'langfuse'.")],
    env_var: str | None = typer.Option(None, "--env-var", "-e", help="Reference an environment variable (e.g. GOOGLE_API_KEY) instead of storing a raw key."),
    from_stdin: bool = typer.Option(False, "--stdin", help="Read the API key from stdin (avoids shell history)."),
    value: str | None = typer.Option(None, "--value", "-v", help="Raw API key value (for scripting; prefer interactive prompt, --stdin, or --env-var)."),
    public_key: str | None = typer.Option(None, "--public-key", help="Langfuse only: public key (pk-lf-...)."),
    base_url: str | None = typer.Option(None, "--base-url", help="Langfuse only: base URL (e.g. http://localhost:3000)."),
    enable: bool | None = typer.Option(None, "--enable/--disable", help="Langfuse only: enable or disable tracing."),
    test: bool = typer.Option(False, "--test", "-t", help="Test provider connectivity immediately after saving."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Set or bind an API key for a provider or Langfuse (prompts securely with hidden input by default)."""
    svc = _get_service()
    try:
        if target.lower() == "langfuse":
            has_secret_flag = any(x for x in (value is not None, env_var is not None, from_stdin))
            has_other_flag = any(x is not None for x in (public_key, base_url, enable))
            secret_ref = _resolve_secret_input(
                value=value,
                env_var=env_var,
                from_stdin=from_stdin,
                prompt_label="Langfuse secret key (sk-lf-...)",
                allow_empty=has_other_flag and not has_secret_flag,
            )
            eff_enable = enable if enable is not None else (True if (secret_ref or public_key or base_url) else None)
            res = svc.configure_langfuse(
                secret_key_ref=secret_ref,
                public_key=public_key,
                base_url=base_url,
                enabled=eff_enable,
            )
            if as_json:
                _print_json(res)
                return
            console.print(
                f"[green]Updated Langfuse credentials[/green] · "
                f"enabled={res['enabled']} · configured={res['configured']} · "
                f"secret={res.get('secret_key_masked') or '—'}"
            )
            return

        secret_ref = _resolve_secret_input(
            value=value,
            env_var=env_var,
            from_stdin=from_stdin,
            prompt_label=f"API key for '{target}'",
        )
        assert secret_ref is not None
        updated = svc.set_provider_key(target, secret_ref)
        test_res = asyncio.run(svc.test_provider(target)) if test else None
        payload = {**updated, "test": test_res} if test_res is not None else updated
        if as_json:
            _print_json(payload)
            return
        console.print(
            f"[green]Saved API key for '{target}'[/green] · "
            f"key={updated.get('api_key_masked') or '—'} · "
            f"status={_format_key_status(updated['key_status'])}"
        )
        if test_res is not None:
            color = "green" if test_res["ok"] else "red"
            console.print(f"[{color}]Test: {test_res['message']}[/{color}]")
    except (LookupError, ValueError) as exc:
        _fail(str(exc))
    finally:
        svc.close()


@key_app.command("unset")
def key_unset(
    target: Annotated[str, typer.Argument(help="Provider ID or 'langfuse'.")],
    use_env: bool = typer.Option(False, "--use-env", help="Reset a built-in target back to its default env:VAR reference instead of clearing."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Remove a stored API key (or revert to default env:VAR binding with --use-env)."""
    svc = _get_service()
    try:
        if target.lower() == "langfuse":
            res = svc.clear_langfuse_keys(reset_to_env=use_env)
            if as_json:
                _print_json(res)
                return
            action = "Reset Langfuse keys to env defaults" if use_env else "Cleared Langfuse keys"
            console.print(f"[green]{action}[/green] (configured={res['configured']})")
            return

        updated = svc.unset_provider_key(target, reset_to_env=use_env)
        if as_json:
            _print_json(updated)
            return
        action = f"Reset '{target}' to default env binding" if use_env else f"Cleared API key for '{target}'"
        console.print(
            f"[green]{action}[/green] · "
            f"key={updated.get('api_key_masked') or '—'} · "
            f"status={_format_key_status(updated['key_status'])}"
        )
    except LookupError as exc:
        _fail(str(exc))
    finally:
        svc.close()


# ------------------------------------------------------------------ Provider & Slot commands
@provider_app.command("list")
def provider_list(as_json: bool = typer.Option(False, "--json")) -> None:
    """List configured LLM & embedding providers with masked key status."""
    svc = _get_service()
    try:
        rows = svc.list_providers_with_status()
        if as_json:
            _print_json(rows)
            return
        table = Table(title="Configured Providers")
        table.add_column("ID", style="cyan")
        table.add_column("Kind")
        table.add_column("Base URL")
        table.add_column("API Key (Masked)")
        table.add_column("Status")
        for p in rows:
            table.add_row(
                p["id"],
                p["kind"],
                p.get("base_url") or "default",
                p.get("api_key_masked") or "—",
                _format_key_status(p["key_status"]),
            )
        console.print(table)
    finally:
        svc.close()


@provider_app.command("add")
def provider_add(
    provider_id: Annotated[str, typer.Argument(help="Unique provider ID (e.g. my-vllm, deepseek, gemini).")],
    kind: str = typer.Option(..., "--kind", "-k", help="Adapter kind: openrouter | anthropic | gemini | openai | ollama | lmstudio | openai_compat"),
    name: str | None = typer.Option(None, "--name", "-n", help="Display name."),
    base_url: str | None = typer.Option(None, "--base-url", "-u", help="Custom API base URL."),
    env_var: str | None = typer.Option(None, "--env-var", "-e", help="Environment variable holding the API key."),
    from_stdin: bool = typer.Option(False, "--stdin", help="Read the API key from stdin."),
    api_key: str | None = typer.Option(None, "--api-key", help="Raw API key value (prefer --env-var or --stdin)."),
    header: Annotated[
        list[str] | None,
        typer.Option("--header", "-H", help="Extra HTTP header as 'Key=Value' (repeatable)."),
    ] = None,
    disabled: bool = typer.Option(False, "--disabled", help="Create or update the provider as disabled."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Add or update an LLM/embedding provider configuration."""
    svc = _get_service()
    try:
        key_ref = _resolve_secret_input(
            value=api_key,
            env_var=env_var,
            from_stdin=from_stdin,
            prompt_label=f"API key for '{provider_id}'",
            allow_empty=True,
        )
        headers: dict[str, str] | None = None
        if header:
            headers = {}
            for item in header:
                if "=" not in item:
                    _fail(f"Invalid --header '{item}'. Expected 'Key=Value'.")
                k, v = item.split("=", 1)
                headers[k.strip()] = v.strip()
        row = svc.upsert_provider(
            provider_id=provider_id,
            kind=kind,
            name=name,
            base_url=base_url,
            api_key_ref=key_ref,
            default_headers=headers,
            enabled=not disabled,
        )
        if as_json:
            _print_json(row)
            return
        console.print(
            f"[green]Saved provider '{row['id']}'[/green] ({row['kind']}) · "
            f"status={_format_key_status(row['key_status'])}"
        )
    except ValueError as exc:
        _fail(str(exc))
    finally:
        svc.close()


@provider_app.command("remove")
def provider_remove(
    provider_id: Annotated[str, typer.Argument(help="Provider ID to delete.")],
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Delete a configured provider."""
    svc = _get_service()
    try:
        res = svc.delete_provider(provider_id)
        if as_json:
            _print_json(res)
            return
        console.print(f"[green]Deleted provider '{provider_id}'[/green]")
    except LookupError as exc:
        _fail(str(exc))
    finally:
        svc.close()


@provider_app.command("set-key")
def provider_set_key(
    provider_id: Annotated[str, typer.Argument(help="Provider ID (e.g. gemini, openrouter, openai, anthropic).")],
    env_var: str | None = typer.Option(None, "--env-var", "-e", help="Reference an environment variable (e.g. GOOGLE_API_KEY)."),
    from_stdin: bool = typer.Option(False, "--stdin", help="Read the API key from stdin."),
    value: str | None = typer.Option(None, "--value", "-v", help="Raw API key value (prefer interactive prompt, --stdin, or --env-var)."),
    test: bool = typer.Option(False, "--test", "-t", help="Test provider connectivity immediately after saving."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Set or update a provider's API key (alias for 'novelcraft key set <provider>')."""
    key_set(
        target=provider_id,
        env_var=env_var,
        from_stdin=from_stdin,
        value=value,
        public_key=None,
        base_url=None,
        enable=None,
        test=test,
        as_json=as_json,
    )


@provider_app.command("unset-key")
def provider_unset_key(
    provider_id: Annotated[str, typer.Argument(help="Provider ID.")],
    use_env: bool = typer.Option(False, "--use-env", help="Reset a built-in provider back to its default env:VAR binding."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Clear a provider's API key (alias for 'novelcraft key unset <provider>')."""
    key_unset(target=provider_id, use_env=use_env, as_json=as_json)


@provider_app.command("test")
def provider_test(
    provider_id: str = typer.Argument(..., help="Provider ID (e.g. gemini, openrouter, ollama, lmstudio)."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Test connectivity and discover models for a provider."""
    svc = _get_service()
    try:
        res = asyncio.run(svc.test_provider(provider_id))
        if as_json:
            _print_json(res)
            return
        color = "green" if res["ok"] else "red"
        console.print(f"[{color}]{res['message']}[/{color}]")
        if res.get("models"):
            console.print(", ".join(res["models"][:20]))
    except LookupError as exc:
        _fail(str(exc))
    finally:
        svc.close()


@provider_app.command("slots")
def provider_slots(
    project: str | None = typer.Option(None, "--project", "-p"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Show configured Model Slot Fallback Chains."""
    svc = _get_service()
    try:
        pid = svc.resolve_project(project)["id"] if project else None
        rows = svc.store.list_model_slots(project_id=pid)
        if as_json:
            _print_json(rows)
            return
        table = Table(title="Model Slot Fallback Chains")
        table.add_column("Slot", style="cyan")
        table.add_column("Override")
        table.add_column("Fallback Chain")
        for r in rows:
            chain_str = " → ".join(f"{t['provider_id']}/{t['model_id']}" for t in r["chain"])
            table.add_row(r["slot_name"], r.get("node_override") or "*", chain_str)
        console.print(table)
    except ProjectNotFoundError as exc:
        _fail(str(exc))
    finally:
        svc.close()


@provider_app.command("set-slot")
def provider_set_slot(
    slot_name: Annotated[str, typer.Argument(help="Model slot: planner | drafter | critic | reviser | extractor | embedding")],
    targets: Annotated[list[str], typer.Argument(help="Ordered fallback targets as 'provider_id/model_id' (e.g. gemini/gemini-4-neon openrouter/anthropic/claude-sonnet-4).")],
    project: str | None = typer.Option(None, "--project", "-p", help="Optional project ID or slug for project-scoped override."),
    node_override: str | None = typer.Option(None, "--node-override", help="Optional LangGraph node name override."),
    context_window: int = typer.Option(128_000, "--context-window", help="Context window tokens for targets."),
    max_tokens: int = typer.Option(4096, "--max-tokens", help="Max output tokens for targets."),
    temperature: float | None = typer.Option(None, "--temperature", help="Optional sampling temperature."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Set the ordered Model Slot Fallback Chain (primary → fallback1 → fallback2)."""
    svc = _get_service()
    try:
        chain: list[dict[str, Any]] = []
        for spec in targets:
            if "/" not in spec:
                _fail(f"Invalid target '{spec}'. Expected 'provider_id/model_id'.")
            pid, mid = spec.split("/", 1)
            if not pid.strip() or not mid.strip():
                _fail(f"Invalid target '{spec}'. Expected 'provider_id/model_id'.")
            chain.append(
                {
                    "provider_id": pid.strip(),
                    "model_id": mid.strip(),
                    "context_window": context_window,
                    "max_output_tokens": max_tokens,
                    "temperature": temperature,
                }
            )
        saved = svc.set_model_slot(
            slot_name,
            chain,
            project_ref=project,
            node_override=node_override,
        )
        if as_json:
            _print_json(saved)
            return
        chain_str = " → ".join(f"{t['provider_id']}/{t['model_id']}" for t in saved["chain"])
        console.print(f"[green]Updated slot '{saved['slot_name']}'[/green]: {chain_str}")
    except (LookupError, ValueError) as exc:
        _fail(str(exc))
    finally:
        svc.close()


def main() -> None:
    app()


if __name__ == "__main__":
    main()
