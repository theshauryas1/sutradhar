"""Cloud Build / Artifact Registry / Cloud Run Preview MCP Server."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer


class DeploySandbox:
    """Prepares container build configs and validates temporary preview bundles."""

    def __init__(self, workspace_dir: Path) -> None:
        self.root = workspace_dir.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def inspect_build_readiness(self) -> dict[str, Any]:
        files = [
            p.relative_to(self.root).as_posix()
            for p in sorted(self.root.rglob("*"))
            if p.is_file() and not p.name.startswith(".sutradhar")
        ]
        has_html = any(f == "index.html" or f.endswith("/index.html") for f in files)
        has_python = any(f.endswith(".py") for f in files)
        has_tests = any("test" in f.lower() and f.endswith(".py") for f in files)
        has_dockerfile = "Dockerfile" in files
        has_cloudbuild = "cloudbuild.yaml" in files
        entry_file = "index.html" if "index.html" in files else (
            next((f for f in files if f.endswith("index.html")), files[0] if files else "")
        )
        return {
            "files_count": len(files),
            "has_html": has_html,
            "has_python": has_python,
            "has_tests": has_tests,
            "has_dockerfile": has_dockerfile,
            "has_cloudbuild": has_cloudbuild,
            "entry_file": entry_file,
        }

    def generate_cloud_run_bundle(self, app_name: str) -> list[str]:
        written: list[str] = []
        slug = "".join(c.lower() if c.isalnum() else "-" for c in app_name).strip("-") or "sutradhar-app"
        dockerfile = self.root / "Dockerfile"
        if not dockerfile.exists():
            dockerfile.write_text(
                "\n".join(
                    [
                        "FROM nginx:1.27-alpine",
                        "COPY . /usr/share/nginx/html",
                        "EXPOSE 8080",
                        'CMD ["sh", "-c", "sed -i \'s/80;/8080;/g\' /etc/nginx/conf.d/default.conf && nginx -g \'daemon off;\'"]',
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            written.append("Dockerfile")

        cloudbuild = self.root / "cloudbuild.yaml"
        if not cloudbuild.exists():
            cloudbuild.write_text(
                "\n".join(
                    [
                        "steps:",
                        "  - name: 'gcr.io/cloud-builders/docker'",
                        f"    args: ['build', '-t', 'us-central1-docker.pkg.dev/$PROJECT_ID/sutradhar/{slug}:$SHORT_SHA', '.']",
                        "  - name: 'gcr.io/cloud-builders/docker'",
                        f"    args: ['push', 'us-central1-docker.pkg.dev/$PROJECT_ID/sutradhar/{slug}:$SHORT_SHA']",
                        "  - name: 'gcr.io/google.com/cloudsdktool/cloud-sdk'",
                        "    entrypoint: gcloud",
                        "    args:",
                        "      - 'run'",
                        "      - 'deploy'",
                        f"      - '{slug}-preview'",
                        f"      - '--image=us-central1-docker.pkg.dev/$PROJECT_ID/sutradhar/{slug}:$SHORT_SHA'",
                        "      - '--region=us-central1'",
                        "      - '--platform=managed'",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            written.append("cloudbuild.yaml")
        return written


def create_deploy_mcp_server(workspace_dir: Path) -> MCPServer:
    sandbox = DeploySandbox(workspace_dir)
    server = MCPServer(
        name="sutradhar-deploy-mcp",
        instructions="Build, containerization, and preview verification MCP tools.",
    )

    @server.tool()
    def inspect_build_readiness() -> dict[str, Any]:
        """Inspect generated artifacts and report preview/container readiness."""
        return sandbox.inspect_build_readiness()

    @server.tool()
    def generate_cloud_run_bundle(app_name: str) -> list[str]:
        """Generate Cloud Build and Cloud Run Dockerfile manifests if missing."""
        return sandbox.generate_cloud_run_bundle(app_name)

    return server


def main() -> None:
    parser = argparse.ArgumentParser(description="Sutradhar Deploy MCP Server")
    parser.add_argument("--workspace", required=True)
    args = parser.parse_args()
    create_deploy_mcp_server(Path(args.workspace)).run(transport="stdio")


if __name__ == "__main__":
    main()
