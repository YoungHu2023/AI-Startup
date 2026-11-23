"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import type { ReactNode } from "react";
import {
  Check,
  Code2,
  HardDrive,
  KeyRound,
  RefreshCcw,
  RotateCcw,
  Save,
  Settings,
  ShieldCheck,
  TriangleAlert,
} from "lucide-react";

import { MainLayout } from "@/components/layout/main";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import {
  fetchBackendSettings,
  fetchHealth,
  getDashboardApiConfig,
  resetBackendSettings,
  resetDashboardApiConfig,
  saveDashboardApiConfig,
  updateBackendSettings,
} from "@/lib/api";
import {
  BackendSettings,
  BackendSettingsUpdate,
  DashboardApiConfig,
  Health,
} from "@/lib/types";

type ProviderDraft = BackendSettingsUpdate["provider"];

const emptyProvider: ProviderDraft = {
  name: "tritonai",
  base_url: "",
  base_url_env: "",
  api_key_env: "",
  api_key_configured: false,
  default_model: "",
  cost_per_million_input: 0,
  cost_per_million_output: 0,
};

export default function SettingsPage() {
  const [apiConfig, setApiConfig] = useState<DashboardApiConfig>({
    backendUrl: "",
    pairingToken: "",
  });
  const [health, setHealth] = useState<Health | null>(null);
  const [settings, setSettings] = useState<BackendSettings | null>(null);
  const [workspaceRoot, setWorkspaceRoot] = useState("");
  const [provider, setProvider] = useState<ProviderDraft>(emptyProvider);
  const [hardTokenCeiling, setHardTokenCeiling] = useState(100000);
  const [dashboardOrigins, setDashboardOrigins] = useState("");
  const [commandPrefixes, setCommandPrefixes] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const applyBackendSettings = useCallback((next: BackendSettings) => {
    setSettings(next);
    setWorkspaceRoot(next.workspace_root);
    setProvider(next.provider);
    setHardTokenCeiling(next.budget.hard_token_ceiling);
    setDashboardOrigins(next.dashboard_origins.join("\n"));
    setCommandPrefixes(next.command_prefixes.join("\n"));
  }, []);

  const load = useCallback(async () => {
    try {
      const config = getDashboardApiConfig();
      const [healthRes, settingsRes] = await Promise.all([fetchHealth(), fetchBackendSettings()]);
      setApiConfig(config);
      setHealth(healthRes);
      applyBackendSettings(settingsRes);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setLoading(false);
    }
  }, [applyBackendSettings]);

  useEffect(() => {
    const pending = window.setTimeout(() => void load(), 0);
    return () => window.clearTimeout(pending);
  }, [load]);

  function refresh() {
    setLoading(true);
    setError(null);
    setMessage(null);
    void load();
  }

  async function handleSaveDashboard(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    setError(null);
    setMessage(null);
    try {
      const saved = saveDashboardApiConfig(apiConfig);
      setApiConfig(saved);
      const [healthRes, settingsRes] = await Promise.all([fetchHealth(), fetchBackendSettings()]);
      setHealth(healthRes);
      applyBackendSettings(settingsRes);
      setMessage("Dashboard connection saved");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSaving(false);
    }
  }

  async function handleSaveBackend(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    setError(null);
    setMessage(null);
    try {
      const updated = await updateBackendSettings({
        workspace_root: workspaceRoot,
        provider,
        budget: {
          hard_token_ceiling: hardTokenCeiling,
        },
        dashboard_origins: lines(dashboardOrigins),
        command_prefixes: lines(commandPrefixes),
      });
      applyBackendSettings(updated);
      setMessage("Backend settings saved");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSaving(false);
    }
  }

  async function handleResetDashboard() {
    setSaving(true);
    setError(null);
    setMessage(null);
    try {
      const reset = resetDashboardApiConfig();
      setApiConfig(reset);
      const [healthRes, settingsRes] = await Promise.all([fetchHealth(), fetchBackendSettings()]);
      setHealth(healthRes);
      applyBackendSettings(settingsRes);
      setMessage("Dashboard connection reset");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSaving(false);
    }
  }

  async function handleResetAll() {
    if (
      !window.confirm(
        "Reset all dashboard and backend settings to defaults? This will overwrite saved provider, budget, workspace, origin, and command allowlist settings.",
      )
    ) {
      return;
    }
    setSaving(true);
    setError(null);
    setMessage(null);
    try {
      const resetApi = resetDashboardApiConfig();
      setApiConfig(resetApi);
      const resetSettings = await resetBackendSettings();
      const healthRes = await fetchHealth();
      setHealth(healthRes);
      applyBackendSettings(resetSettings);
      setMessage("All settings reset to defaults");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <MainLayout>
      <div className="mx-auto flex h-full max-w-7xl flex-col gap-5">
        <header className="flex flex-col gap-3 md:flex-row md:items-end md:justify-between">
          <div>
            <div className="mb-2 flex items-center gap-2">
              <Settings className="size-5 text-primary" />
              <Badge variant={health?.status === "ok" ? "secondary" : "destructive"}>
                {health ? `Backend ${health.status}` : "Backend unknown"}
              </Badge>
              {settings?.provider.api_key_configured && (
                <Badge variant="outline">
                  <ShieldCheck className="size-3 text-emerald-600" />
                  API key configured
                </Badge>
              )}
            </div>
            <h1 className="text-3xl font-semibold tracking-tight">Settings</h1>
          </div>
          <div className="flex flex-wrap gap-2">
            <Button variant="outline" onClick={refresh} disabled={loading || saving}>
              <RefreshCcw className="size-4" />
              Refresh
            </Button>
            <Button variant="destructive" onClick={() => void handleResetAll()} disabled={saving}>
              <TriangleAlert className="size-4" />
              Reset All Settings to Default
            </Button>
          </div>
        </header>

        {error && (
          <Card className="border-destructive/40 bg-destructive/5 p-4 text-sm text-destructive">
            {error}
          </Card>
        )}
        {message && (
          <Card className="border-emerald-500/40 bg-emerald-500/5 p-4 text-sm text-emerald-700 dark:text-emerald-300">
            <Check className="mr-2 inline size-4" />
            {message}
          </Card>
        )}

        {loading ? (
          <div className="grid gap-4 md:grid-cols-2">
            {Array.from({ length: 4 }).map((_, index) => (
              <Card key={index} className="p-4">
                <Skeleton className="h-5 w-48" />
                <Skeleton className="mt-4 h-9 w-full" />
                <Skeleton className="mt-3 h-9 w-full" />
              </Card>
            ))}
          </div>
        ) : (
          <>
            <section className="grid gap-4 lg:grid-cols-[minmax(320px,460px)_1fr]">
              <Card className="p-4">
                <form onSubmit={handleSaveDashboard} className="space-y-4">
                  <SectionTitle icon={<KeyRound className="size-5 text-primary" />} title="Dashboard Connection" />
                  <TextField
                    label="Backend URL"
                    value={apiConfig.backendUrl}
                    onChange={(value) =>
                      setApiConfig((current) => ({ ...current, backendUrl: value }))
                    }
                    placeholder="http://127.0.0.1:8000"
                  />
                  <TextField
                    label="Pairing Token"
                    value={apiConfig.pairingToken}
                    onChange={(value) =>
                      setApiConfig((current) => ({ ...current, pairingToken: value }))
                    }
                    type="password"
                  />
                  <div className="flex flex-wrap gap-2">
                    <Button type="submit" disabled={saving}>
                      <Save className="size-4" />
                      Save
                    </Button>
                    <Button
                      type="button"
                      variant="outline"
                      disabled={saving}
                      onClick={() => void handleResetDashboard()}
                    >
                      <RotateCcw className="size-4" />
                      Reset
                    </Button>
                  </div>
                </form>
              </Card>

              <Card className="p-4">
                <form onSubmit={handleSaveBackend} className="space-y-4">
                  <SectionTitle icon={<HardDrive className="size-5 text-primary" />} title="Workspace" />
                  <TextField
                    label="Workspace Root"
                    value={workspaceRoot}
                    onChange={setWorkspaceRoot}
                  />
                  <div className="grid gap-3 md:grid-cols-2">
                    <ReadOnlyField label="Projects Root" value={settings?.projects_root ?? ""} />
                    <ReadOnlyField label="Config Root" value={settings?.config_root ?? ""} />
                  </div>
                  <Button type="submit" disabled={saving}>
                    <Save className="size-4" />
                    Save Backend Settings
                  </Button>
                </form>
              </Card>
            </section>

            <form onSubmit={handleSaveBackend} className="grid gap-4 lg:grid-cols-2">
              <Card className="p-4">
                <SectionTitle icon={<Code2 className="size-5 text-primary" />} title="Provider" />
                <div className="mt-4 grid gap-3 md:grid-cols-2">
                  <TextField label="Provider" value={provider.name} onChange={() => {}} disabled />
                  <TextField
                    label="Model"
                    value={provider.default_model}
                    onChange={(value) =>
                      setProvider((current) => ({ ...current, default_model: value }))
                    }
                  />
                  <TextField
                    label="Base URL"
                    value={provider.base_url}
                    onChange={(value) =>
                      setProvider((current) => ({ ...current, base_url: value }))
                    }
                  />
                  <TextField
                    label="Base URL Env"
                    value={provider.base_url_env ?? ""}
                    onChange={(value) =>
                      setProvider((current) => ({ ...current, base_url_env: value }))
                    }
                  />
                  <TextField
                    label="API Key Env"
                    value={provider.api_key_env}
                    onChange={(value) =>
                      setProvider((current) => ({ ...current, api_key_env: value }))
                    }
                  />
                  <ReadOnlyField
                    label="API Key"
                    value={provider.api_key_configured ? "configured" : "missing"}
                  />
                  <NumberField
                    label="Input Cost"
                    value={provider.cost_per_million_input}
                    onChange={(value) =>
                      setProvider((current) => ({ ...current, cost_per_million_input: value }))
                    }
                  />
                  <NumberField
                    label="Output Cost"
                    value={provider.cost_per_million_output}
                    onChange={(value) =>
                      setProvider((current) => ({ ...current, cost_per_million_output: value }))
                    }
                  />
                </div>
                <Button type="submit" className="mt-4" disabled={saving}>
                  <Save className="size-4" />
                  Save Backend Settings
                </Button>
              </Card>

              <div className="grid gap-4">
                <Card className="p-4">
                  <SectionTitle icon={<TriangleAlert className="size-5 text-primary" />} title="Token Ceiling" />
                  <div className="mt-4 grid gap-3 md:grid-cols-2">
                    <NumberField
                      label="Hard Token Ceiling"
                      value={hardTokenCeiling}
                      onChange={setHardTokenCeiling}
                      step={1000}
                    />
                    <ReadOnlyField
                      label="Prompt Behavior"
                      value="Blocks run and creates approval when reached"
                    />
                  </div>
                  <Button type="submit" className="mt-4" disabled={saving}>
                    <Save className="size-4" />
                    Save Backend Settings
                  </Button>
                </Card>
                <Card className="p-4">
                  <SectionTitle icon={<ShieldCheck className="size-5 text-primary" />} title="Dashboard Origins" />
                  <TextareaField value={dashboardOrigins} onChange={setDashboardOrigins} />
                </Card>
                <Card className="p-4">
                  <SectionTitle icon={<Code2 className="size-5 text-primary" />} title="Command Allowlist" />
                  <TextareaField value={commandPrefixes} onChange={setCommandPrefixes} />
                  <Button type="submit" className="mt-4" disabled={saving}>
                    <Save className="size-4" />
                    Save Backend Settings
                  </Button>
                </Card>
              </div>
            </form>
          </>
        )}
      </div>
    </MainLayout>
  );
}

function SectionTitle({ icon, title }: { icon: ReactNode; title: string }) {
  return (
    <div className="flex items-center gap-2">
      {icon}
      <h2 className="font-semibold">{title}</h2>
    </div>
  );
}

function TextField({
  label,
  value,
  onChange,
  placeholder,
  type = "text",
  disabled = false,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  type?: string;
  disabled?: boolean;
}) {
  return (
    <label className="block">
      <span className="text-xs font-medium uppercase text-muted-foreground">{label}</span>
      <input
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className="mt-1 h-9 w-full rounded-md border border-input bg-background px-3 text-sm outline-none transition focus-visible:ring-2 focus-visible:ring-ring/40 disabled:opacity-70"
        placeholder={placeholder}
        type={type}
        disabled={disabled}
      />
    </label>
  );
}

function NumberField({
  label,
  value,
  onChange,
  step = 0.01,
}: {
  label: string;
  value: number;
  onChange: (value: number) => void;
  step?: number;
}) {
  return (
    <label className="block">
      <span className="text-xs font-medium uppercase text-muted-foreground">{label}</span>
      <input
        value={Number.isFinite(value) ? value : 0}
        onChange={(event) => onChange(Number(event.target.value))}
        className="mt-1 h-9 w-full rounded-md border border-input bg-background px-3 text-sm outline-none transition focus-visible:ring-2 focus-visible:ring-ring/40"
        min="0"
        step={step}
        type="number"
      />
    </label>
  );
}

function ReadOnlyField({ label, value }: { label: string; value: string }) {
  return (
    <div className="min-w-0">
      <p className="text-xs font-medium uppercase text-muted-foreground">{label}</p>
      <p className="mt-1 break-all rounded-md border border-border bg-muted px-3 py-2 font-mono text-sm">
        {value}
      </p>
    </div>
  );
}

function TextareaField({
  value,
  onChange,
}: {
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <textarea
      value={value}
      onChange={(event) => onChange(event.target.value)}
      className="mt-4 min-h-32 w-full resize-y rounded-md border border-input bg-background px-3 py-2 font-mono text-sm outline-none transition focus-visible:ring-2 focus-visible:ring-ring/40"
    />
  );
}

function lines(value: string): string[] {
  return value
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean);
}
