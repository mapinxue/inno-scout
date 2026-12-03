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
