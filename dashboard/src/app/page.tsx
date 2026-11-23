"use client";

import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { motion } from "framer-motion";
import {
  AlarmClock,
  Ban,
  Check,
  CircleDot,
  DollarSign,
  LoaderCircle,
  Play,
  RefreshCcw,
  Sparkles,
  Trash2,
} from "lucide-react";

import { MainLayout } from "@/components/layout/main";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { createRun, deleteRun, fetchHealth, fetchRuns, fetchRun, fetchUsageSummary } from "@/lib/api";
import { Health, Run, UsageSummary } from "@/lib/types";

const statusIcons = {
  running: <AlarmClock className="size-4 text-amber-500" />,
  complete: <Check className="size-4 text-emerald-500" />,
  blocked: <Ban className="size-4 text-rose-500" />,
  failed: <Ban className="size-4 text-rose-500" />,
};

const statusLabels = {
  running: "Running",
  complete: "Complete",
  blocked: "Blocked",
  failed: "Failed",
};

const sampleRequest =
  "Build a browser-based Pomodoro timer with start, pause, and reset. Add keyboard controls.";
const welcomeRequestStoragePrefix = "llm-startup-dashboard-welcome:";

export default function Home() {
  const [runs, setRuns] = useState<Run[]>([]);
  const [loading, setLoading] = useState(true);
  const [creating, setCreating] = useState(false);
  const [deletingRunId, setDeletingRunId] = useState<string | null>(null);
  const [request, setRequest] = useState("");
  const [currentStage, setCurrentStage] = useState<string | null>(null);
  const [health, setHealth] = useState<Health | null>(null);
  const [usageSummary, setUsageSummary] = useState<UsageSummary | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [healthRes, runsRes, usageRes] = await Promise.all([
        fetchHealth(),
        fetchRuns(),
        fetchUsageSummary(),
      ]);
      setHealth(healthRes);
      setRuns(runsRes);
      setUsageSummary(usageRes);
      const sessionId = healthRes.session_id ?? `${healthRes.status}:${healthRes.version}`;
      setRequest((current) => current || firstRequestForBackendSession(sessionId));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    const pending = window.setTimeout(() => void load(), 0);
    return () => window.clearTimeout(pending);
  }, [load]);

  function refresh() {
    setLoading(true);
    setError(null);
    void load();
  }

  const counts = useMemo(
    () => ({
      total: runs.length,
      complete: runs.filter((run) => run.status === "complete").length,
      blocked: runs.filter((run) => run.status === "blocked").length,
      running: runs.filter((run) => run.status === "running").length,
    }),
    [runs],
  );

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmed = request.trim();
    if (!trimmed) return;

    setCreating(true);
    setCurrentStage("planning");
    setError(null);
    try {
      const run = await createRun(trimmed);
      setCurrentStage(readRunStage(run) ?? "planning");
      setRuns((current) => [run, ...current.filter((item) => item.run_id !== run.run_id)]);
      setRequest("");

      let latestRun = run;
      while (latestRun.status === "running") {
        await delay(1000);
        const nextRun = await fetchRun(latestRun.run_id);
        if (!nextRun) break;
        latestRun = nextRun;
        setCurrentStage(readRunStage(nextRun) ?? latestRun.status);
        setRuns((current) => [
          nextRun,
          ...current.filter((item) => item.run_id !== nextRun.run_id),
        ]);
      }

      const usageRes = await fetchUsageSummary();
      setUsageSummary(usageRes);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setCreating(false);
      setCurrentStage(null);
    }
  }

  async function handleDeleteRun(run: Run) {
    if (
      !window.confirm(
        `Delete ${run.project_id}? This removes the run record and generated project workspace.`,
      )
    ) {
      return;
    }
    setDeletingRunId(run.run_id);
    setError(null);
    try {
      await deleteRun(run.run_id);
      setRuns((current) => current.filter((item) => item.run_id !== run.run_id));
      const usageRes = await fetchUsageSummary();
      setUsageSummary(usageRes);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setDeletingRunId(null);
    }
  }

  return (
    <MainLayout>
      <div className="mx-auto flex h-full max-w-7xl flex-col gap-5">
        <header className="flex flex-col gap-3 md:flex-row md:items-end md:justify-between">
          <div>
            <div className="mb-2 flex items-center gap-2">
              <Badge variant="outline">
                <CircleDot className="size-3 text-emerald-500" />
                {health ? `Harness ${health.status} v${health.version}` : "Harness offline"}
              </Badge>
            </div>
            <h1 className="text-3xl font-semibold tracking-tight">Project Builds</h1>
            <p className="mt-1 max-w-2xl text-sm text-muted-foreground">
              Describe a project and follow the agents as they plan, implement, and verify it.
            </p>
          </div>
          <Button variant="outline" onClick={refresh} disabled={loading || creating}>
            <RefreshCcw className="size-4" />
            Refresh
          </Button>
        </header>

        {error && (
          <Card className="border-destructive/40 bg-destructive/5 p-4 text-sm text-destructive">
            {error}
          </Card>
        )}

        <section className="grid gap-4 lg:grid-cols-[minmax(320px,420px)_1fr]">
          <Card className="p-4">
            <form onSubmit={handleSubmit} className="flex h-full flex-col gap-4">
              <div className="flex items-center gap-2">
                <Sparkles className="size-5 text-primary" />
                <h2 className="font-semibold">Project Brief</h2>
              </div>
              <textarea
                value={request}
                onChange={(event) => setRequest(event.target.value)}
                className="min-h-32 resize-none rounded-md border border-input bg-background px-3 py-2 text-sm outline-none transition focus-visible:ring-2 focus-visible:ring-ring/40"
                placeholder="Describe the software you want to build..."
              />
              <Button
                type="submit"
                disabled={creating || !request.trim() || health?.provider_configured === false}
                className={`relative w-full overflow-hidden ${creating ? "agent-run-button" : ""}`}
              >
                {creating ? (
                  <LoaderCircle className="size-4 animate-spin" />
                ) : (
                  <Play className="size-4" />
                )}
                <span className="relative z-10">
                  {creating ? stageButtonLabel(currentStage) : "Start Build"}
                </span>
              </Button>
              {health?.provider_configured === false && (
                <p className="text-xs text-muted-foreground">
                  Configure a model provider API key to start new builds. You can still open saved runs.
                </p>
              )}
            </form>
          </Card>

          <div className="grid self-start gap-3 sm:grid-cols-2 xl:grid-cols-6">
            <Metric label="Total Runs" value={counts.total} />
            <Metric label="Complete" value={counts.complete} tone="success" />
            <Metric label="Running" value={counts.running} tone="warning" />
            <Metric label="Blocked" value={counts.blocked} tone="danger" />
            <SpendMetric
              label="Total Spend"
              value={usageSummary?.total.estimated_cost_usd ?? 0}
              detail={`${usageSummary?.total.total_tokens ?? 0} tokens`}
            />
            <SpendMetric
              label="Last Task"
              value={usageSummary?.last_run?.usage?.estimated_cost_usd ?? 0}
              detail={usageSummary?.last_run ? usageSummary.last_run.project_id : "No run"}
            />
          </div>
        </section>

        <section className="min-h-0 flex-1">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="font-semibold">Recent Runs</h2>
            <span className="text-xs text-muted-foreground">{runs.length} recorded</span>
          </div>

          {loading ? (
            <div className="grid gap-3">
              {Array.from({ length: 3 }).map((_, index) => (
                <Card key={index} className="p-4">
                  <Skeleton className="h-5 w-56" />
                  <Skeleton className="mt-3 h-4 w-full" />
                  <Skeleton className="mt-2 h-4 w-2/3" />
                </Card>
              ))}
            </div>
          ) : runs.length === 0 ? (
            <Card className="flex min-h-48 items-center justify-center p-6 text-center">
              <div>
                <p className="font-medium">No runs yet</p>
                <p className="mt-1 text-sm text-muted-foreground">
                  Submit a project brief to start your first build.
                </p>
              </div>
            </Card>
          ) : (
            <div className="grid gap-3">
              {runs.map((run) => (
                <motion.div
                  key={run.run_id}
                  initial={{ opacity: 0, y: 8 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ duration: 0.18 }}
                >
                  <Card className="p-4 transition hover:border-primary/35 hover:bg-card/80 hover:shadow-md">
                    <div className="flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
                      <Link href={`/runs/${run.run_id}`} className="min-w-0 flex-1">
                        <div className="min-w-0">
                          <div className="flex flex-wrap items-center gap-2">
                            {statusIcons[run.status]}
                            <h3 className="truncate font-mono text-base font-semibold">
                              {run.project_id}
                            </h3>
                            <Badge variant="outline">{statusLabels[run.status]}</Badge>
                            {run.status === "running" && (
                              <Badge variant="secondary">{stageBadgeLabel(readRunStage(run))}</Badge>
                            )}
                          </div>
                          <p className="mt-2 line-clamp-2 text-sm text-muted-foreground">
                            {run.request}
                          </p>
                        </div>
                      </Link>
                      <div className="flex shrink-0 items-start justify-between gap-3 md:flex-col md:items-end">
                        <div className="flex flex-col items-start gap-2 text-xs text-muted-foreground md:items-end">
                          <span>{new Date(run.created_at).toLocaleString()}</span>
                          {run.tests_passed !== undefined && (
                            <Badge variant={run.tests_passed ? "secondary" : "destructive"}>
                              Tests {run.tests_passed ? "passed" : "failed"}
                            </Badge>
                          )}
                          {run.usage && (
                            <Badge variant="outline">
                              {formatUsd(run.usage.estimated_cost_usd)} / {run.usage.total_tokens} tokens
                            </Badge>
                          )}
                        </div>
                        <Button
                          type="button"
                          variant="ghost"
                          size="sm"
                          className="text-destructive hover:text-destructive"
                          disabled={deletingRunId === run.run_id || run.status === "running" || creating}
                          onClick={() => void handleDeleteRun(run)}
                          title="Delete run"
                        >
                          <Trash2 className="size-4" />
                          {deletingRunId === run.run_id ? "Deleting" : "Delete"}
                        </Button>
                      </div>
                    </div>
                  </Card>
                </motion.div>
              ))}
            </div>
          )}
        </section>
      </div>
    </MainLayout>
  );
}

