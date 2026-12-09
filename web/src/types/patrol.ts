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

export interface ProjectRecord {
  id: number;
  name: string;
  role: string;
  goal: string;
  status: ProjectStatus;
  intake_questions: IntakeField[];
  intake_answers: Record<string, unknown>;
  plan: ProjectPlan | null;
  notification: NotificationConfig;
  last_run_at: string | null;
  next_run_at: string | null;
  last_severity: Severity | null;
  last_error: string | null;
  created_at: string;
  updated_at: string;
  is_running?: boolean;
  services_count?: number;
}
