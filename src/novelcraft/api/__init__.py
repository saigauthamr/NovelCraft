"""FastAPI HTTP + SSE server exposing NovelCraft's headless core."""

from novelcraft.api.app import create_app

__all__ = ["create_app"]
