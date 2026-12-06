"""CLI entrypoint to run the Sutradhar backend server."""

from __future__ import annotations

import os
from pathlib import Path

import uvicorn
from dotenv import load_dotenv

from sutradhar.config import get_settings


def _resolve_frontend_dist(configured: Path | None) -> Path | None:
    candidates = [
        configured,
        Path("/app/frontend/dist"),
        Path.cwd().parent / "frontend" / "dist",
        Path(__file__).resolve().parents[3] / "frontend" / "dist",
    ]
    for candidate in candidates:
        if candidate is not None and candidate.exists():
            return candidate
    return None


def main() -> None:
    load_dotenv()
    settings = get_settings()
    if "SUTRADHAR_PORT" not in os.environ and "PORT" in os.environ:
        settings.port = int(os.environ["PORT"])
    dist_dir = _resolve_frontend_dist(settings.frontend_dist_dir)
    from sutradhar.api.app import create_app

    app = create_app(
        settings=settings,
        frontend_dist_dir=dist_dir,
    )
    uvicorn.run(app, host=settings.host, port=settings.port)


if __name__ == "__main__":
    main()
