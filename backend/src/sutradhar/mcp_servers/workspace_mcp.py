"""Sandboxed Filesystem, Code Execution, and Audit MCP Server for Sutradhar agents."""

from __future__ import annotations

import argparse
import json
import shlex
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from sutradhar.security.armor import redact_secrets

READONLY_ROLES = {"qa", "security"}
FORBIDDEN_SHELL_TOKENS = (";", "&&", "||", "|", "`", "$(", ">", "<", "\n", "\r")


class WorkspaceSandbox:
    """Enforces path isolation, role-based write permissions, and safe check execution."""

    def __init__(self, workspace_dir: Path, role: str = "coding") -> None:
        self.root = workspace_dir.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.role = role.lower()
        self.audit_file = self.root / ".sutradhar_audit.jsonl"

    def _audit(
        self, action: str, resource: str, outcome: str = "success", details: dict[str, Any] | None = None
    ) -> None:
        record = {
            "timestamp": datetime.now(UTC).isoformat(),
            "actor": f"mcp:workspace:{self.role}",
            "action": action,
            "resource": redact_secrets(resource),
            "outcome": outcome,
            "details": details or {},
        }
        with self.audit_file.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")

    def resolve_safe_path(self, relative_path: str) -> Path:
        if not relative_path or relative_path.strip() == "":
            raise ValueError("Path must not be empty.")
        raw = Path(relative_path)
        if raw.is_absolute():
            raise PermissionError(f"Absolute paths are forbidden: {relative_path}")
        resolved = (self.root / raw).resolve()
        if not resolved.is_relative_to(self.root):
            raise PermissionError(f"Path traversal blocked: {relative_path}")
        if resolved.name.startswith(".sutradhar"):
            raise PermissionError("Cannot directly modify internal Sutradhar audit files.")
        return resolved

    def list_files(self) -> list[str]:
        files: list[str] = []
        for path in sorted(self.root.rglob("*")):
            if path.is_file():
                rel = path.relative_to(self.root).as_posix()
                if rel.startswith(".sutradhar") or "__pycache__" in rel or ".pytest_cache" in rel:
                    continue
                files.append(rel)
        self._audit("list_files", ".", details={"count": len(files)})
        return files

    def read_file(self, relative_path: str) -> str:
        target = self.resolve_safe_path(relative_path)
        if not target.exists():
            self._audit("read_file", relative_path, outcome="error")
            raise FileNotFoundError(f"File not found: {relative_path}")
        content = target.read_text(encoding="utf-8")
        self._audit("read_file", relative_path, details={"bytes": len(content)})
        return content

    def search_files(self, query: str) -> list[dict[str, Any]]:
        matches: list[dict[str, Any]] = []
        q_lower = query.lower()
        for rel in self.list_files():
            content = (self.root / rel).read_text(encoding="utf-8", errors="ignore")
            for idx, line in enumerate(content.splitlines(), start=1):
                if q_lower in line.lower():
                    matches.append({"file": rel, "line": idx, "text": line[:160]})
                    if len(matches) >= 50:
                        self._audit("search_files", query, details={"matches": len(matches)})
                        return matches
        self._audit("search_files", query, details={"matches": len(matches)})
        return matches

    def write_file(self, relative_path: str, content: str) -> str:
        if self.role in READONLY_ROLES:
            self._audit("write_file", relative_path, outcome="denied")
            raise PermissionError(
                f"Role {self.role!r} is read-only and cannot modify workspace files."
            )
        target = self.resolve_safe_path(relative_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        self._audit("write_file", relative_path, details={"bytes": len(content)})
        return f"Wrote {relative_path} ({len(content)} bytes)"

    def delete_file(self, relative_path: str) -> str:
        if self.role in READONLY_ROLES:
            self._audit("delete_file", relative_path, outcome="denied")
            raise PermissionError(
                f"Role {self.role!r} is read-only and cannot delete workspace files."
            )
        target = self.resolve_safe_path(relative_path)
        if not target.exists():
            return f"File did not exist: {relative_path}"
        target.unlink()
        self._audit("delete_file", relative_path)
        return f"Deleted {relative_path}"

    def run_checks(self, command: str = "pytest -q") -> dict[str, Any]:
        if any(tok in command for tok in FORBIDDEN_SHELL_TOKENS):
            self._audit("run_checks", command, outcome="denied")
            raise PermissionError("Shell chaining/redirection operators are blocked in MCP sandbox.")

        args = shlex.split(command, posix=True)
        if not args:
            raise ValueError("Empty command.")

        head = args[0].lower()
        # Normalize python/pytest invocations to active interpreter
        if head in ("pytest", "py.test"):
            exec_args = [sys.executable, "-m", "pytest", *args[1:]]
        elif head in ("python", "python3"):
            if len(args) < 2 or args[1] not in ("-m",):
                self._audit("run_checks", command, outcome="denied")
                raise PermissionError("Only `python -m <pytest|unittest|py_compile>` checks allowed.")
            allowed_modules = {"pytest", "unittest", "py_compile", "compileall"}
            if len(args) < 3 or args[2] not in allowed_modules:
                self._audit("run_checks", command, outcome="denied")
                raise PermissionError(f"Module not allowlisted for sandbox checks: {args[1:3]}")
            exec_args = [sys.executable, *args[1:]]
        elif head == "node" and len(args) >= 2 and args[1] == "--check":
            exec_args = args
        else:
            self._audit("run_checks", command, outcome="denied")
            raise PermissionError(
                f"Command {head!r} not in allowlisted check runners (pytest, python -m ..., node --check)."
            )

        proc = subprocess.run(
            exec_args,
            check=False,
            cwd=str(self.root),
            capture_output=True,
            text=True,
            timeout=45,
            shell=False,
        )
        result = {
            "command": command,
            "exit_code": proc.returncode,
            "passed": proc.returncode == 0,
            "stdout": redact_secrets(proc.stdout[-4000:]),
            "stderr": redact_secrets(proc.stderr[-2000:]),
        }
        self._audit(
            "run_checks",
            command,
            outcome="success" if proc.returncode == 0 else "error",
            details={"exit_code": proc.returncode},
        )
        return result


def create_workspace_mcp_server(workspace_dir: Path, role: str = "coding") -> MCPServer:
    """Create an MCPServer bound to a specific isolated project workspace and role."""
    sandbox = WorkspaceSandbox(workspace_dir=workspace_dir, role=role)
    server = MCPServer(
        name=f"sutradhar-workspace-{role}",
        instructions="Sandboxed project workspace tools with role-based permissions and audit logging.",
    )

    @server.tool()
    def list_workspace_files() -> list[str]:
        """List all files inside the sandboxed project workspace."""
        return sandbox.list_files()

    @server.tool()
    def read_workspace_file(relative_path: str) -> str:
        """Read a UTF-8 text file inside the project workspace."""
        return sandbox.read_file(relative_path)

    @server.tool()
    def search_workspace(query: str) -> list[dict[str, Any]]:
        """Search for a string across workspace files."""
        return sandbox.search_files(query)

    @server.tool()
    def run_workspace_checks(command: str = "pytest -q") -> dict[str, Any]:
        """Run allowlisted test or syntax checks (pytest, python -m py_compile, node --check)."""
        return sandbox.run_checks(command)

    if role.lower() not in READONLY_ROLES:

        @server.tool()
        def write_workspace_file(relative_path: str, content: str) -> str:
            """Write or update a file inside the project workspace."""
            return sandbox.write_file(relative_path, content)

        @server.tool()
        def delete_workspace_file(relative_path: str) -> str:
            """Delete a file inside the project workspace."""
            return sandbox.delete_file(relative_path)

    return server


def main() -> None:
    parser = argparse.ArgumentParser(description="Sutradhar Workspace MCP Server")
    parser.add_argument("--workspace", required=True, help="Workspace directory path")
    parser.add_argument("--role", default="coding", help="Agent role (coding, qa, security, etc.)")
    args = parser.parse_args()
    server = create_workspace_mcp_server(Path(args.workspace), role=args.role)
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
