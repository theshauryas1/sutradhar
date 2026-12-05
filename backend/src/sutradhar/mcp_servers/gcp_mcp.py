"""Google Cloud Operations MCP Server (Cloud Run, GCS, Cloud Build inspection)."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer


class GCPSandbox:
    """Provides non-interactive Google Cloud inspection and manifest validation tools."""

    def __init__(
        self,
        workspace_dir: Path,
        gcp_project_id: str | None = None,
        region: str = "us-central1",
    ) -> None:
        self.root = workspace_dir.resolve()
        self.gcp_project_id = gcp_project_id or os.getenv("SUTRADHAR_GCP_PROJECT_ID") or os.getenv("GOOGLE_CLOUD_PROJECT")
        self.region = region

    def _run_gcloud(self, *args: str) -> dict[str, Any]:
        if not shutil.which("gcloud"):
            return {"available": False, "error": "gcloud CLI not installed"}
        cmd = ["gcloud", *args, "--format=json", "--quiet"]
        if self.gcp_project_id:
            cmd.extend(["--project", self.gcp_project_id])
        proc = subprocess.run(
            cmd,
            check=False,
            capture_output=True,
            text=True,
            timeout=20,
            shell=False,
        )
        if proc.returncode != 0:
            return {"available": False, "error": proc.stderr.strip()[:300]}
        try:
            return {"available": True, "data": json.loads(proc.stdout or "[]")}
        except json.JSONDecodeError:
            return {"available": True, "raw": proc.stdout[:400]}

    def inspect_gcp_config(self) -> dict[str, Any]:
        return {
            "gcp_project_id": self.gcp_project_id,
            "region": self.region,
            "gcloud_installed": bool(shutil.which("gcloud")),
            "connected": bool(self.gcp_project_id),
        }

    def list_cloud_run_services(self) -> dict[str, Any]:
        if not self.gcp_project_id:
            return {"connected": False, "services": [], "note": "Set SUTRADHAR_GCP_PROJECT_ID to inspect live Cloud Run."}
        return self._run_gcloud("run", "services", "list", "--region", self.region)

    def list_gcs_buckets(self) -> dict[str, Any]:
        if not self.gcp_project_id:
            return {"connected": False, "buckets": [], "note": "Set SUTRADHAR_GCP_PROJECT_ID to inspect live GCS buckets."}
        return self._run_gcloud("storage", "buckets", "list")

    def validate_cloudbuild_manifest(self) -> dict[str, Any]:
        cb = self.root / "cloudbuild.yaml"
        df = self.root / "Dockerfile"
        return {
            "has_cloudbuild_yaml": cb.exists(),
            "has_dockerfile": df.exists(),
            "cloudbuild_valid": cb.exists() and "steps:" in cb.read_text(encoding="utf-8", errors="ignore"),
            "dockerfile_valid": df.exists() and "FROM " in df.read_text(encoding="utf-8", errors="ignore"),
        }


def create_gcp_mcp_server(
    workspace_dir: Path,
    gcp_project_id: str | None = None,
    region: str = "us-central1",
) -> MCPServer:
    sandbox = GCPSandbox(workspace_dir, gcp_project_id=gcp_project_id, region=region)
    server = MCPServer(
        name="sutradhar-gcp-mcp",
        instructions="Google Cloud Run, Cloud Storage, and Cloud Build inspection tools.",
    )

    @server.tool()
    def inspect_gcp_config() -> dict[str, Any]:
        """Inspect configured GCP project, region, and gcloud CLI availability."""
        return sandbox.inspect_gcp_config()

    @server.tool()
    def list_cloud_run_services() -> dict[str, Any]:
        """List deployed Cloud Run services in the configured GCP project."""
        return sandbox.list_cloud_run_services()

    @server.tool()
    def list_gcs_buckets() -> dict[str, Any]:
        """List Cloud Storage buckets in the configured GCP project."""
        return sandbox.list_gcs_buckets()

    @server.tool()
    def validate_cloudbuild_manifest() -> dict[str, Any]:
        """Validate workspace Dockerfile and cloudbuild.yaml manifests."""
        return sandbox.validate_cloudbuild_manifest()

    return server


def main() -> None:
    parser = argparse.ArgumentParser(description="Sutradhar Google Cloud MCP Server")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--project", default=None)
    parser.add_argument("--region", default="us-central1")
    args = parser.parse_args()
    create_gcp_mcp_server(
        Path(args.workspace), gcp_project_id=args.project, region=args.region
    ).run(transport="stdio")


if __name__ == "__main__":
    main()
