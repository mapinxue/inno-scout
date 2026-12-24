export type Severity = "ok" | "info" | "warning" | "critical";
export type CheckCategory = "health" | "security";

export interface ServiceMeta {
  name: string;
  owner: string;
  base_url: string;
  health_enabled: boolean;
  security_enabled: boolean;
}

export interface ScoutStatus {
  patrol_name: string;
  config_path: string;
  interval_minutes: number;
  analyzer_name: string;
  mock_ai: boolean;
  dry_run: boolean;
  is_running: boolean;
  last_error: string | null;
  next_run_at: string | null;
  services_count: number;
  services: ServiceMeta[];
  notifiers: string[];
}

export interface Observation {
  service: string;
  owner: string;
  category: CheckCategory;
  check_name: string;
  passed: boolean;
  severity_hint: Severity;
  summary: string;
  metrics: Record<string, unknown>;
  details: Record<string, unknown>;
  collected_at: string;
}

export interface Finding {
  service: string;
  category: CheckCategory;
  severity: Severity;
  title: string;
  description: string;
  evidence: string[];
  recommendation: string;
}

export interface PatrolReport {
  patrol_name: string;
  overall_severity: Severity;
  executive_summary: string;
  findings: Finding[];
  generated_at: string;
  analyzer_name: string;
}

export interface RunSummary {
  id: number;
  patrol_name: string;
  overall_severity: Severity;
  findings_count: number;
  executive_summary: string;
  created_at: string;
}

export interface RunDetail extends RunSummary {
  report: PatrolReport | null;
  observations: Observation[];
}

export type ProjectStatus = "draft" | "intake" | "planning" | "active" | "paused";
export type RuntimeEngine = "builtin" | "codex" | "claude_code";

export interface EngineInfo {
  kind: RuntimeEngine;
  label?: string;
  available: boolean;
  binary?: string;
  version?: string;
  detail?: string;
  default?: boolean;
}

export interface SandboxQueueStatus {
  max_concurrency: number;
  running: Array<{ project_id: number; slot: string }>;
  queued: number[];
  backend: string;
  docker_ready: boolean;
  idle_slots?: number;
}

export interface IntakeField {
  key: string;
  label: string;
  field_type: "text" | "textarea" | "number" | "select" | string;
  required: boolean;
  placeholder: string;
  default: string;
  help_text: string;
  options: string[];
}

export interface OutputSpec {
  language: string;
  summary_style: string;
  notify_min_severity: string;
  custom_instructions: string;
}

export interface NotificationConfig {
  feishu_webhook_url: string;
  feishu_webhook_secret: string;
  generic_webhook_url: string;
  generic_webhook_token: string;
  cooldown_minutes: number;
}

export interface ScheduledTaskSpec {
  name: string;
  category: string;
  description: string;
  enabled: boolean;
}

export interface ServiceTargetConfig {
  name: string;
  owner: string;
  base_url: string;
  health: {
    enabled: boolean;
    path: string;
    expected_status: number[];
    latency_warn_ms?: number | null;
  };
  security: {
    enabled: boolean;
    check_tls: boolean;
    check_headers: boolean;
    sensitive_paths: string[];
  };
}

export interface ProjectPlan {
  summary: string;
  interval_minutes: number;
  tasks: ScheduledTaskSpec[];
  output_spec: OutputSpec;
  patrol_config: {
    patrol_name: string;
    defaults: {
      timeout_seconds: number;
      latency_warn_ms: number;
      cert_warn_days: number;
      cooldown_minutes: number;
    };
    services: ServiceTargetConfig[];
  };
}

export type ExecutionMode = "patrol" | "standby";

export interface ProjectRecord {
  id: number;
  name: string;
  role: string;
  goal: string;
  status: ProjectStatus;
  execution_mode?: ExecutionMode;
  standby_api_key_prefix?: string;
  intake_questions: IntakeField[];
  intake_answers: Record<string, unknown>;
  plan: ProjectPlan | null;
  notification: NotificationConfig;
  knowledge_mounts?: string[];
  plugin_mounts?: number[];
  runtime_engine?: RuntimeEngine;
  runner_id: number | null;
  last_run_at: string | null;
  next_run_at: string | null;
  last_severity: Severity | null;
  last_error: string | null;
  created_at: string;
  updated_at: string;
  is_running?: boolean;
  services_count?: number;
}

export type RunnerStatus = "pending" | "online" | "offline";