function firstRequestForBackendSession(sessionId: string): string {
  if (typeof window === "undefined") return "";
  const key = `${welcomeRequestStoragePrefix}${sessionId}`;
  if (window.localStorage.getItem(key)) return "";
  window.localStorage.setItem(key, "shown");
  return sampleRequest;
}

function readRunStage(run: Run): string | null {
  const stageLabel = run.metadata?.stage_label;
  if (typeof stageLabel === "string" && stageLabel.trim()) return stageLabel;
  const stage = run.metadata?.stage;
  if (typeof stage === "string" && stage.trim()) return stage;
  return null;
}

function stageButtonLabel(stage: string | null): string {
  const normalized = normalizeStage(stage);
  if (normalized === "planning" || normalized === "building" || normalized === "testing") {
    return `${normalized}...`;
  }
  if (normalized === "complete" || normalized === "blocked" || normalized === "failed") {
    return normalized;
  }
  return "starting...";
}

function stageBadgeLabel(stage: string | null): string {
  const normalized = normalizeStage(stage);
  if (normalized === "planning" || normalized === "building" || normalized === "testing") {
    return normalized;
  }
  return "starting";
}

function normalizeStage(stage: string | null): string {
  return stage?.trim().toLowerCase() || "starting";
}

function delay(ms: number): Promise<void> {
  return new Promise((resolve) => window.setTimeout(resolve, ms));
}

