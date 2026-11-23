"use client";

import { FormEvent, useEffect, useState } from "react";
import { MainLayout } from "@/components/layout/main";
import {
  decideApproval,
  deleteRun,
  downloadRunProduct,
  fetchRun,
  fetchRunArtifactContent,
  fetchRunArtifacts,
  fetchRunApprovals,
  fetchRunConversation,
  fetchRunEvents,
  fetchRunProduct,
  sendRunConversationMessage,
} from "@/lib/api";
import { Run, RunEvent, RunArtifact, Approval, RunProduct, ConversationMessage } from "@/lib/types";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Badge } from "@/components/ui/badge";
import {
  Ban,
  Check,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  CircleDot,
  Clock,
  Download,
  FileCheck,
  FileText,
  MessageSquare,
  Package,
  Puzzle,
  ScrollText,
  Send,
  ShieldCheck,
  Trash2,
} from "lucide-react";
import Link from "next/link";
import { motion } from "framer-motion";
import { Tabs, TabsList, TabsTrigger, TabsContent } from "@/components/ui/tabs";
import { useParams, useRouter } from "next/navigation";

const eventIcons = {
  run_started: <CircleDot className="size-4 text-blue-500" />,
  handoff: <ScrollText className="size-4 text-pink-500" />,
  agents_sdk_started: <CircleDot className="size-4 text-orange-500" />,
  agents_sdk_completed: <Check className="size-4 text-green-500" />,
  implementation_complete: <FileText className="size-4" />,
  tests_completed: <ShieldCheck className="size-4 text-blue-500" />,
  approval_requested: <Clock className="size-4 text-yellow-500" />,
  run_completed: <Check className="size-4 text-green-500" />,
  run_failed: <Ban className="size-4 text-red-500" />,
  agents_sdk_failed: <Ban className="size-4 text-red-500" />,
};

export default function RunDetail() {
  const { runId } = useParams<{ runId: string }>();
  return <RunDetailView key={runId} runId={runId} />;
}

