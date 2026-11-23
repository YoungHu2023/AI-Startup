export interface Run {
  run_id: string;
  project_id: string;
  request: string;
  status: "running" | "complete" | "blocked" | "failed";
  created_at: string;
  updated_at?: string;
  final_report?: string;
  tests_passed?: boolean;
  release_findings?: string[];
  usage?: RunUsage;
  metadata?: {
    stage?: string;
    stage_label?: string;
    parent_run_id?: string | null;
    error?: string;
    final_report?: string;
    tests_passed?: boolean;
    release_findings?: string[];
    usage?: RunUsage;
    [key: string]: unknown;
  };
}

export interface RunUsage {
  provider: string;
  model: string;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  requests: number;
  raw_response_count: number;
  estimated_cost_usd: number;
}

export interface UsageSummary {
  total: RunUsage;
  last_run: Run | null;
}

export interface Health {
  status: string;
  version: string;
  session_id?: string;
  provider_configured?: boolean;
}

export interface DashboardApiConfig {
  backendUrl: string;
  pairingToken: string;
}

export interface BackendSettings {
  workspace_root: string;
  projects_root: string;
  config_root: string;
  backend_session_id: string;
  provider: {
    name: string;
    base_url: string;
    base_url_env?: string | null;
    api_key_env: string;
    api_key_configured: boolean;
    default_model: string;
    cost_per_million_input: number;
    cost_per_million_output: number;
  };
  budget: {
    hard_token_ceiling: number;
  };
  dashboard_origins: string[];
  command_prefixes: string[];
}

export type BackendSettingsUpdate = Pick<
  BackendSettings,
  "workspace_root" | "provider" | "budget" | "dashboard_origins" | "command_prefixes"
>;

export interface RunEvent {
  event_id: string;
  run_id: string;
  ts: string;
  type: string;
  data: Record<string, unknown>;
}

export interface Agent {
  name: string;
  prompt_path: string;
  tools: string[];
  skills: string[];
  model: string;
}

export interface RunArtifact {
  artifact_id: string;
  path: string;
  kind: string;
  created_at: string;
  title?: string;
  description?: string;
}

export interface RunProduct {
  run_id: string;
  project_id: string;
  name: string;
  version: string;
  manifest: Record<string, unknown>;
  product_root?: string;
  extension_root: string;
  files: Array<{
    path: string;
    extension_path: string;
    size: number;
    kind: string;
  }>;
  download_filename: string;
  preview: {
    path: string | null;
    html: string | null;
    available: boolean;
  };
}

export interface ConversationMessage {
  message_id: number;
  run_id: string;
  ts: string;
  sender: string;
  role: string;
  content: string;
  metadata: Record<string, unknown>;
}

export interface Approval {
  approval_id: string;
  run_id: string;
  reason: string;
  created_at: string;
  decided_at?: string | null;
  status: "pending" | "approved" | "rejected";
  requested_by: string;
}
