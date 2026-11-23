import {
  Agent,
  Approval,
  BackendSettings,
  BackendSettingsUpdate,
  ConversationMessage,
  DashboardApiConfig,
  Health,
  Run,
  RunArtifact,
  RunEvent,
  RunProduct,
  UsageSummary,
} from "@/lib/types";

const API_CONFIG_STORAGE_KEY = "llm-startup-dashboard-api-config";
const DEFAULT_API_URL = process.env.NEXT_PUBLIC_BACKEND_URL ?? "http://127.0.0.1:8000";
const DEFAULT_PAIRING_TOKEN = process.env.NEXT_PUBLIC_PAIRING_TOKEN ?? "dev-pairing-token";

export function getDashboardApiConfig(): DashboardApiConfig {
  const stored = readStoredApiConfig();
  return {
    backendUrl: normalizeBackendUrl(
      stored?.backendUrl ??
        requireConfiguredValue(DEFAULT_API_URL, "backend URL"),
    ),
    pairingToken:
      stored?.pairingToken ??
      requireConfiguredValue(DEFAULT_PAIRING_TOKEN, "pairing token"),
  };
}

export function saveDashboardApiConfig(config: DashboardApiConfig): DashboardApiConfig {
  const next = {
    backendUrl: normalizeBackendUrl(config.backendUrl),
    pairingToken: requireConfiguredValue(config.pairingToken, "pairing token"),
  };
  window.localStorage.setItem(API_CONFIG_STORAGE_KEY, JSON.stringify(next));
  return next;
}

export function resetDashboardApiConfig(): DashboardApiConfig {
  window.localStorage.removeItem(API_CONFIG_STORAGE_KEY);
  return getDashboardApiConfig();
}

function readStoredApiConfig(): DashboardApiConfig | null {
  if (typeof window === "undefined") return null;
  const raw = window.localStorage.getItem(API_CONFIG_STORAGE_KEY);
  if (!raw) return null;
  try {
    const parsed = JSON.parse(raw) as Partial<DashboardApiConfig>;
    if (!parsed.backendUrl && !parsed.pairingToken) return null;
    return {
      backendUrl: String(parsed.backendUrl ?? ""),
      pairingToken: String(parsed.pairingToken ?? ""),
    };
  } catch {
    return null;
  }
}

function normalizeBackendUrl(value: string): string {
  return requireConfiguredValue(value, "backend URL").replace(/\/+$/, "");
}

function requireConfiguredValue(value: string | undefined, name: string): string {
  const trimmed = value?.trim();
  if (!trimmed) {
    throw new Error(`Missing dashboard API configuration: ${name}`);
  }
  return trimmed;
}

function apiUrl(path: string): string {
  return `${getDashboardApiConfig().backendUrl}${path}`;
}

function authHeaders(extra?: HeadersInit): HeadersInit {
  return {
    "X-Pairing-Token": getDashboardApiConfig().pairingToken,
    ...extra,
  };
}

function normalizeRun(run: Run): Run {
  return {
    ...run,
    final_report: run.final_report ?? run.metadata?.final_report,
    tests_passed: run.tests_passed ?? run.metadata?.tests_passed,
    release_findings: run.release_findings ?? run.metadata?.release_findings,
    usage: run.usage ?? run.metadata?.usage,
    created_at: run.created_at ?? new Date().toISOString(),
  };
}

