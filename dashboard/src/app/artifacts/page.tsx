"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { motion } from "framer-motion";
import {
  Check,
  ChevronRight,
  FileCode2,
  FileText,
  FolderOpen,
  RefreshCcw,
  Search,
} from "lucide-react";

import { MainLayout } from "@/components/layout/main";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import {
  fetchRunArtifactContent,
  fetchRunArtifacts,
  fetchRuns,
} from "@/lib/api";
import { Run, RunArtifact } from "@/lib/types";

export default function ArtifactsPage() {
  const [runs, setRuns] = useState<Run[]>([]);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [artifacts, setArtifacts] = useState<RunArtifact[]>([]);
  const [selectedArtifactId, setSelectedArtifactId] = useState<string | null>(null);
  const [artifactContent, setArtifactContent] = useState("");
  const [loadingRuns, setLoadingRuns] = useState(true);
  const [loadedRunId, setLoadedRunId] = useState<string | null>(null);
  const [loadedArtifactKey, setLoadedArtifactKey] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const selectedRun = useMemo(
    () => runs.find((run) => run.run_id === selectedRunId) ?? null,
    [runs, selectedRunId],
  );
  const selectedArtifact = useMemo(
    () => artifacts.find((artifact) => artifact.artifact_id === selectedArtifactId) ?? null,
    [artifacts, selectedArtifactId],
  );

  const loadingArtifacts = Boolean(selectedRunId && loadedRunId !== selectedRunId);
  const loadingContent = Boolean(
    selectedArtifactId && loadedArtifactKey !== `${selectedRunId}/${selectedArtifactId}`,
  );

  const loadRuns = useCallback(async () => {
    try {
      const nextRuns = await fetchRuns();
      setRuns(nextRuns);
      setSelectedRunId((current) =>
        nextRuns.some((run) => run.run_id === current) ? current : nextRuns[0]?.run_id ?? null,
      );
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setLoadingRuns(false);
    }
  }, []);

  useEffect(() => {
    const pending = window.setTimeout(() => void loadRuns(), 0);
    return () => window.clearTimeout(pending);
  }, [loadRuns]);

  useEffect(() => {
    if (!selectedRunId) return;
    const runId = selectedRunId;
    let active = true;

    async function loadArtifacts() {
      try {
        const nextArtifacts = await fetchRunArtifacts(runId);
        if (!active) return;
        setArtifacts(nextArtifacts);
        const productArtifact =
          nextArtifacts.find((artifact) => artifact.kind === "generated_product") ??
          nextArtifacts.find((artifact) => artifact.path === "release/ceo_status.md") ??
          nextArtifacts[0] ??
          null;
        setSelectedArtifactId(productArtifact?.artifact_id ?? null);
      } catch (err) {
        if (active) {
          setArtifacts([]);
          setSelectedArtifactId(null);
          setError((err as Error).message);
        }
      } finally {
        if (active) setLoadedRunId(runId);
      }
    }

    void loadArtifacts();
    return () => { active = false; };
  }, [selectedRunId]);

  useEffect(() => {
    if (!selectedRunId || !selectedArtifactId) return;
    if (loadedRunId !== selectedRunId) return;
    const runId = selectedRunId;
    const artifactId = selectedArtifactId;
    let active = true;

    async function loadContent() {
      try {
        const content = await fetchRunArtifactContent(runId, artifactId);
        if (active) setArtifactContent(content);
      } catch (err) {
        if (active) {
          setArtifactContent("");
          setError((err as Error).message);
        }
      } finally {
        if (active) setLoadedArtifactKey(`${runId}/${artifactId}`);
      }
    }

    void loadContent();
    return () => { active = false; };
  }, [selectedRunId, selectedArtifactId, loadedRunId]);

  return (
    <MainLayout>
      <div className="mx-auto flex h-full max-w-7xl flex-col gap-4">
        <header className="flex flex-col gap-3 md:flex-row md:items-end md:justify-between">
          <div>
            <div className="mb-2 flex items-center gap-2">
              <FolderOpen className="size-5 text-primary" />
              <Badge variant="secondary">{runs.length} runs</Badge>
            </div>
            <h1 className="text-3xl font-semibold tracking-tight">Artifacts</h1>
            <p className="mt-1 max-w-2xl text-sm text-muted-foreground">
              Browse project files, release reports, traces, and handoffs by run.
            </p>
          </div>
          <Button variant="outline" onClick={() => void loadRuns()} disabled={loadingRuns}>
            <RefreshCcw className="size-4" />
            Refresh
          </Button>
        </header>

        {error && (
          <Card className="border-destructive/40 bg-destructive/5 p-4 text-sm text-destructive">
            {error}
          </Card>
        )}

        <section className="grid min-h-0 flex-1 gap-4 lg:grid-cols-[320px_minmax(0,1fr)]">
          <div className="min-h-0 space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="font-semibold">Runs</h2>
              <span className="text-xs text-muted-foreground">{runs.length} available</span>
            </div>
            {loadingRuns ? (
              <Card className="p-4">
                <Skeleton className="h-5 w-44" />
                <Skeleton className="mt-3 h-4 w-full" />
                <Skeleton className="mt-2 h-4 w-2/3" />
              </Card>
            ) : runs.length === 0 ? (
              <Card className="p-5 text-sm text-muted-foreground">
                Start an extension build from the Runs page to create artifacts.
              </Card>
            ) : (
              <div className="grid max-h-[calc(100vh-14rem)] gap-2 overflow-auto pr-1">
                {runs.map((run) => (
                  <button
                    key={run.run_id}
                    type="button"
                    onClick={() => setSelectedRunId(run.run_id)}
                    className={`rounded-md border p-3 text-left transition hover:border-primary/45 hover:bg-card ${
                      selectedRunId === run.run_id ? "border-primary bg-card shadow-sm" : "bg-background"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate font-mono text-sm font-medium">{run.project_id}</span>
                      {selectedRunId === run.run_id && <Check className="size-4 text-primary" />}
                    </div>
                    <p className="mt-2 line-clamp-2 text-xs text-muted-foreground">{run.request}</p>
                    <Badge variant="outline" className="mt-3 text-xs">
                      {run.status}
                    </Badge>
                  </button>
                ))}
              </div>
            )}
          </div>

          <div className="grid min-h-0 gap-4 xl:grid-cols-[360px_minmax(0,1fr)]">
            <div className="min-h-0 space-y-3">
              <div className="flex items-center justify-between">
                <h2 className="font-semibold">Files</h2>
                {selectedRun && (
                  <Button variant="ghost" size="sm" asChild>
                    <Link href={`/runs/${selectedRun.run_id}`}>
                      Run detail
                      <ChevronRight className="size-4" />
                    </Link>
                  </Button>
                )}
              </div>
              {loadingArtifacts ? (
                <Card className="p-4">
                  <Skeleton className="h-5 w-48" />
                  <Skeleton className="mt-3 h-4 w-full" />
                  <Skeleton className="mt-2 h-4 w-4/5" />
                </Card>
              ) : artifacts.length === 0 ? (
                <Card className="flex min-h-48 items-center justify-center p-6 text-center">
                  <div>
                    <Search className="mx-auto size-6 text-muted-foreground" />
                    <p className="mt-2 text-sm text-muted-foreground">
                      {selectedRun ? "No artifacts recorded for this run." : "Select a run."}
                    </p>
                  </div>
                </Card>
              ) : (
                <div className="grid max-h-[calc(100vh-14rem)] gap-2 overflow-auto pr-1">
                  {artifacts.map((artifact) => (
                    <motion.button
                      key={artifact.artifact_id}
                      type="button"
                      layout
                      onClick={() => setSelectedArtifactId(artifact.artifact_id)}
                      className={`rounded-md border p-3 text-left transition hover:border-primary/45 hover:bg-card ${
                        selectedArtifactId === artifact.artifact_id
                          ? "border-primary bg-card shadow-sm"
                          : "bg-background"
                      }`}
                    >
                      <div className="flex items-start gap-2">
                        {artifact.kind === "generated_product" ? (
                          <FileCode2 className="mt-0.5 size-4 text-emerald-600" />
                        ) : (
                          <FileText className="mt-0.5 size-4 text-primary" />
                        )}
                        <div className="min-w-0">
                          <p className="truncate font-mono text-sm">{artifact.title || artifact.path}</p>
                          <div className="mt-2 flex flex-wrap gap-2">
                            <Badge variant="outline" className="text-xs">
                              {artifact.kind}
                            </Badge>
                          </div>
                        </div>
                      </div>
                    </motion.button>
                  ))}
                </div>
              )}
            </div>

            <Card className="min-h-0 overflow-hidden">
              <div className="border-b p-4">
                <div className="flex items-center gap-2">
                  {selectedArtifact?.kind === "generated_product" ? (
                    <FileCode2 className="size-4 text-emerald-600" />
                  ) : (
                    <FileText className="size-4 text-primary" />
                  )}
                  <h2 className="truncate font-mono text-sm font-semibold">
                    {selectedArtifact?.path ?? "No artifact selected"}
                  </h2>
                </div>
                {selectedArtifact && (
                  <p className="mt-1 text-xs text-muted-foreground">
                    {selectedArtifact.kind} - {new Date(selectedArtifact.created_at).toLocaleString()}
                  </p>
                )}
              </div>
              <div className="h-[calc(100vh-16rem)] overflow-auto p-4">
                {loadingContent ? (
                  <div className="space-y-2">
                    <Skeleton className="h-4 w-full" />
                    <Skeleton className="h-4 w-11/12" />
                    <Skeleton className="h-4 w-4/5" />
                  </div>
                ) : selectedArtifact ? (
                  <pre className="whitespace-pre-wrap break-words text-sm leading-6">
                    <code>{artifactContent}</code>
                  </pre>
                ) : (
                  <p className="text-sm text-muted-foreground">Select an artifact to preview it.</p>
                )}
              </div>
            </Card>
          </div>
        </section>
      </div>
    </MainLayout>
  );
}
