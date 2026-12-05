"""Tests for sandboxed Workspace MCP server and ADK McpToolset integration."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from google.adk.tools.mcp_tool import McpToolset, StdioConnectionParams
from mcp import StdioServerParameters

from sutradhar.mcp_servers.workspace_mcp import WorkspaceSandbox


def test_workspace_sandbox_blocks_traversal_and_readonly_writes(tmp_path: Path) -> None:
    coding = WorkspaceSandbox(tmp_path, role="coding")
    coding.write_file("app.py", "def add(a, b):\n    return a + b\n")
    coding.write_file(
        "tests/test_app.py",
        "from app import add\ndef test_add():\n    assert add(2, 3) == 5\n",
    )

    with pytest.raises(PermissionError):
        coding.read_file("../outside.txt")
    with pytest.raises(PermissionError):
        coding.write_file("/abs/bad.py", "x")

    qa = WorkspaceSandbox(tmp_path, role="qa")
    with pytest.raises(PermissionError):
        qa.write_file("app.py", "tamper")

    res = qa.run_checks("pytest -q")
    assert res["passed"] is True
    assert "1 passed" in res["stdout"]

    with pytest.raises(PermissionError):
        qa.run_checks("pytest -q && echo pwned")


@pytest.mark.asyncio
async def test_adk_mcp_toolset_connects_to_workspace_server(tmp_path: Path) -> None:
    toolset = McpToolset(
        connection_params=StdioConnectionParams(
            server_params=StdioServerParameters(
                command=sys.executable,
                args=[
                    "-m",
                    "sutradhar.mcp_servers.workspace_mcp",
                    "--workspace",
                    str(tmp_path),
                    "--role",
                    "qa",
                ],
            ),
            timeout=15.0,
        )
    )
    try:
        tools = await toolset.get_tools()
        names = {t.name for t in tools}
        assert {"list_workspace_files", "read_workspace_file", "run_workspace_checks"} <= names
        # QA read-only role must NOT expose write_workspace_file
        assert "write_workspace_file" not in names
    finally:
        await toolset.close()
