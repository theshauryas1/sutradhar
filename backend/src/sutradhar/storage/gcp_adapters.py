"""Google Cloud Firestore & Cloud Storage adapters for Cloud Run production mode."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sutradhar.models import AccountMemory, AuditLogEntry, ProjectRecord, RoutingLogEntry
from sutradhar.storage.base import BlobStore, StateStore


class FirestoreStateStore(StateStore):
    """Firestore-backed durable StateStore (requires optional `gcp` extra)."""

    def __init__(self, project_id: str, database: str = "(default)") -> None:
        self.gcp_project_id = project_id
        self.database = database
        self._client: Any = None

    async def initialize(self) -> None:
        try:
            from google.cloud import firestore  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError(
                "google-cloud-firestore is not installed. Install with `uv sync --extra gcp`."
            ) from exc
        self._client = firestore.AsyncClient(
            project=self.gcp_project_id, database=self.database
        )

    async def save_project(self, project: ProjectRecord) -> None:
        assert self._client is not None
        await self._client.collection("sutradhar_projects").document(project.id).set(
            project.model_dump(mode="json")
        )

    async def get_project(self, project_id: str) -> ProjectRecord | None:
        assert self._client is not None
        snap = await self._client.collection("sutradhar_projects").document(project_id).get()
        if not snap.exists:
            return None
        return ProjectRecord.model_validate(snap.to_dict())

    async def list_projects(self, owner_id: str | None = None) -> list[ProjectRecord]:
        assert self._client is not None
        col = self._client.collection("sutradhar_projects")
        query = col.where("owner_id", "==", owner_id) if owner_id else col
        results: list[ProjectRecord] = []
        async for doc in query.stream():
            results.append(ProjectRecord.model_validate(doc.to_dict()))
        results.sort(key=lambda p: p.updated_at, reverse=True)
        return results

    async def save_routing_log(self, entry: RoutingLogEntry) -> None:
        assert self._client is not None
        await self._client.collection("sutradhar_routing_logs").document(entry.id).set(
            entry.model_dump(mode="json")
        )

    async def list_routing_logs(
        self, project_id: str | None = None, limit: int = 100
    ) -> list[RoutingLogEntry]:
        assert self._client is not None
        col = self._client.collection("sutradhar_routing_logs")
        query = col.where("project_id", "==", project_id) if project_id else col
        items = [RoutingLogEntry.model_validate(d.to_dict()) async for d in query.stream()]
        items.sort(key=lambda e: e.created_at)
        return items[-limit:]

    async def save_audit_log(self, entry: AuditLogEntry) -> None:
        assert self._client is not None
        await self._client.collection("sutradhar_audit_logs").document(entry.id).set(
            entry.model_dump(mode="json")
        )

    async def list_audit_logs(
        self, project_id: str | None = None, limit: int = 100
    ) -> list[AuditLogEntry]:
        assert self._client is not None
        col = self._client.collection("sutradhar_audit_logs")
        query = col.where("project_id", "==", project_id) if project_id else col
        items = [AuditLogEntry.model_validate(d.to_dict()) async for d in query.stream()]
        items.sort(key=lambda e: e.created_at)
        return items[-limit:]

    async def get_memory(self, owner_id: str) -> AccountMemory | None:
        assert self._client is not None
        snap = await self._client.collection("sutradhar_memories").document(owner_id).get()
        if not snap.exists:
            return None
        return AccountMemory.model_validate(snap.to_dict())

    async def save_memory(self, memory: AccountMemory) -> None:
        assert self._client is not None
        await self._client.collection("sutradhar_memories").document(memory.owner_id).set(
            memory.model_dump(mode="json")
        )

    async def delete_memory(self, owner_id: str) -> None:
        assert self._client is not None
        await self._client.collection("sutradhar_memories").document(owner_id).delete()


class CloudSQLPostgresStateStore(StateStore):
    """Cloud SQL (PostgreSQL) StateStore using psycopg3 async connections."""

    def __init__(self, dsn: str) -> None:
        self.dsn = dsn

    async def initialize(self) -> None:
        import psycopg

        async with await psycopg.AsyncConnection.connect(self.dsn) as conn:
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sutradhar_projects (
                    id TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    updated_at TIMESTAMPTZ NOT NULL,
                    payload JSONB NOT NULL
                )
                """
            )
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sutradhar_routing_logs (
                    id TEXT PRIMARY KEY,
                    project_id TEXT,
                    created_at TIMESTAMPTZ NOT NULL,
                    payload JSONB NOT NULL
                )
                """
            )
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sutradhar_audit_logs (
                    id TEXT PRIMARY KEY,
                    project_id TEXT,
                    created_at TIMESTAMPTZ NOT NULL,
                    payload JSONB NOT NULL
                )
                """
            )
            await conn.commit()

    async def save_project(self, project: ProjectRecord) -> None:
        import psycopg

        async with await psycopg.AsyncConnection.connect(self.dsn) as conn:
            await conn.execute(
                """
                INSERT INTO sutradhar_projects (id, owner_id, stage, updated_at, payload)
                VALUES (%s, %s, %s, %s, %s::jsonb)
                ON CONFLICT (id) DO UPDATE SET
                    owner_id = EXCLUDED.owner_id,
                    stage = EXCLUDED.stage,
                    updated_at = EXCLUDED.updated_at,
                    payload = EXCLUDED.payload
                """,
                (
                    project.id,
                    project.owner_id,
                    project.stage.value,
                    project.updated_at,
                    project.model_dump_json(),
                ),
            )
            await conn.commit()

    async def get_project(self, project_id: str) -> ProjectRecord | None:
        import psycopg

        async with await psycopg.AsyncConnection.connect(self.dsn) as conn:
            cur = await conn.execute(
                "SELECT payload::text FROM sutradhar_projects WHERE id = %s",
                (project_id,),
            )
            row = await cur.fetchone()
            return ProjectRecord.model_validate_json(row[0]) if row else None

    async def list_projects(self, owner_id: str | None = None) -> list[ProjectRecord]:
        import psycopg

        async with await psycopg.AsyncConnection.connect(self.dsn) as conn:
            if owner_id:
                cur = await conn.execute(
                    "SELECT payload::text FROM sutradhar_projects WHERE owner_id = %s ORDER BY updated_at DESC",
                    (owner_id,),
                )
            else:
                cur = await conn.execute(
                    "SELECT payload::text FROM sutradhar_projects ORDER BY updated_at DESC"
                )
            rows = await cur.fetchall()
            return [ProjectRecord.model_validate_json(r[0]) for r in rows]

    async def save_routing_log(self, entry: RoutingLogEntry) -> None:
        import psycopg

        async with await psycopg.AsyncConnection.connect(self.dsn) as conn:
            await conn.execute(
                """
                INSERT INTO sutradhar_routing_logs (id, project_id, created_at, payload)
                VALUES (%s, %s, %s, %s::jsonb)
                ON CONFLICT (id) DO UPDATE SET payload = EXCLUDED.payload
                """,
                (entry.id, entry.project_id, entry.created_at, entry.model_dump_json()),
            )
            await conn.commit()

    async def list_routing_logs(
        self, project_id: str | None = None, limit: int = 100
    ) -> list[RoutingLogEntry]:
        import psycopg

        async with await psycopg.AsyncConnection.connect(self.dsn) as conn:
            if project_id:
                cur = await conn.execute(
                    "SELECT payload::text FROM sutradhar_routing_logs WHERE project_id = %s ORDER BY created_at DESC LIMIT %s",
                    (project_id, limit),
                )
            else:
                cur = await conn.execute(
                    "SELECT payload::text FROM sutradhar_routing_logs ORDER BY created_at DESC LIMIT %s",
                    (limit,),
                )
            rows = await cur.fetchall()
            return [RoutingLogEntry.model_validate_json(r[0]) for r in reversed(rows)]

    async def save_audit_log(self, entry: AuditLogEntry) -> None:
        import psycopg

        async with await psycopg.AsyncConnection.connect(self.dsn) as conn:
            await conn.execute(
                """
                INSERT INTO sutradhar_audit_logs (id, project_id, created_at, payload)
                VALUES (%s, %s, %s, %s::jsonb)
                ON CONFLICT (id) DO UPDATE SET payload = EXCLUDED.payload
                """,
                (entry.id, entry.project_id, entry.created_at, entry.model_dump_json()),
            )
            await conn.commit()

    async def list_audit_logs(
        self, project_id: str | None = None, limit: int = 100
    ) -> list[AuditLogEntry]:
        import psycopg

        async with await psycopg.AsyncConnection.connect(self.dsn) as conn:
            if project_id:
                cur = await conn.execute(
                    "SELECT payload::text FROM sutradhar_audit_logs WHERE project_id = %s ORDER BY created_at DESC LIMIT %s",
                    (project_id, limit),
                )
            else:
                cur = await conn.execute(
                    "SELECT payload::text FROM sutradhar_audit_logs ORDER BY created_at DESC LIMIT %s",
                    (limit,),
                )
            rows = await cur.fetchall()
            return [AuditLogEntry.model_validate_json(r[0]) for r in reversed(rows)]

    async def get_memory(self, owner_id: str) -> AccountMemory | None:
        return None

    async def save_memory(self, memory: AccountMemory) -> None:
        return None

    async def delete_memory(self, owner_id: str) -> None:
        return None


