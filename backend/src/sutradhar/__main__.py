"""CLI entrypoint to run the Sutradhar backend server."""

from __future__ import annotations

from pathlib import Path

import uvicorn
from dotenv import load_dotenv

from sutradhar.config import get_settings


def main() -> None:
    load_dotenv()
    settings = get_settings()
    dist_dir = Path(__file__).resolve().parents[3] / "frontend" / "dist"
    from sutradhar.api.app import create_app

    app = create_app(
        settings=settings,
        frontend_dist_dir=dist_dir if dist_dir.exists() else None,
    )
    uvicorn.run(app, host=settings.host, port=settings.port)


if __name__ == "__main__":
    main()
