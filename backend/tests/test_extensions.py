"""Tests for Parquet parser, live SQLite introspection, GitHub/GCP MCP servers, queue, and auth config."""

from __future__ import annotations

import io
import json
import logging
import sqlite3
import sys
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from fastapi.testclient import TestClient
from google.adk.tools.mcp_tool import McpToolset, StdioConnectionParams
from mcp import StdioServerParameters

from sutradhar.api.app import create_app
from sutradhar.config import Settings
from sutradhar.ingestion.parsers import inspect_database_connection, parse_parquet_bytes
from sutradhar.ingestion.queue import LocalAsyncIngestionQueue
from sutradhar.mcp_servers.gcp_mcp import GCPSandbox
from sutradhar.mcp_servers.github_mcp import GitHubSandbox
from sutradhar.telemetry import CloudJsonFormatter


def test_parquet_profiler_and_sqlite_readonly_introspection(tmp_path: Path) -> None:
    table = pa.table(
        {
            "order_id": [1, 2, 3],
            "amount": [19.5, 42.0, None],
            "region": ["IN", "US", "IN"],
        }
    )
    buf = io.BytesIO()
    pq.write_table(table, buf)
    prof = parse_parquet_bytes(buf.getvalue())
    assert prof.format == "parquet"
    assert prof.sheets[0].row_count == 3
    assert prof.sheets[0].missing_values["amount"] == 1
    assert "order_id" in prof.sheets[0].candidate_primary_keys

    # Real SQLite read-only schema introspection
    db_file = tmp_path / "sample.db"
    conn = sqlite3.connect(db_file)
    conn.execute("CREATE TABLE inventory (sku TEXT PRIMARY KEY, qty INTEGER)")
    conn.commit()
    conn.close()

    db_prof = inspect_database_connection("sqlite", f"sqlite:///{db_file}")
    assert db_prof.access_mode == "read_only"
    assert len(db_prof.tables) == 1
    assert db_prof.tables[0]["table"] == "inventory"


def test_github_and_gcp_sandboxes_and_telemetry(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<h1>Hello</h1>", encoding="utf-8")
    (tmp_path / "Dockerfile").write_text("FROM nginx:alpine\n", encoding="utf-8")
    (tmp_path / "cloudbuild.yaml").write_text("steps:\n  - name: 'gcr.io/cloud-builders/docker'\n", encoding="utf-8")

    gh = GitHubSandbox(tmp_path)
    commit_res = gh.git_init_and_commit("Initial Sutradhar build")
    assert commit_res["committed"] is True
    assert gh.git_status()["initialized"] is True

    gcp = GCPSandbox(tmp_path, gcp_project_id=None)
    assert gcp.inspect_gcp_config()["connected"] is False
    manifest = gcp.validate_cloudbuild_manifest()
    assert manifest["cloudbuild_valid"] is True
    assert manifest["dockerfile_valid"] is True

    fmt = CloudJsonFormatter()
    rec = logging.LogRecord("sutradhar.test", logging.INFO, __file__, 1, "hello", (), None)
    parsed = json.loads(fmt.format(rec))
    assert parsed["severity"] == "INFO"
    assert parsed["message"] == "hello"


@pytest.mark.asyncio
async def test_github_gcp_mcp_toolsets_and_local_queue(tmp_path: Path) -> None:
    for mod in ("sutradhar.mcp_servers.github_mcp", "sutradhar.mcp_servers.gcp_mcp"):
        toolset = McpToolset(
            connection_params=StdioConnectionParams(
                server_params=StdioServerParameters(
                    command=sys.executable,
                    args=["-m", mod, "--workspace", str(tmp_path)],
                ),
                timeout=15.0,
            )
        )
        try:
            tools = await toolset.get_tools()
            assert len(tools) >= 3
        finally:
            await toolset.close()

    ran: list[str] = []

    async def handler(payload: dict) -> None:
        ran.append(str(payload["project_id"]))

    q = LocalAsyncIngestionQueue()
    job_id = await q.enqueue({"project_id": "proj_q1"}, handler)
    assert job_id == "local:proj_q1"
    await q.tasks["proj_q1"]
    assert ran == ["proj_q1"]


def test_auth_config_endpoint(tmp_path: Path) -> None:
    app = create_app(
        settings=Settings(
            data_dir=tmp_path / "auth_data",
            auth_mode="google_oauth",
            google_oauth_client_id="12345.apps.googleusercontent.com",
        )
    )
    with TestClient(app) as client:
        resp = client.get("/api/auth/config")
        assert resp.status_code == 200
        assert resp.json()["auth_mode"] == "google_oauth"
        assert resp.json()["google_oauth_client_id"] == "12345.apps.googleusercontent.com"