function Metric({
  label,
  value,
  tone = "default",
}: {
  label: string;
  value: number;
  tone?: "default" | "success" | "warning" | "danger";
}) {
  const toneClass = {
    default: "text-foreground",
    success: "text-emerald-600 dark:text-emerald-400",
    warning: "text-amber-600 dark:text-amber-400",
    danger: "text-rose-600 dark:text-rose-400",
  }[tone];

  return (
    <Card className="p-4">
      <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">{label}</p>
      <p className={`mt-2 text-3xl font-semibold ${toneClass}`}>{value}</p>
    </Card>
  );
}

function SpendMetric({ label, value, detail }: { label: string; value: number; detail: string }) {
  return (
    <Card className="p-4">
      <div className="flex items-center gap-2">
        <DollarSign className="size-4 text-emerald-600 dark:text-emerald-400" />
        <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">{label}</p>
      </div>
      <p className="mt-2 text-3xl font-semibold text-emerald-600 dark:text-emerald-400">
        {formatUsd(value)}
      </p>
      <p className="mt-1 truncate text-xs text-muted-foreground">{detail}</p>
    </Card>
  );
}

function formatUsd(value: number): string {
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    minimumFractionDigits: value > 0 && value < 0.01 ? 4 : 2,
    maximumFractionDigits: value > 0 && value < 0.01 ? 6 : 2,
  }).format(Number.isFinite(value) ? value : 0);
}
