export type ProjectStage =
  | 'interaction'
  | 'ingesting_context'
  | 'awaiting_context_clarification'
  | 'planning'
  | 'awaiting_plan_approval'
  | 'orchestrating'
  | 'coding'
  | 'qa_testing'
  | 'security_review'
  | 'building'
  | 'preview_ready'
  | 'awaiting_deploy_approval'
  | 'deployed'
  | 'paused_model_unavailable'
  | 'failed';

export type AgentRole =
  | 'concierge'
  | 'planner'
  | 'engineering_manager'
  | 'coding'
  | 'data_analytics'
  | 'qa'
  | 'security'
  | 'devops';

export interface ArmorVerdict {
  allowed: boolean;
  risk_level: string;
  findings: string[];
  sanitized_text: string;
  adapter: string;
  checked_at: string;
}

export interface PlanModule {
  name: string;
  owner_agent: string;
  summary: string;
  files: string[];
}

export interface PlanTaskSpec {
  id: string;
  title: string;
  description: string;
  assigned_role: AgentRole;
  depends_on: string[];
  acceptance_criteria: string[];
}

export interface DevelopmentPlan {
  plan_id: string;
  version: number;
  app_name: string;
  summary: string;
  tech_stack: Record<string, string>;
  modules: PlanModule[];
  tasks: PlanTaskSpec[];
  security_requirements: string[];
  created_at: string;
  approved: boolean;
  revision_notes?: string | null;
}

export interface TaskRecord {
  id: string;
  project_id: string;
  title: string;
  description: string;
  assigned_role: AgentRole;
  status: string;
  depends_on: string[];
  acceptance_criteria: string[];
  retries: number;
  last_model_used?: string | null;
  output_summary?: string | null;
  updated_at: string;
}

export interface QAIssue {
  severity: string;
  file?: string | null;
  description: string;
  reproduction?: string | null;
}

export interface QAReport {
  report_id: string;
  attempt: number;
  model_used: string;
  passed: boolean;
  tests_run: number;
  tests_passed: number;
  tests_failed: number;
  summary: string;
  issues: QAIssue[];
  command_output: string;
  created_at: string;
}

export interface SecurityFinding {
  severity: string;
  category: string;
  file?: string | null;
  description: string;
  remediation: string;
}

export interface SecurityReport {
  report_id: string;
  attempt: number;
  model_used: string;
  approved: boolean;
  summary: string;
  findings: SecurityFinding[];
  created_at: string;
}

export interface PreviewDeployment {
  preview_id: string;
  project_id: string;
  url: string;
  entry_file: string;
  build_status: string;
  build_logs: string[];
  created_at: string;
  expires_at: string;
  expired: boolean;
  promoted_to_production: boolean;
  production_url?: string | null;
  production_deployed_at?: string | null;
}

export interface ChatMessage {
  id: string;
  role: string;
  source: string;
  content: string;
  armor_verdict?: ArmorVerdict | null;
  created_at: string;
}

export interface ExcelSheetProfile {
  sheet_name: string;
  row_count: number;
  column_count: number;
  columns: string[];
  column_types: Record<string, string>;
  missing_values: Record<string, number>;
  duplicate_rows: number;
  candidate_primary_keys: string[];
}

export interface DatasetProfile {
  format: string;
  sheets: ExcelSheetProfile[];
  cross_sheet_relationships: string[];
  quality_warnings: string[];
  ml_feasibility?: string | null;
}

export interface DatabaseSchemaProfile {
  engine: string;
  display_target: string;
  access_mode: string;
  tables: Array<Record<string, unknown>>;
  notes?: string | null;
}

export interface IngestedResource {
  resource_id: string;
  filename: string;
  mime_type: string;
  size_bytes: number;
  storage_ref: string;
  user_description?: string | null;
  detected_category: string;
  confirmed_category?: string | null;
  confidence: number;
  extracted_summary: string;
  dataset_profile?: DatasetProfile | null;
  database_profile?: DatabaseSchemaProfile | null;
  ui_analysis?: string | null;
  needs_clarification: boolean;
  clarification_reason?: string | null;
}

export interface ClarificationQuestion {
  question_id: string;
  resource_id?: string | null;
  question: string;
  uncertainty_reason: string;
  suggested_options: string[];
  answer?: string | null;
  confirmed_category?: string | null;
  resolved: boolean;
}

export interface UnifiedProjectContext {
  context_id: string;
  project_description: string;
  original_instructions: string;
  detected_languages: string[];
  normalized_intent: string;
  document_analysis: string[];
  ui_analysis: string[];
  dataset_analysis: string[];
  database_analysis: string[];
  ml_feasibility_notes: string[];
  user_confirmations: string[];
  resource_refs: Array<Record<string, string>>;
}

export interface ProjectRecord {
  id: string;
  owner_id: string;
  name: string;
  prompt: string;
  stage: ProjectStage;
  resources: IngestedResource[];
  clarifications: ClarificationQuestion[];
  unified_context?: UnifiedProjectContext | null;
  plan?: DevelopmentPlan | null;
  tasks: TaskRecord[];
  qa_reports: QAReport[];
  security_reports: SecurityReport[];
  preview?: PreviewDeployment | null;
  messages: ChatMessage[];
  error_message?: string | null;
  created_at: string;
  updated_at: string;
}

export interface RoutingLogEntry {
  id: string;
  project_id?: string | null;
  task_id?: string | null;
  agent_role: string;
  requested_primary: string;
  selected_model: string;
  pool_tier: 'primary' | 'fallback';
  fallback_reason?: string | null;
  status: string;
  latency_ms: number;
  input_tokens: number;
  output_tokens: number;
  estimated_cost_usd: number;
  created_at: string;
}

export interface AuditLogEntry {
  id: string;
  project_id?: string | null;
  actor: string;
  action: string;
  resource: string;
  outcome: string;
  details: Record<string, unknown>;
  created_at: string;
}

export interface ModelHealthState {
  model_id: string;
  pool: 'primary' | 'fallback';
  status: string;
  consecutive_failures: number;
  total_requests: number;
  total_failures: number;
  total_input_tokens: number;
  total_output_tokens: number;
  total_cost_usd: number;
  avg_latency_ms: number;
  remaining_quota: number;
  last_error?: string | null;
  simulated_down: boolean;
  simulated_reason?: string | null;
}

export interface RouterSnapshot {
  invariants: {
    disjoint_verified: boolean;
    overlap: string[];
    primary_pool: string[];
    fallback_pool: string[];
    coding_qa_isolated: boolean;
  };
  models: ModelHealthState[];
  policies: Record<
    string,
    { role: string; primary_model: string; fallback_models: string[] }
  >;
  recent_logs?: RoutingLogEntry[];
}

export interface BlueprintStep {
  step: number;
  stage: string;
  component: string;
  input_data: string;
  action: string;
  output_data: string;
}

export interface BlueprintLayer {
  layer: string;
  components: string[];
  responsibility: string;
}

export interface VoiceBlueprint {
  title: string;
  summary: string;
  input_to_output_steps: BlueprintStep[];
  architecture_layers: BlueprintLayer[];
  mermaid_flowchart: string;
  markdown_doc: string;
  model_used?: string;
}

export interface LiveCodingEntry {
  id: string;
  timestamp: string;
  role: string;
  task_id?: string | null;
  kind: 'tool_call' | 'message';
  tool?: string;
  path?: string | null;
  detail: string;
}
