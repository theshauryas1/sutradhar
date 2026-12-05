"""Main FastAPI application combining REST, SSE, Gemini Live WebSocket, and Previews."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from sutradhar.api.deps import AppContainer, build_container
from sutradhar.api.routes import router as api_router
from sutradhar.config import Settings
from sutradhar.gateway.client import ModelInvokeFn
from sutradhar.preview.manager import PreviewExpiredError


def create_app(
    settings: Settings | None = None,
    custom_invoker: ModelInvokeFn | None = None,
    frontend_dist_dir: Path | None = None,
) -> FastAPI:
    container: AppContainer = build_container(
        settings=settings, custom_invoker=custom_invoker
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        await container.state_store.initialize()
        yield

    app = FastAPI(
        title="Sutradhar Control Plane",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.container = container

    app.add_middleware(
        CORSMiddleware,
        allow_origins=container.settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(api_router)

    @app.websocket("/ws/live")
    async def websocket_live(
        websocket: WebSocket,
        project_id: str | None = Query(default=None),
        owner_id: str = Query(default="owner@sutradhar.local"),
        session_id: str | None = Query(default=None),
        lang: str = Query(default="en"),
    ) -> None:
        await container.voice_manager.handle_websocket(
            websocket=websocket,
            owner_id=owner_id,
            session_id=session_id,
            project_id=project_id,
            language=lang,
        )

    @app.get("/preview/{project_id}")
    @app.get("/preview/{project_id}/{file_path:path}")
    async def serve_preview(project_id: str, file_path: str = "") -> FileResponse:
        project = await container.state_store.get_project(project_id)
        if project is None or project.preview is None:
            raise HTTPException(status_code=404, detail="Temporary preview not found")
        ws_dir = Path(container.blob_store.workspace_path(project.owner_id, project.id))
        try:
            target = container.preview_manager.resolve_preview_file(
                preview=project.preview,
                workspace_dir=ws_dir,
                relative_path=file_path or project.preview.entry_file,
            )
            return FileResponse(target)
        except PreviewExpiredError as exc:
            project.preview.expired = True
            await container.state_store.save_project(project)
            raise HTTPException(status_code=410, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=f"Asset not found: {exc}") from exc
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    @app.get("/production/{project_id}")
    @app.get("/production/{project_id}/{file_path:path}")
    async def serve_production(project_id: str, file_path: str = "") -> FileResponse:
        project = await container.state_store.get_project(project_id)
        if project is None or project.preview is None:
            raise HTTPException(status_code=404, detail="Deployment not found")
        ws_dir = Path(container.blob_store.workspace_path(project.owner_id, project.id))
        try:
            target = container.preview_manager.resolve_production_file(
                preview=project.preview,
                workspace_dir=ws_dir,
                relative_path=file_path or project.preview.entry_file,
            )
            return FileResponse(target)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=f"Asset not found: {exc}") from exc

    if frontend_dist_dir and frontend_dist_dir.exists():
        app.mount(
            "/",
            StaticFiles(directory=str(frontend_dist_dir), html=True),
            name="frontend",
        )

    return app


app = create_app()
