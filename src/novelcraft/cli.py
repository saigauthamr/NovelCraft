"""NovelCraft CLI entry point."""

from __future__ import annotations

import typer

app = typer.Typer(name="novelcraft", help="NovelCraft novel-writing assistant CLI.")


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
def version() -> None:
    """Print NovelCraft version."""
    from novelcraft import __version__

    typer.echo(f"novelcraft {__version__}")


def main() -> None:
    app()


if __name__ == "__main__":
    main()
