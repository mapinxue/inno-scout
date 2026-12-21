export type ContractReviewStatus = "pending" | "queued" | "running" | "completed" | "failed";
export type ContractRiskLevel = "high" | "medium" | "low";

export interface ContractReviewRecord {
  id: number;
  project_id: number | null;
  title: string;
  filename: string;
  source_type: string;
  file_sha256: string;
  status: ContractReviewStatus;
  runtime: string;
  overall_risk: string | null;
  summary: string;
  risks_count: number;
  high_count: number;
  medium_count: number;
  low_count: number;
  error: string | null;
  callback_url: string;
  knowledge_mounts?: string[];
  duration_ms: number;
  cost_usd: number | null;
  created_at: string;
  completed_at: string | null;
}

export interface ContractReviewCreatePayload {
  title?: string;
  filename: string;
  content_base64: string;
  runtime?: string;
  project_id?: number | null;
  callback_url?: string;
  knowledge_mounts?: string[];
}

export interface ContractRiskItem {
  id: string;
  rule_id: string | null;
  topic: string;
  severity: ContractRiskLevel;
  title: string;
  paragraph_id: string;
  exact_quote: string;
  issue: string;
  suggestion: string;
  validated: boolean;
  validation_note: string;
}

export interface ContractTriage {
  contract_type: string;
  parties: string[];
  missing_clauses: string[];
  focus_topics: string[];
  summary: string;
}

export interface ContractReviewStats {
  paragraphs: number;
  tables: number;
  rules_in_playbook: number;
  candidates: number;
  validated: number;
  rejected: number;
  duration_ms: number;
  cost_usd: number | null;
  input_tokens: number;
  output_tokens: number;
  model: string;
}

export interface ContractReviewReport {
  review_id: number;
  title: string;
  filename: string;
  runtime: string;
  overall_risk: string;
  summary: string;
  risks: ContractRiskItem[];
  rejected_risks: ContractRiskItem[];
  triage: ContractTriage | null;
  stats: ContractReviewStats;
  generated_at: string;
}

export interface ContractAuditItem {
  id: number;
  review_id: number;
  event: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface ContractRuntimeInfo {
  kind: string;
  label?: string;
  available: boolean;
  version?: string;
  detail?: string;
  default?: boolean;
  binary?: string;
}

export interface ContractQueueSnapshot {
  max_concurrency: number;
  running: { review_id: number; slot: string }[];
  queued: number[];
  idle_slots: number;
}

export interface ContractSandboxStatus {
  mode: string;
  backend: string;
  max_concurrency: number;
  volume: string;
  image: string;
}