function RunDetailView({ runId }: { runId: string }) {
  const router = useRouter();
  const [run, setRun] = useState<Run | null>(null);
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [artifacts, setArtifacts] = useState<RunArtifact[]>([]);
  const [approvals, setApprovals] = useState<Approval[]>([]);
  const [product, setProduct] = useState<RunProduct | null>(null);
  const [conversation, setConversation] = useState<ConversationMessage[]>([]);
  const [followUpMessage, setFollowUpMessage] = useState("");
  const [expandedArtifact, setExpandedArtifact] = useState<string | null>(null);
  const [artifactContent, setArtifactContent] = useState<Record<string, string>>({});
  const [expandedEvent, setExpandedEvent] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [deleting, setDeleting] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [showInstallTip, setShowInstallTip] = useState(false);
  const [sendingFollowUp, setSendingFollowUp] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const chromeExtension = Boolean(product?.manifest.manifest_version);
  const latestStage = events.findLast((event) => event.type === "stage_changed")?.data.stage;

  useEffect(() => {
    let active = true;
    let unsubscribe: (() => void) | undefined;

    async function load() {
      try {
        const runRes = await fetchRun(runId);
        if (!runRes) {
          throw new Error("Run not found");
        }
        const [artifactsRes, approvalsRes, productRes, conversationRes] = await Promise.all([
          fetchRunArtifacts(runId),
          fetchRunApprovals(runId),
          fetchRunProduct(runId),
          fetchRunConversation(runId),
        ]);
        if (!active) return;
        setRun(runRes);
        setArtifacts(artifactsRes);
        setApprovals(approvalsRes);
        setProduct(productRes);
        setConversation(conversationRes);
        return runRes.status;
      } catch (err) {
        if (active) setError((err as Error).message);
      } finally {
        if (active) setLoading(false);
      }
    }

    void load().then((status) => {
      if (!active || !status) return;
      unsubscribe = fetchRunEvents(
        runId,
        (event) => setEvents((previous) => [...previous, event]),
        (err) => setError(err.message),
        () => { if (status === "running") void load(); },
      );
    });

    return () => {
      active = false;
      unsubscribe?.();
    };
  }, [runId]);

  const toggleArtifact = async (artifactId: string) => {
    setExpandedArtifact(expandedArtifact === artifactId ? null : artifactId);
    if (expandedArtifact !== artifactId && artifactContent[artifactId] === undefined) {
      try {
        const content = await fetchRunArtifactContent(runId, artifactId);
        setArtifactContent((current) => ({ ...current, [artifactId]: content }));
      } catch (err) {
        setArtifactContent((current) => ({
          ...current,
          [artifactId]: `Failed to load artifact: ${(err as Error).message}`,
        }));
      }
    }
  };

  const toggleEvent = (eventId: string) => {
    setExpandedEvent(expandedEvent === eventId ? null : eventId);
  };

  const handleApprove = async (approval: Approval) => {
    if (
      !window.confirm(
        `Approve guarded action ${approval.approval_id}? This may allow the requested workspace-scoped side effect.\n\n${approval.reason}`,
      )
    ) {
      return;
    }
    setError(null);
    try {
      await decideApproval(runId, approval.approval_id, true);
      setApprovals((prev) =>
        prev.map((a) =>
          a.approval_id === approval.approval_id ? { ...a, status: "approved" } : a,
        ),
      );
    } catch (err) {
      setError((err as Error).message);
    }
  };

  const handleReject = async (approval: Approval) => {
    if (
      !window.confirm(
        `Reject guarded action ${approval.approval_id}?\n\n${approval.reason}`,
      )
    ) {
      return;
    }
    setError(null);
    try {
      await decideApproval(runId, approval.approval_id, false);
      setApprovals((prev) =>
        prev.map((a) =>
          a.approval_id === approval.approval_id ? { ...a, status: "rejected" } : a,
        ),
      );
    } catch (err) {
      setError((err as Error).message);
    }
  };

  const handleDeleteRun = async () => {
    if (!run) return;
    if (
      !window.confirm(
        `Delete ${run.project_id}? This removes the run record and generated project workspace.`,
      )
    ) {
      return;
    }
    setDeleting(true);
    setError(null);
    try {
      await deleteRun(run.run_id);
      router.push("/");
      router.refresh();
    } catch (err) {
      setError((err as Error).message);
      setDeleting(false);
    }
  };

  const handleDownloadProduct = async () => {
    if (!product) return;
    setDownloading(true);
    setError(null);
    try {
      await downloadRunProduct(runId, product.download_filename);
      setShowInstallTip(chromeExtension);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setDownloading(false);
    }
  };

  const handleSendFollowUp = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const trimmed = followUpMessage.trim();
    if (!trimmed) return;
    setSendingFollowUp(true);
    setError(null);
    try {
      const nextRun = await sendRunConversationMessage(runId, trimmed);
      setFollowUpMessage("");
      router.push(`/runs/${nextRun.run_id}`);
      router.refresh();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSendingFollowUp(false);
    }
  };

  if (error && !run) {
    return (
      <MainLayout>
        <div className="flex min-h-[60vh] items-center justify-center">
          <Card className="p-6 max-w-md text-center">
            <h1 className="text-lg font-bold">Error</h1>
            <p className="text-destructive mt-2">{error}</p>
          </Card>
        </div>
      </MainLayout>
    );
  }

  return (
    <MainLayout>
      <div className="mx-auto flex h-full max-w-7xl flex-col gap-4">
        <div className="flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
          <div>
            <Button variant="ghost" size="sm" className="mb-2" asChild>
              <Link href="/">
                <ChevronLeft className="size-4" />
                Back
              </Link>
            </Button>
            <h1 className="break-all text-2xl font-semibold">
              {run ? product?.name || run.project_id : <Skeleton className="inline-block h-7 w-48" />}
            </h1>
            <p className="mt-1 text-sm text-muted-foreground">
              Project files, verification results, and agent activity.
            </p>
          </div>
          {run && (
            <div className="flex items-center gap-2">
              <Badge variant="outline">
                {run.status === "running" && typeof latestStage === "string" ? latestStage : run.status}
              </Badge>
              {product && (
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={downloading}
                  onClick={() => void handleDownloadProduct()}
                >
                  <Download className="size-4" />
                  {downloading ? "Downloading" : "Download ZIP"}
                </Button>
              )}
              <Button
                type="button"
                variant="destructive"
                size="sm"
                disabled={deleting || run.status === "running"}
                onClick={() => void handleDeleteRun()}
              >
                <Trash2 className="size-4" />
                {deleting ? "Deleting" : "Delete"}
              </Button>
            </div>
          )}
        </div>

        {error && (
          <Card role="alert" className="border-destructive/40 p-4 text-sm text-destructive">
            {error}
          </Card>
        )}

        {loading ? (
          <div className="space-y-4">
            <Card className="p-4">
              <Skeleton className="h-5 w-48" />
              <Skeleton className="h-4 w-full mt-2" />
              <Skeleton className="h-4 w-3/4 mt-1" />
            </Card>
            <Card className="p-4">
              <Skeleton className="h-5 w-48" />
              <div className="space-y-2 mt-2">
                {Array.from({ length: 3 }).map((_, i) => (
                  <Skeleton key={i} className="h-4 w-full" />
                ))}
              </div>
            </Card>
          </div>
        ) : (
          <Tabs defaultValue="overview" className="flex-1 flex flex-col">
            <TabsList className="overflow-x-auto">
              <TabsTrigger value="overview">Overview</TabsTrigger>
              <TabsTrigger value="product">
                Product <Puzzle className="ml-1 size-3" />
              </TabsTrigger>
              <TabsTrigger value="artifacts">Artifacts</TabsTrigger>
              <TabsTrigger value="events">Events</TabsTrigger>
              <TabsTrigger value="approvals">Approvals</TabsTrigger>
              <TabsTrigger value="workflow">
                Workflow <FileCheck className="ml-1 size-3" />
              </TabsTrigger>
            </TabsList>

            <TabsContent value="overview" className="mt-4 flex-1">
              <div className="space-y-4">
                <Card className="p-4">
                  <h2 className="font-bold text-lg">Request</h2>
                  <p className="text-muted-foreground mt-1">{run?.request}</p>
                </Card>

                {product && (
                  <Card className="p-4">
                    <div className="flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
                      <div>
                        <h2 className="flex items-center gap-2 text-lg font-bold">
                          <Package className="size-5 text-primary" />
                          Generated Project
                        </h2>
                        <p className="mt-1 text-sm text-muted-foreground">
                          {product.name}{product.version ? ` v${product.version}` : ""}
                          {` · ${product.product_root ?? product.extension_root}`}
                        </p>
                      </div>
                      <Button
                        type="button"
                        disabled={downloading}
                        onClick={() => void handleDownloadProduct()}
                      >
                        <Download className="size-4" />
                        {downloading ? "Downloading" : "Download ZIP"}
                      </Button>
                    </div>
                    <div className="mt-3 flex flex-wrap gap-2">
                      <Badge variant="outline">{product.files.length} product files</Badge>
                      {chromeExtension && (
                        <Badge variant="outline">Manifest V{String(product.manifest.manifest_version)}</Badge>
                      )}
                      {product.preview.available && (
                        <Badge variant="secondary">Browser preview available</Badge>
                      )}
                    </div>
                  </Card>
                )}

                <Card className="p-4">
                  <h2 className="font-bold text-lg flex items-center gap-2">
                    Status
                    <div
                      className={`h-2.5 w-2.5 rounded-full ${
                        run?.status === "complete"
                          ? "bg-green-500"
                          : run?.status === "blocked" || run?.status === "failed"
                          ? "bg-red-500"
                          : "bg-yellow-500"
                      }`}
                    />
                    {run?.status}
                  </h2>
                  <div className="mt-2 flex flex-wrap gap-2">
                    {run?.tests_passed !== undefined ? (
                      <Badge variant="outline">
                        <ShieldCheck className="mr-1 size-3" />
                        Tests {run.tests_passed ? "passed" : "failed"}
                      </Badge>
                    ) : (
                      <Badge variant="outline">
                        <ShieldCheck className="mr-1 size-3" /> Test report in artifacts
                      </Badge>
                    )}
                    {run?.final_report && (
                      <Badge variant="outline">
                        <FileText className="size-3" /> Final report recorded
                      </Badge>
                    )}
                  </div>
                </Card>
              </div>
            </TabsContent>

            <TabsContent value="product" className="mt-4 flex-1">
              {product ? (
                <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
                  <Card className="overflow-hidden">
                    <div className="flex items-center justify-between gap-3 border-b p-4">
                      <div className="min-w-0">
                        <h2 className="flex items-center gap-2 font-bold">
                          <Puzzle className="size-5 text-primary" />
                          Project Preview
                        </h2>
                        <p className="mt-1 truncate text-xs text-muted-foreground">
                          {product.preview.path ?? "No standalone HTML entry point"}
                        </p>
                      </div>
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        disabled={downloading}
                        onClick={() => void handleDownloadProduct()}
                      >
                        <Download className="size-4" />
                        Download ZIP
                      </Button>
                    </div>
                    {product.preview.html ? (
                      <div className="bg-muted p-4">
                        <div className={`mx-auto h-[520px] overflow-hidden rounded-md border bg-background ${chromeExtension ? "max-w-md" : ""}`}>
                          <iframe
                            title={`${product.name} preview`}
                            srcDoc={product.preview.html}
                            sandbox="allow-scripts"
                            className="h-full w-full bg-white"
                          />
                        </div>
                      </div>
                    ) : (
                      <div className="flex min-h-80 items-center justify-center p-6 text-center text-sm text-muted-foreground">
                        Download the project and follow its README to run it locally.
                      </div>
                    )}
                  </Card>

                  <div className="grid content-start gap-4">
                    {chromeExtension && <Card className="p-4">
                      <h2 className="font-bold">Manifest</h2>
                      <div className="mt-3 flex flex-wrap gap-2">
                        <Badge variant="outline">
                          MV{String(product.manifest.manifest_version ?? "unknown")}
                        </Badge>
                        {Array.isArray(product.manifest.permissions) && (
                          <Badge variant="outline">
                            {product.manifest.permissions.length} permissions
                          </Badge>
                        )}
                        {Array.isArray(product.manifest.host_permissions) && (
                          <Badge variant="outline">
                            {product.manifest.host_permissions.length} host permissions
                          </Badge>
                        )}
                      </div>
                      <pre className="mt-3 max-h-72 overflow-auto rounded-md bg-muted p-3 text-xs">
                        <code>{JSON.stringify(product.manifest, null, 2)}</code>
                      </pre>
                    </Card>}
                    <Card className="p-4">
                      <h2 className="font-bold">Project Package</h2>
                      <p className="mt-1 text-sm text-muted-foreground">
                        {product.files.length} files. Extract the ZIP and follow the project README.
                      </p>
                      <Button
                        type="button"
                        className="mt-4 w-full"
                        disabled={downloading}
                        onClick={() => void handleDownloadProduct()}
                      >
                        <Download className="size-4" />
                        {downloading ? "Downloading" : "Download ZIP"}
                      </Button>
                    </Card>
                    <Card className="p-4">
                      <h2 className="flex items-center gap-2 font-bold">
                        <MessageSquare className="size-5 text-primary" />
                        Group Chat
                      </h2>
                      <div className="mt-3 max-h-96 space-y-3 overflow-auto pr-1">
                        {conversation.length === 0 ? (
                          <p className="text-sm text-muted-foreground">
                            No group-chat messages have been recorded for this run.
                          </p>
                        ) : (
                          conversation.map((message) => (
                            <div
                              key={message.message_id}
                              className={`rounded-md border p-3 ${
                                message.sender === "user" ? "bg-primary/5" : "bg-background"
                              }`}
                            >
                              <div className="flex items-center justify-between gap-2">
                                <span className="truncate text-sm font-semibold">{message.role}</span>
                                <span className="shrink-0 text-xs text-muted-foreground">
                                  {new Date(message.ts).toLocaleTimeString()}
                                </span>
                              </div>
                              <p className="mt-2 whitespace-pre-wrap text-sm text-muted-foreground">
                                {message.content}
                              </p>
                            </div>
                          ))
                        )}
                      </div>
                      <form onSubmit={handleSendFollowUp} className="mt-4 space-y-2">
                        <textarea
                          value={followUpMessage}
                          onChange={(event) => setFollowUpMessage(event.target.value)}
                          className="min-h-24 w-full resize-none rounded-md border border-input bg-background px-3 py-2 text-sm outline-none transition focus-visible:ring-2 focus-visible:ring-ring/40"
                          placeholder="Add a new requirement or suggest a product change..."
                        />
                        <Button
                          type="submit"
                          className="w-full"
                          disabled={sendingFollowUp || !followUpMessage.trim()}
                        >
                          <Send className="size-4" />
                          {sendingFollowUp ? "Starting Revision" : "Send Change Request"}
                        </Button>
                      </form>
                    </Card>
                  </div>
                </div>
              ) : (
                <Card className="flex min-h-80 items-center justify-center p-6 text-center">
                  <div>
                    <Puzzle className="mx-auto size-8 text-muted-foreground" />
                    <p className="mt-3 font-medium">No project files yet</p>
                    <p className="mt-1 text-sm text-muted-foreground">
                      Check the run events for build progress.
                    </p>
                  </div>
                </Card>
              )}
            </TabsContent>

            <TabsContent value="artifacts" className="mt-4 flex-1">
              <div className="space-y-3">
                {artifacts.length === 0 ? (
                  <Card className="p-4 text-center">
                    <p className="text-muted-foreground">No artifacts.</p>
                  </Card>
                ) : (
                  artifacts.map((artifact) => (
                    <motion.div key={artifact.artifact_id} layout>
                      <Card className="p-4 hover:bg-accent/50 transition-colors">
                        <div className="flex justify-between items-start">
                          <div>
                            <div className="flex items-center gap-2">
                              <FileText className="size-4" />
                              <span className="font-mono">{artifact.title || artifact.path}</span>
                              <Badge variant="outline" className="text-xs">
                                {artifact.kind}
                              </Badge>
                            </div>
                            <p className="text-sm text-muted-foreground mt-1">
                              {new Date(artifact.created_at).toLocaleString()}
                            </p>
                          </div>
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => void toggleArtifact(artifact.artifact_id)}
                            aria-expanded={expandedArtifact === artifact.artifact_id}
                          >
                            {expandedArtifact === artifact.artifact_id ? (
                              <ChevronDown className="size-4" />
                            ) : (
                              <ChevronRight className="size-4" />
                            )}
                          </Button>
                        </div>
                        {expandedArtifact === artifact.artifact_id && (
                          <div className="mt-3">
                            <pre className="max-h-96 overflow-auto rounded-md bg-muted p-3 text-sm">
                              <code>{artifactContent[artifact.artifact_id] ?? "Loading content..."}</code>
                            </pre>
                          </div>
                        )}
                      </Card>
                    </motion.div>
                  ))
                )}
              </div>
            </TabsContent>

            <TabsContent value="events" className="mt-4 flex-1">
              <div className="space-y-3">
                {events.length === 0 ? (
                  <Card className="p-4 text-center">
                    <p className="text-muted-foreground">No events.</p>
                  </Card>
                ) : (
                  events.map((event) => (
                    <motion.div key={event.event_id} layout>
                      <Card className="p-4 hover:bg-accent/50 transition-colors">
                        <div className="flex justify-between items-start">
                          <div>
                            <div className="flex items-center gap-2">
                              {eventIcons[event.type as keyof typeof eventIcons] || <CircleDot className="size-4" />}
                              <span className="font-mono">{event.type}</span>
                              <Badge variant="outline" className="text-xs">
                                {new Date(event.ts).toLocaleTimeString()}
                              </Badge>
                            </div>
                            <p className="mt-1 max-w-3xl truncate text-sm text-muted-foreground">
                              {JSON.stringify(event.data)}
                            </p>
                          </div>
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => toggleEvent(event.event_id)}
                            aria-expanded={expandedEvent === event.event_id}
                          >
                            {expandedEvent === event.event_id ? (
                              <ChevronDown className="size-4" />
                            ) : (
                              <ChevronRight className="size-4" />
                            )}
                          </Button>
                        </div>
                        {expandedEvent === event.event_id && (
                          <div className="mt-3">
                            <pre className="max-h-48 overflow-auto rounded-md bg-muted p-3 text-sm">
                              <code>{JSON.stringify(event.data, null, 2)}</code>
                            </pre>
                          </div>
                        )}
                      </Card>
                    </motion.div>
                  ))
                )}
              </div>
            </TabsContent>

            <TabsContent value="approvals" className="mt-4 flex-1">
              <div className="space-y-3">
                {approvals.length === 0 ? (
                  <Card className="p-4 text-center">
                    <p className="text-muted-foreground">No approvals.</p>
                  </Card>
                ) : (
                  approvals.map((approval) => (
                    <Card key={approval.approval_id} className="p-4">
                      <div className="flex justify-between items-start">
                        <div>
                          <div className="flex items-center gap-2">
                            <Clock className="size-4" />
                            <span className="font-mono">{approval.requested_by}</span>
                            <Badge
                              variant={approval.status === "approved" ? "default" : approval.status === "rejected" ? "destructive" : "outline"}
                              className="text-xs"
                            >
                              {approval.status}
                            </Badge>
                          </div>
                          <p className="text-sm text-muted-foreground mt-1">
                            {approval.reason}
                          </p>
                        </div>
                        <div className="flex gap-2">
                          {approval.status === "pending" && (
                            <>
                              <Button
                                size="sm"
                                variant="outline"
                                onClick={() => void handleApprove(approval)}
                              >
                                Approve
                              </Button>
                              <Button
                                size="sm"
                                variant="destructive"
                                onClick={() => void handleReject(approval)}
                              >
                                Reject
                              </Button>
                            </>
                          )}
                        </div>
                      </div>
                    </Card>
                  ))
                )}
              </div>
            </TabsContent>

            <TabsContent value="workflow" className="mt-4 flex-1">
              <Card className="p-4">
                <div className="flex items-center gap-2 mb-2">
                  <FileCheck className="size-4" />
                  <h2 className="font-bold text-lg">Workflow Graph</h2>
                </div>
                <p className="text-sm text-muted-foreground">
                  Rendering the Mermaid-based workflow is not yet implemented.
                </p>
              </Card>
            </TabsContent>
          </Tabs>
        )}
      </div>
      {showInstallTip && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-background/80 p-4 backdrop-blur-sm">
          <Card className="w-full max-w-md p-5 shadow-lg">
            <div className="flex items-start justify-between gap-4">
              <div>
                <h2 className="text-lg font-semibold">Install the downloaded extension</h2>
                <p className="mt-1 text-sm text-muted-foreground">
                  Unzip the plugin package, then load the folder in Chrome.
                </p>
              </div>
              <Badge variant="outline">Manual install</Badge>
            </div>
            <ol className="mt-4 space-y-2 text-sm text-muted-foreground">
              <li>
                <span className="font-medium text-foreground">1.</span> Unzip the downloaded plugin
                zip file.
              </li>
              <li>
                <span className="font-medium text-foreground">2.</span> Open{" "}
                <code className="rounded bg-muted px-1.5 py-0.5 text-foreground">
                  chrome://extensions
                </code>
                .
              </li>
              <li>
                <span className="font-medium text-foreground">3.</span> Enable Developer mode.
              </li>
              <li>
                <span className="font-medium text-foreground">4.</span> Click Load unpacked and
                select the unzipped extension folder.
              </li>
            </ol>
            <div className="mt-5 flex justify-end">
              <Button type="button" onClick={() => setShowInstallTip(false)}>
                Got it
              </Button>
            </div>
          </Card>
        </div>
      )}
    </MainLayout>
  );
}
