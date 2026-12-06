"""Local-first durable SQLite StateStore and filesystem BlobStore."""

from __future__ import annotations

from pathlib import Path

import aiosqlite

from sutradhar.models import AccountMemory, AuditLogEntry, ProjectRecord, RoutingLogEntry
from sutradhar.storage.base import BlobStore, StateStore


class SQLiteStateStore(StateStore):
    """Persists Sutradhar projects, tasks, routing logs, and audit trails in SQLite."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

    async def initialize(self) -> None:
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS projects (
                    id TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    payload TEXT NOT NULL
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS routing_logs (
                    id TEXT PRIMARY KEY,
                    project_id TEXT,
                    created_at TEXT NOT NULL,
                    payload TEXT NOT NULL
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS audit_logs (
                    id TEXT PRIMARY KEY,
                    project_id TEXT,
                    created_at TEXT NOT NULL,
                    payload TEXT NOT NULL
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS account_memories (
                    owner_id TEXT PRIMARY KEY,
                    updated_at TEXT NOT NULL,
                    payload TEXT NOT NULL
                )
                """
            )
            await db.commit()

    async def save_project(self, project: ProjectRecord) -> None:
        payload = project.model_dump_json()
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """
                INSERT INTO projects (id, owner_id, stage, updated_at, payload)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    owner_id = excluded.owner_id,
                    stage = excluded.stage,
                    updated_at = excluded.updated_at,
                    payload = excluded.payload
                """,
                (
                    project.id,
                    project.owner_id,
                    project.stage.value,
                    project.updated_at.isoformat(),
                    payload,
                ),
            )
            await db.commit()

    async def get_project(self, project_id: str) -> ProjectRecord | None:
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute(
                "SELECT payload FROM projects WHERE id = ?", (project_id,)
            )
            row = await cursor.fetchone()
            if row is None:
                return None
            return ProjectRecord.model_validate_json(row[0])

    async def list_projects(self, owner_id: str | None = None) -> list[ProjectRecord]:
        async with aiosqlite.connect(self.db_path) as db:
            if owner_id:
                cursor = await db.execute(
                    "SELECT payload FROM projects WHERE owner_id = ? ORDER BY updated_at DESC",
                    (owner_id,),
                )
            else:
                cursor = await db.execute(
                    "SELECT payload FROM projects ORDER BY updated_at DESC"
                )
            rows = await cursor.fetchall()
            return [ProjectRecord.model_validate_json(r[0]) for r in rows]

    async def save_routing_log(self, entry: RoutingLogEntry) -> None:
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """
                INSERT OR REPLACE INTO routing_logs (id, project_id, created_at, payload)
                VALUES (?, ?, ?, ?)
                """,
                (
                    entry.id,
                    entry.project_id,
                    entry.created_at.isoformat(),
                    entry.model_dump_json(),
                ),
            )
            await db.commit()

    async def list_routing_logs(
        self, project_id: str | None = None, limit: int = 100
    ) -> list[RoutingLogEntry]:
        async with aiosqlite.connect(self.db_path) as db:
            if project_id:
                cursor = await db.execute(
                    """
                    SELECT payload FROM routing_logs
                    WHERE project_id = ?
                    ORDER BY created_at DESC LIMIT ?
                    """,
                    (project_id, limit),
                )
            else:
                cursor = await db.execute(
                    "SELECT payload FROM routing_logs ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                )
            rows = await cursor.fetchall()
            return [RoutingLogEntry.model_validate_json(r[0]) for r in reversed(rows)]

    async def save_audit_log(self, entry: AuditLogEntry) -> None:
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """
                INSERT OR REPLACE INTO audit_logs (id, project_id, created_at, payload)
                VALUES (?, ?, ?, ?)
                """,
                (
                    entry.id,
                    entry.project_id,
                    entry.created_at.isoformat(),
                    entry.model_dump_json(),
                ),
            )
            await db.commit()

    async def list_audit_logs(
        self, project_id: str | None = None, limit: int = 100
    ) -> list[AuditLogEntry]:
        async with aiosqlite.connect(self.db_path) as db:
            if project_id:
                cursor = await db.execute(
                    """
                    SELECT payload FROM audit_logs
                    WHERE project_id = ?
                    ORDER BY created_at DESC LIMIT ?
                    """,
                    (project_id, limit),
                )
            else:
                cursor = await db.execute(
                    "SELECT payload FROM audit_logs ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                )
            rows = await cursor.fetchall()
            return [AuditLogEntry.model_validate_json(r[0]) for r in reversed(rows)]

    async def get_memory(self, owner_id: str) -> AccountMemory | None:
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute(
                "SELECT payload FROM account_memories WHERE owner_id = ?",
                (owner_id,),
            )
            row = await cursor.fetchone()
            return AccountMemory.model_validate_json(row[0]) if row else None

    async def save_memory(self, memory: AccountMemory) -> None:
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """
                INSERT OR REPLACE INTO account_memories (owner_id, updated_at, payload)
                VALUES (?, ?, ?)
                """,
                (memory.owner_id, memory.updated_at.isoformat(), memory.model_dump_json()),
            )
            await db.commit()

    async def delete_memory(self, owner_id: str) -> None:
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute("DELETE FROM account_memories WHERE owner_id = ?", (owner_id,))
            await db.commit()


class LocalBlobStore(BlobStore):
    """Sandboxed per-user/per-project local workspace storage."""

    def __init__(self, root_dir: Path) -> None:
        self.root_dir = root_dir.resolve()
        self.root_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _safe_segment(raw: str) -> str:
        cleaned = "".join(ch if ch.isalnum() or ch in ("-", "_", ".") else "_" for ch in raw)
        return cleaned.strip("._") or "default"

    def _project_dir(self, owner_id: str, project_id: str) -> Path:
        path = (
            self.root_dir / self._safe_segment(owner_id) / self._safe_segment(project_id)
        ).resolve()
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _resolve_file(self, owner_id: str, project_id: str, relative_path: str) -> Path:
        base = self._project_dir(owner_id, project_id)
        target = (base / relative_path).resolve()
        if not target.is_relative_to(base):
            raise PermissionError(f"Path traversal blocked: {relative_path}")
        return target

    def workspace_path(self, owner_id: str, project_id: str) -> str:
        return str(self._project_dir(owner_id, project_id))

    def list_files(self, owner_id: str, project_id: str) -> list[str]:
        base = self._project_dir(owner_id, project_id)
        files: list[str] = []
        for path in sorted(base.rglob("*")):
            if path.is_file():
                rel = path.relative_to(base).as_posix()
                if rel.startswith(".sutradhar"):
                    continue
                if "__pycache__" in rel or ".pytest_cache" in rel:
                    continue
                files.append(rel)
        return files

    def read_file(self, owner_id: str, project_id: str, relative_path: str) -> str:
        target = self._resolve_file(owner_id, project_id, relative_path)
        return target.read_text(encoding="utf-8")

    def write_file(
        self, owner_id: str, project_id: str, relative_path: str, content: str
    ) -> str:
        target = self._resolve_file(owner_id, project_id, relative_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return relative_path
