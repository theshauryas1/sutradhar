"""GitHub & Git Version-Control MCP Server for Sutradhar Coding & DevOps agents."""

from __future__ import annotations

import argparse
import os
import subprocess
from pathlib import Path
from typing import Any

import httpx
from mcp.server.mcpserver import MCPServer


class GitHubSandbox:
    """Sandboxed Git & GitHub repository operations inside a project workspace."""

    def __init__(self, workspace_dir: Path) -> None:
        self.root = workspace_dir.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _run_git(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", *args],
            check=False,
            cwd=str(self.root),
            capture_output=True,
            text=True,
            timeout=20,
            shell=False,
        )

    def git_status(self) -> dict[str, Any]:
        if not (self.root / ".git").exists():
            return {"initialized": False, "changes": []}
        proc = self._run_git("status", "--short")
        return {
            "initialized": True,
            "exit_code": proc.returncode,
            "changes": [line for line in proc.stdout.splitlines() if line.strip()],
        }

    def git_init_and_commit(self, message: str = "Sutradhar automated checkpoint") -> dict[str, Any]:
        if not (self.root / ".git").exists():
            self._run_git("init")
            self._run_git("config", "user.name", "Sutradhar Agent")
            self._run_git("config", "user.email", "sutradhar@local")
        self._run_git("add", "--", ".", ":!.sutradhar*")
        commit = self._run_git("commit", "-m", message)
        return {
            "committed": commit.returncode == 0,
            "stdout": commit.stdout.strip()[:500],
            "stderr": commit.stderr.strip()[:500],
        }

    def git_diff(self) -> str:
        if not (self.root / ".git").exists():
            return "Repository not initialized."
        proc = self._run_git("diff", "--stat")
        return proc.stdout.strip() or "No uncommitted changes."

    def github_create_repo_and_push(
        self, repo_name: str, private: bool = True
    ) -> dict[str, Any]:
        token = os.getenv("GITHUB_TOKEN")
        if not token:
            return {
                "pushed": False,
                "reason": "GITHUB_TOKEN not set; local git commit preserved.",
            }
        resp = httpx.post(
            "https://api.github.com/user/repos",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
            },
            json={"name": repo_name, "private": private, "auto_init": False},
            timeout=15.0,
        )
        if resp.status_code not in (200, 201):
            return {"pushed": False, "status_code": resp.status_code, "error": resp.text[:300]}
        clone_url = resp.json().get("clone_url", "")
        self._run_git("remote", "remove", "origin")
        self._run_git("remote", "add", "origin", clone_url)
        push = self._run_git("push", "-u", "origin", "HEAD")
        return {
            "pushed": push.returncode == 0,
            "repo_url": resp.json().get("html_url"),
            "stderr": push.stderr[:300],
        }


def create_github_mcp_server(workspace_dir: Path) -> MCPServer:
    sandbox = GitHubSandbox(workspace_dir)
    server = MCPServer(
        name="sutradhar-github-mcp",
        instructions="Sandboxed Git & GitHub version control tools.",
    )

    @server.tool()
    def git_status() -> dict[str, Any]:
        """Inspect git repository status in the project workspace."""
        return sandbox.git_status()

    @server.tool()
    def git_init_and_commit(message: str = "Sutradhar build checkpoint") -> dict[str, Any]:
        """Initialize git if needed and commit generated workspace files."""
        return sandbox.git_init_and_commit(message)

    @server.tool()
    def git_diff() -> str:
        """Show git diff summary for workspace changes."""
        return sandbox.git_diff()

    return server


def main() -> None:
    parser = argparse.ArgumentParser(description="Sutradhar GitHub MCP Server")
    parser.add_argument("--workspace", required=True)
    args = parser.parse_args()
    create_github_mcp_server(Path(args.workspace)).run(transport="stdio")


if __name__ == "__main__":
    main()
