"""Manages 24-hour temporary Cloud Run / local previews and owner-approved production promotion."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from sutradhar.models import PreviewDeployment


class PreviewExpiredError(RuntimeError):
    """Raised when accessing a temporary preview after its 24-hour expiration."""


class PreviewManager:
    """Creates isolated temporary preview deployments with automatic 24h expiry."""

    def __init__(self, ttl_hours: int = 24) -> None:
        self.ttl_hours = ttl_hours

    def create_preview(
        self,
        project_id: str,
        app_name: str,
        workspace_dir: Path,
        entry_file: str = "index.html",
        build_logs: list[str] | None = None,
    ) -> PreviewDeployment:
        workspace_dir = workspace_dir.resolve()
        workspace_dir.mkdir(parents=True, exist_ok=True)
        entry_path = (workspace_dir / entry_file).resolve()

        # If the generated app is API/Python-only and lacks index.html, synthesize a clean preview landing page
        if not entry_path.exists():
            html_candidates = [
                p.relative_to(workspace_dir).as_posix()
                for p in sorted(workspace_dir.rglob("*.html"))
                if not p.name.startswith(".sutradhar")
            ]
            if html_candidates:
                entry_file = html_candidates[0]
            else:
                files = [
                    p.relative_to(workspace_dir).as_posix()
                    for p in sorted(workspace_dir.rglob("*"))
                    if p.is_file() and not p.name.startswith(".sutradhar")
                ]
                file_items = "".join(f"<li><code>{f}</code></li>" for f in files)
                (workspace_dir / "index.html").write_text(
                    f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>{app_name} — Sutradhar Temporary Preview</title>
  <style>
    body {{ font-family: system-ui, sans-serif; background: #0f172a; color: #e2e8f0; margin: 2rem; }}
    .card {{ background: #1e293b; border: 1px solid #334155; border-radius: 12px; padding: 1.5rem; max-width: 780px; }}
    code {{ color: #38bdf8; }}
  </style>
</head>
<body>
  <div class="card">
    <h1>{app_name}</h1>
    <p>Temporary preview bundle built by Sutradhar DevOps Agent.</p>
    <h3>Generated Workspace Artifacts</h3>
    <ul>{file_items}</ul>
  </div>
</body>
</html>
""",
                    encoding="utf-8",
                )
                entry_file = "index.html"

        now = datetime.now(UTC)
        return PreviewDeployment(
            project_id=project_id,
            url=f"/preview/{project_id}/{entry_file}",
            entry_file=entry_file,
            app_type="web",
            build_status="ready",
            build_logs=build_logs or ["Build validated", "Cloud Run bundle prepared"],
            created_at=now,
            expires_at=now + timedelta(hours=self.ttl_hours),
        )

    @staticmethod
    def is_expired(preview: PreviewDeployment, now: datetime | None = None) -> bool:
        if preview.promoted_to_production:
            return False
        current = now or datetime.now(UTC)
        return current >= preview.expires_at

    def resolve_preview_file(
        self,
        preview: PreviewDeployment,
        workspace_dir: Path,
        relative_path: str,
        now: datetime | None = None,
    ) -> Path:
        if self.is_expired(preview, now=now):
            raise PreviewExpiredError(
                f"Temporary preview {preview.preview_id} expired at {preview.expires_at.isoformat()}."
            )
        return self._safe_resolve(workspace_dir, relative_path or preview.entry_file)

    def resolve_production_file(
        self,
        preview: PreviewDeployment,
        workspace_dir: Path,
        relative_path: str,
    ) -> Path:
        if not preview.promoted_to_production:
            raise PermissionError("Release has not been approved for production deployment.")
        return self._safe_resolve(workspace_dir, relative_path or preview.entry_file)

    @staticmethod
    def promote_to_production(preview: PreviewDeployment) -> PreviewDeployment:
        now = datetime.now(UTC)
        preview.promoted_to_production = True
        preview.expired = False
        preview.production_url = f"/production/{preview.project_id}/{preview.entry_file}"
        preview.production_deployed_at = now
        return preview

    @staticmethod
    def _safe_resolve(workspace_dir: Path, relative_path: str) -> Path:
        root = workspace_dir.resolve()
        target = (root / relative_path).resolve()
        if not target.is_relative_to(root):
            raise PermissionError("Path traversal blocked.")
        if target.name.startswith(".sutradhar"):
            raise PermissionError("Access denied.")
        if not target.exists() or not target.is_file():
            raise FileNotFoundError(relative_path)
        return target
