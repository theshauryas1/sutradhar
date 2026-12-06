"""Domain models across all 8 layers of the Sutradhar architecture."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field


def utc_now() -> datetime:
    return datetime.now(UTC)


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex[:10]}"


class ProjectStage(StrEnum):
    INTERACTION = "interaction"
    INGESTING_CONTEXT = "ingesting_context"
    AWAITING_CONTEXT_CLARIFICATION = "awaiting_context_clarification"
    PLANNING = "planning"
    AWAITING_PLAN_APPROVAL = "awaiting_plan_approval"
    ORCHESTRATING = "orchestrating"
    CODING = "coding"
    QA_TESTING = "qa_testing"
    SECURITY_REVIEW = "security_review"
    BUILDING = "building"
    PREVIEW_READY = "preview_ready"
    AWAITING_DEPLOY_APPROVAL = "awaiting_deploy_approval"
    DEPLOYED = "deployed"
    PAUSED_MODEL_UNAVAILABLE = "paused_model_unavailable"
    FAILED = "failed"


class AgentRole(StrEnum):
    CONCIERGE = "concierge"
    INPUT_PROCESSOR = "input_processor"
    PLANNER = "planner"
    ENGINEERING_MANAGER = "engineering_manager"
    CODING = "coding"
    DATA_ANALYTICS = "data_analytics"
    QA = "qa"
    SECURITY = "security"
    DEVOPS = "devops"


class TaskStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    QA_PENDING = "qa_pending"
    QA_FAILED = "qa_failed"
    SECURITY_FAILED = "security_failed"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"


class ArmorVerdict(BaseModel):
    allowed: bool
    risk_level: str = "low"  # low | medium | high | critical
    findings: list[str] = Field(default_factory=list)
    sanitized_text: str
    adapter: str = "local_model_armor"
    checked_at: datetime = Field(default_factory=utc_now)


class PlanModule(BaseModel):
    name: str
    owner_agent: str
    summary: str
    files: list[str] = Field(default_factory=list)


class PlanTaskSpec(BaseModel):
    id: str = Field(default_factory=lambda: new_id("task"))
    title: str
    description: str
    assigned_role: AgentRole = AgentRole.CODING
    depends_on: list[str] = Field(default_factory=list)
    acceptance_criteria: list[str] = Field(default_factory=list)


class DevelopmentPlan(BaseModel):
    plan_id: str = Field(default_factory=lambda: new_id("plan"))
    version: int = 1
    app_name: str
    summary: str
    tech_stack: dict[str, str] = Field(default_factory=dict)
    modules: list[PlanModule] = Field(default_factory=list)
    tasks: list[PlanTaskSpec] = Field(default_factory=list)
    security_requirements: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=utc_now)
    approved: bool = False
    revision_notes: str | None = None


class TaskRecord(BaseModel):
    id: str
    project_id: str
    title: str
    description: str
    assigned_role: AgentRole
    status: TaskStatus = TaskStatus.PENDING
    depends_on: list[str] = Field(default_factory=list)
    acceptance_criteria: list[str] = Field(default_factory=list)
    retries: int = 0
    last_model_used: str | None = None
    output_summary: str | None = None
    qa_feedback: str | None = None
    security_feedback: str | None = None
    updated_at: datetime = Field(default_factory=utc_now)


class QAIssue(BaseModel):
    severity: str
    file: str | None = None
    description: str
    reproduction: str | None = None


class QAReport(BaseModel):
    report_id: str = Field(default_factory=lambda: new_id("qa"))
    project_id: str
    attempt: int
    model_used: str
    passed: bool
    tests_run: int = 0
    tests_passed: int = 0
    tests_failed: int = 0
    summary: str
    issues: list[QAIssue] = Field(default_factory=list)
    command_output: str = ""
    created_at: datetime = Field(default_factory=utc_now)


class SecurityFinding(BaseModel):
    severity: str  # low | medium | high | critical
    category: str
    file: str | None = None
    description: str
    remediation: str


class SecurityReport(BaseModel):
    report_id: str = Field(default_factory=lambda: new_id("sec"))
    project_id: str
    attempt: int
    model_used: str
    approved: bool
    summary: str
    findings: list[SecurityFinding] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=utc_now)


class PreviewDeployment(BaseModel):
    preview_id: str = Field(default_factory=lambda: new_id("prev"))
    project_id: str
    url: str
    entry_file: str = "index.html"
    app_type: str = "web"
    build_status: str = "ready"
    build_logs: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=utc_now)
    expires_at: datetime
    expired: bool = False
    promoted_to_production: bool = False
    production_url: str | None = None
    production_deployed_at: datetime | None = None


class ChatMessage(BaseModel):
    id: str = Field(default_factory=lambda: new_id("msg"))
    role: str  # user | concierge | system | agent
    source: str = "text"  # text | voice | workflow
    content: str
    armor_verdict: ArmorVerdict | None = None
    created_at: datetime = Field(default_factory=utc_now)


class RoutingLogEntry(BaseModel):
    id: str = Field(default_factory=lambda: new_id("route"))
    project_id: str | None = None
    task_id: str | None = None
    agent_role: str
    requested_primary: str
    selected_model: str
    pool_tier: str  # primary | fallback
    fallback_reason: str | None = None
    status: str  # success | error | fallback_success
    latency_ms: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    estimated_cost_usd: float = 0.0
    created_at: datetime = Field(default_factory=utc_now)


class AuditLogEntry(BaseModel):
    id: str = Field(default_factory=lambda: new_id("audit"))
    project_id: str | None = None
    actor: str
    action: str
    resource: str
    outcome: str = "success"  # success | denied | error
    details: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)


class ResourceCategory(StrEnum):
    UI_REFERENCE = "ui_reference"
    PRD_SPEC = "prd_spec"
    DOCUMENT = "document"
    PRESENTATION = "presentation"
    DATASET = "dataset"
    SPREADSHEET_DATABASE = "spreadsheet_database"
    ML_DATASET = "ml_dataset"
    DATABASE_CONNECTION = "database_connection"
    UNKNOWN = "unknown"


class ExcelSheetProfile(BaseModel):
    sheet_name: str
    row_count: int
    column_count: int
    columns: list[str] = Field(default_factory=list)
    column_types: dict[str, str] = Field(default_factory=dict)
    missing_values: dict[str, int] = Field(default_factory=dict)
    duplicate_rows: int = 0
    candidate_primary_keys: list[str] = Field(default_factory=list)
    sample_rows: list[dict[str, Any]] = Field(default_factory=list)


class DatasetProfile(BaseModel):
    format: str
    sheets: list[ExcelSheetProfile] = Field(default_factory=list)
    cross_sheet_relationships: list[str] = Field(default_factory=list)
    quality_warnings: list[str] = Field(default_factory=list)
    ml_feasibility: str | None = None


class DatabaseSchemaProfile(BaseModel):
    engine: str  # postgresql | mysql | bigquery | sqlite
    display_target: str  # sanitized host/db without credentials
    access_mode: str = "read_only"
    tables: list[dict[str, Any]] = Field(default_factory=list)
    notes: str | None = None


class IngestedResource(BaseModel):
    resource_id: str = Field(default_factory=lambda: new_id("res"))
    filename: str
    mime_type: str = "application/octet-stream"
    size_bytes: int = 0
    storage_ref: str
    user_description: str | None = None
    detected_category: ResourceCategory = ResourceCategory.UNKNOWN
    confirmed_category: ResourceCategory | None = None
    confidence: float = 0.0
    extracted_summary: str = ""
    extracted_text_preview: str = ""
    dataset_profile: DatasetProfile | None = None
    database_profile: DatabaseSchemaProfile | None = None
    ui_analysis: str | None = None
    needs_clarification: bool = False
    clarification_reason: str | None = None


class ClarificationQuestion(BaseModel):
    question_id: str = Field(default_factory=lambda: new_id("clarify"))
    resource_id: str | None = None
    question: str
    uncertainty_reason: str
    suggested_options: list[str] = Field(default_factory=list)
    answer: str | None = None
    confirmed_category: ResourceCategory | None = None
    resolved: bool = False


class UnifiedProjectContext(BaseModel):
    context_id: str = Field(default_factory=lambda: new_id("ctx"))
    project_description: str
    original_instructions: str
    detected_languages: list[str] = Field(default_factory=lambda: ["en"])
    normalized_intent: str
    document_analysis: list[str] = Field(default_factory=list)
    ui_analysis: list[str] = Field(default_factory=list)
    dataset_analysis: list[str] = Field(default_factory=list)
    database_analysis: list[str] = Field(default_factory=list)
    ml_feasibility_notes: list[str] = Field(default_factory=list)
    user_confirmations: list[str] = Field(default_factory=list)
    resource_refs: list[dict[str, str]] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=utc_now)


class ProjectRecord(BaseModel):
    id: str = Field(default_factory=lambda: new_id("proj"))
    owner_id: str
    name: str
    prompt: str
    stage: ProjectStage = ProjectStage.INTERACTION
    resources: list[IngestedResource] = Field(default_factory=list)
    clarifications: list[ClarificationQuestion] = Field(default_factory=list)
    unified_context: UnifiedProjectContext | None = None
    plan: DevelopmentPlan | None = None
    tasks: list[TaskRecord] = Field(default_factory=list)
    qa_reports: list[QAReport] = Field(default_factory=list)
    security_reports: list[SecurityReport] = Field(default_factory=list)
    preview: PreviewDeployment | None = None
    messages: list[ChatMessage] = Field(default_factory=list)
    error_message: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class AccountMemory(BaseModel):
    """Compact 2-4 line plain-text memory per Google account."""

    owner_id: str
    summary: str = ""
    updated_at: datetime = Field(default_factory=utc_now)