class GCSBlobStore(BlobStore):
    """Cloud Storage-backed BlobStore with local scratch mirror for MCP tool execution."""

    def __init__(self, bucket_name: str, local_cache_dir: Path) -> None:
        try:
            from google.cloud import storage  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError(
                "google-cloud-storage is not installed. Install with `uv sync --extra gcp`."
            ) from exc
        self._client = storage.Client()
        self._bucket = self._client.bucket(bucket_name)
        self.local_cache_dir = local_cache_dir.resolve()
        self.local_cache_dir.mkdir(parents=True, exist_ok=True)

    def _local_dir(self, owner_id: str, project_id: str) -> Path:
        path = (self.local_cache_dir / owner_id / project_id).resolve()
        path.mkdir(parents=True, exist_ok=True)
        return path

    def workspace_path(self, owner_id: str, project_id: str) -> str:
        return str(self._local_dir(owner_id, project_id))

    def list_files(self, owner_id: str, project_id: str) -> list[str]:
        prefix = f"workspaces/{owner_id}/{project_id}/"
        return sorted(
            blob.name.removeprefix(prefix)
            for blob in self._client.list_blobs(self._bucket, prefix=prefix)
        )

    def read_file(self, owner_id: str, project_id: str, relative_path: str) -> str:
        blob = self._bucket.blob(f"workspaces/{owner_id}/{project_id}/{relative_path}")
        return blob.download_as_text(encoding="utf-8")

    def write_file(
        self, owner_id: str, project_id: str, relative_path: str, content: str
    ) -> str:
        blob = self._bucket.blob(f"workspaces/{owner_id}/{project_id}/{relative_path}")
        blob.upload_from_string(content, content_type="text/plain; charset=utf-8")
        local_target = (self._local_dir(owner_id, project_id) / relative_path).resolve()
        local_target.parent.mkdir(parents=True, exist_ok=True)
        local_target.write_text(content, encoding="utf-8")
        return relative_path