async function readJson<T>(res: Response, message: string): Promise<T> {
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`.trim();
    try {
      const payload = (await res.clone().json()) as { detail?: unknown };
      if (payload.detail) {
        detail = `${detail}: ${String(payload.detail)}`;
      }
    } catch {
      const text = await res.text();
      if (text.trim()) {
        detail = `${detail}: ${text.trim()}`;
      }
    }
    throw new Error(`${message} (${detail})`);
  }
  return res.json();
}

export async function fetchHealth(): Promise<Health> {
  const res = await fetch(apiUrl("/health"));
  return readJson(res, "Failed to fetch health");
}

export async function fetchRuns(): Promise<Run[]> {
  const res = await fetch(apiUrl("/runs"), {
    headers: authHeaders(),
  });
  const runs = await readJson<Run[]>(res, "Failed to fetch runs");
  return runs.map(normalizeRun);
}

export async function fetchUsageSummary(): Promise<UsageSummary> {
  const res = await fetch(apiUrl("/usage"), {
    headers: authHeaders(),
  });
  const summary = await readJson<UsageSummary>(res, "Failed to fetch usage summary");
  return {
    ...summary,
    last_run: summary.last_run ? normalizeRun(summary.last_run) : null,
  };
}

export async function fetchRun(runId: string): Promise<Run | null> {
  const res = await fetch(apiUrl(`/runs/${runId}`), {
    headers: authHeaders(),
  });
  if (res.status === 404) return null;
  const run = await readJson<Run>(res, "Failed to fetch run");
  return normalizeRun(run);
}

export async function createRun(request: string): Promise<Run> {
  const res = await fetch(apiUrl("/runs"), {
    method: "POST",
    headers: authHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify({ request }),
  });
  const run = await readJson<Run>(res, "Failed to create run");
  return normalizeRun({ ...run, request, created_at: run.created_at ?? new Date().toISOString() });
}

export async function deleteRun(runId: string): Promise<void> {
  const res = await fetch(apiUrl(`/runs/${runId}`), {
    method: "DELETE",
    headers: authHeaders(),
  });
  if (!res.ok) {
    throw new Error("Failed to delete run");
  }
}

export function fetchRunEvents(
  runId: string,
  callback: (event: RunEvent) => void,
  onError?: (error: Error) => void,
  onComplete?: () => void,
) {
  const controller = new AbortController();

  async function stream() {
    try {
      const res = await fetch(apiUrl(`/runs/${runId}/events`), {
        headers: authHeaders(),
        signal: controller.signal,
      });
      if (!res.ok || !res.body) {
        throw new Error("Failed to fetch run events");
      }

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let sequence = 0;

      while (!controller.signal.aborted) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        const chunks = buffer.split("\n\n");
        buffer = chunks.pop() ?? "";
        for (const chunk of chunks) {
          const line = chunk
            .split("\n")
            .find((item) => item.startsWith("data:"));
          if (!line) continue;
          const raw = JSON.parse(line.slice(5).trim());
          callback({
            event_id: String(raw.id ?? `${raw.ts}-${raw.type}-${sequence++}`),
            run_id: runId,
            ts: raw.ts,
            type: raw.type,
            data: raw.data ?? raw.payload ?? {},
          });
        }
      }
      if (!controller.signal.aborted) onComplete?.();
    } catch (error) {
      if (!controller.signal.aborted) {
        onError?.(error as Error);
      }
    }
  }

  void stream();
  return () => controller.abort();
}

export async function fetchRunArtifacts(runId: string): Promise<RunArtifact[]> {
  const res = await fetch(apiUrl(`/runs/${runId}/artifacts`), {
    headers: authHeaders(),
  });
  return readJson(res, "Failed to fetch artifacts");
}

export async function fetchRunArtifactContent(runId: string, artifactId: string): Promise<string> {
  const res = await fetch(apiUrl(`/runs/${runId}/artifacts/${artifactId}`), {
    headers: authHeaders(),
  });
  const { content } = await readJson<{ content: string }>(res, "Failed to fetch artifact content");
  return content;
}

export async function fetchRunProduct(runId: string): Promise<RunProduct | null> {
  const res = await fetch(apiUrl(`/runs/${runId}/product`), {
    headers: authHeaders(),
  });
  if (res.status === 404) return null;
  return readJson(res, "Failed to fetch generated product");
}

export async function fetchRunConversation(runId: string): Promise<ConversationMessage[]> {
  const res = await fetch(apiUrl(`/runs/${runId}/conversation`), {
    headers: authHeaders(),
  });
  return readJson(res, "Failed to fetch conversation");
}

export async function sendRunConversationMessage(
  runId: string,
  message: string,
): Promise<Run> {
  const res = await fetch(apiUrl(`/runs/${runId}/conversation`), {
    method: "POST",
    headers: authHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify({ message }),
  });
  const run = await readJson<Run>(res, "Failed to continue conversation");
  return normalizeRun(run);
}

export async function downloadRunProduct(runId: string, filename: string): Promise<void> {
  const res = await fetch(apiUrl(`/runs/${runId}/product/download`), {
    headers: authHeaders(),
  });
  if (!res.ok) {
    throw new Error(`Failed to download generated project (${res.status} ${res.statusText})`);
  }
  const blob = await res.blob();
  const url = window.URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename || `${runId}.zip`;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.URL.revokeObjectURL(url);
}

export async function fetchAgents(): Promise<Agent[]> {
  const res = await fetch(apiUrl("/agents"), {
    headers: authHeaders(),
  });
  return readJson(res, "Failed to fetch agents");
}

export async function fetchAgentToolOptions(): Promise<string[]> {
  const res = await fetch(apiUrl("/agents/tool-options"), {
    headers: authHeaders(),
  });
  const payload = await readJson<{ tools: string[] }>(res, "Failed to fetch agent tool options");
  return payload.tools;
}

export async function updateAgentTools(agentName: string, tools: string[]): Promise<Agent> {
  const res = await fetch(apiUrl(`/agents/${agentName}/tools`), {
    method: "POST",
    headers: authHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify({ tools }),
  });
  return readJson(res, "Failed to update agent tools");
}

export async function fetchBackendSettings(): Promise<BackendSettings> {
  const res = await fetch(apiUrl("/settings"), {
    headers: authHeaders(),
  });
  return readJson(res, "Failed to fetch settings");
}

export async function updateBackendSettings(
  settings: BackendSettingsUpdate,
): Promise<BackendSettings> {
  const res = await fetch(apiUrl("/settings"), {
    method: "POST",
    headers: authHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify(settings),
  });
  return readJson(res, "Failed to update settings");
}

export async function resetBackendSettings(): Promise<BackendSettings> {
  const res = await fetch(apiUrl("/settings/reset"), {
    method: "POST",
    headers: authHeaders(),
  });
  return readJson(res, "Failed to reset settings");
}

export async function pauseRun(runId: string): Promise<void> {
  const res = await fetch(apiUrl(`/runs/${runId}/pause`), {
    method: "POST",
    headers: authHeaders(),
  });
  if (!res.ok) {
    throw new Error("Failed to pause run");
  }
}

export async function resumeRun(runId: string): Promise<void> {
  const res = await fetch(apiUrl(`/runs/${runId}/resume`), {
    method: "POST",
    headers: authHeaders(),
  });
  if (!res.ok) {
    throw new Error("Failed to resume run");
  }
}

export async function fetchRunApprovals(runId: string): Promise<Approval[]> {
  const res = await fetch(apiUrl(`/runs/${runId}/approvals`), {
    headers: authHeaders(),
  });
  return readJson(res, "Failed to fetch approvals");
}

export async function decideApproval(
  runId: string,
  approvalId: string,
  approved: boolean,
): Promise<void> {
  const res = await fetch(apiUrl(`/runs/${runId}/approvals/${approvalId}`), {
    method: "POST",
    headers: authHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify({ approved }),
  });
  if (!res.ok) {
    throw new Error("Failed to decide approval");
  }
}
