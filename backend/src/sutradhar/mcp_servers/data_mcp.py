"""Data Analytics & Schema Validation MCP Server (Cloud SQL / Firestore local sandbox)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer


class DataSandbox:
    """Provides schema inspection and JSON/CSV dataset validation inside the workspace."""

    def __init__(self, workspace_dir: Path) -> None:
        self.root = workspace_dir.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def inspect_data_files(self) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        for path in sorted(self.root.rglob("*")):
            if path.is_file() and path.suffix.lower() in (".json", ".csv", ".sql"):
                rel = path.relative_to(self.root).as_posix()
                results.append({"file": rel, "size_bytes": path.stat().st_size, "type": path.suffix})
        return results

    def validate_json_dataset(self, relative_path: str) -> dict[str, Any]:
        target = (self.root / relative_path).resolve()
        if not target.is_relative_to(self.root):
            raise PermissionError("Path traversal blocked.")
        data = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(data, list):
            keys = sorted({k for item in data[:20] if isinstance(item, dict) for k in item})
            return {"valid": True, "kind": "array", "count": len(data), "keys": keys}
        if isinstance(data, dict):
            return {"valid": True, "kind": "object", "keys": sorted(data.keys())}
        return {"valid": True, "kind": type(data).__name__}


def create_data_mcp_server(workspace_dir: Path) -> MCPServer:
    sandbox = DataSandbox(workspace_dir)
    server = MCPServer(
        name="sutradhar-data-mcp",
        instructions="Data schema inspection and dataset validation MCP tools.",
    )

    @server.tool()
    def inspect_data_files() -> list[dict[str, Any]]:
        """List JSON, CSV, and SQL files in the workspace."""
        return sandbox.inspect_data_files()

    @server.tool()
    def validate_json_dataset(relative_path: str) -> dict[str, Any]:
        """Validate a JSON dataset or schema file and summarize keys/count."""
        return sandbox.validate_json_dataset(relative_path)

    return server


def main() -> None:
    parser = argparse.ArgumentParser(description="Sutradhar Data MCP Server")
    parser.add_argument("--workspace", required=True)
    args = parser.parse_args()
    create_data_mcp_server(Path(args.workspace)).run(transport="stdio")


if __name__ == "__main__":
    main()