export interface RunnerRecord {
  id: number;
  name: string;
  description: string;
  hostname: string;
  version: string;
  capabilities: string[];
  status: RunnerStatus;
  last_seen_at: string | null;
  created_at: string;
}

export type PluginRuntime = "python" | "typescript";

export interface PluginSecretSummary {
  id: number;
  plugin_id: number;
  key_name: string;
  masked_value: string;
  is_secret: boolean;
  description: string;
  updated_at: string;
}

export interface PluginRecord {
  id: number;
  slug: string;
  name: string;
  description: string;
  runtime: PluginRuntime;
  enabled: boolean;
  plugin_md: string;
  script_code: string;
  timeout_seconds: number;
  secrets: PluginSecretSummary[];
  last_run_at: string | null;
  last_run_ok: boolean | null;
  created_at: string;
  updated_at: string;
}

export interface RuntimeEnvStatus {
  python_available: boolean;
  python_version: string;
  typescript_available: boolean;
  typescript_version: string;
}

export interface PluginExecutionResult {
  ok: boolean;
  exit_code: number;
  duration_ms: number;
  stdout: string;
  stderr: string;
  parsed_json: Record<string, unknown> | unknown[] | null;
  runtime: PluginRuntime;
}

export interface PluginChatEngineInfo {
  kind: RuntimeEngine;
  label: string;
  configured: boolean;
  available: boolean;
  model: string;
  detail: string;
}

export interface PluginChatMessage {
  role: "user" | "assistant";
  content: string;
}

export interface PluginEnvHint {
  key_name: string;
  is_secret: boolean;
  description: string;
}

export interface PluginDraft {
  slug: string;
  name: string;
  description: string;
  runtime: PluginRuntime;
  plugin_md: string;
  script_code: string;
  timeout_seconds: number;
  env_hints: PluginEnvHint[];
}

export interface PluginChatResponse {
  reply: string;
  engine_used: string;
  draft: PluginDraft | null;
}

export interface EngineEffectivePreview {
  base_url: string;
  model: string;
  configured: boolean;
  wire_api?: string;
}

export interface ModelConfigPublic {
  openai_base_url: string;
  openai_model: string;
  codex_wire_api: "responses" | "chat";
  has_openai_api_key: boolean;
  masked_openai_api_key: string;
  anthropic_base_url: string;
  anthropic_model: string;
  reuse_openai_key_for_anthropic: boolean;
  has_anthropic_auth_token: boolean;
  masked_anthropic_auth_token: string;
  effective_builtin: EngineEffectivePreview;
  effective_codex: EngineEffectivePreview;
  effective_claude_code: EngineEffectivePreview;
  updated_at: string;
}

export type SessionStatus =
  | "queued"
  | "running"
  | "completed"
  | "failed"
  | (string & {});

/** 会话输入/产物附件元信息 */
export interface SessionFileInfo {
  filename: string;
  content_type?: string;
  size?: number;
  /** 产物下载地址（若后端未提供则由前端按 /sessions/{id}/artifacts/{filename} 拼装） */
  download_url?: string;
  /** 后端沙箱内的相对路径/标识（可选） */
  path?: string;
}

/** 会话中的单轮消息（用户输入或 Agent 输出） */
export interface SessionMessage {
  role: "user" | "assistant" | "system" | (string & {});
  content: string;
  files?: SessionFileInfo[];
  engine_used?: string;
  duration_ms?: number;
  created_at?: string;
}

/** 守候模式一次会话（Session I/O）记录 */
export interface ProjectSessionRecord {
  session_id: string;
  project_id?: number;
  status: SessionStatus;
  /** 首轮输入文字 */
  input?: string;
  /** 首轮输入附件 */
  input_files?: SessionFileInfo[];
  /** Agent 文字输出（完整文本） */
  output?: string;
  /** Agent 文字输出（别名，取非空者） */
  text?: string;
  summary?: string;
  /** 产物附件列表 */
  artifacts?: SessionFileInfo[];
  /** 同会话多轮消息 */
  messages?: SessionMessage[];
  engine_used?: string;
  duration_ms?: number;
  error?: string | null;
  poll_url?: string;
  created_at?: string;
  updated_at?: string;
  completed_at?: string | null;
  [key: string]: unknown;
}

export type UserRole = "admin" | "member" | "viewer";

export interface ManagedUser {
  id: number;
  username: string;
  display_name: string;
  role: UserRole;
  is_active: boolean;
  totp_enabled: boolean;
  locked_until?: string | null;
  created_at: string;
}
