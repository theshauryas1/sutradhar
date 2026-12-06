"""Abstract StateStore and BlobStore protocols for swappable local/GCP persistence."""

from __future__ import annotations

from abc import ABC, abstractmethod

from sutradhar.models import AccountMemory, AuditLogEntry, ProjectRecord, RoutingLogEntry


class StateStore(ABC):
    """Durable workflow state, routing logs, and audit log storage."""

    @abstractmethod
    async def initialize(self) -> None: ...

    @abstractmethod
    async def save_project(self, project: ProjectRecord) -> None: ...

    @abstractmethod
    async def get_project(self, project_id: str) -> ProjectRecord | None: ...

    @abstractmethod
    async def list_projects(self, owner_id: str | None = None) -> list[ProjectRecord]: ...

    @abstractmethod
    async def save_routing_log(self, entry: RoutingLogEntry) -> None: ...

    @abstractmethod
    async def list_routing_logs(
        self, project_id: str | None = None, limit: int = 100
    ) -> list[RoutingLogEntry]: ...

    @abstractmethod
    async def save_audit_log(self, entry: AuditLogEntry) -> None: ...

    @abstractmethod
    async def list_audit_logs(
        self, project_id: str | None = None, limit: int = 100
    ) -> list[AuditLogEntry]: ...

    @abstractmethod
    async def get_memory(self, owner_id: str) -> AccountMemory | None: ...

    @abstractmethod
    async def save_memory(self, memory: AccountMemory) -> None: ...

    @abstractmethod
    async def delete_memory(self, owner_id: str) -> None: ...


class BlobStore(ABC):
    """Workspace artifact and generated source file storage."""

    @abstractmethod
    def workspace_path(self, owner_id: str, project_id: str) -> str: ...

    @abstractmethod
    def list_files(self, owner_id: str, project_id: str) -> list[str]: ...

    @abstractmethod
    def read_file(self, owner_id: str, project_id: str, relative_path: str) -> str: ...

    @abstractmethod
    def write_file(
        self, owner_id: str, project_id: str, relative_path: str, content: str
    ) -> str: ...
