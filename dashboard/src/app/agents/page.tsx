"use client";

import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import { motion } from "framer-motion";
import {
  Asterisk,
  Bot,
  Brain,
  Check,
  Cpu,
  FileCode,
  FileText,
  Plus,
  RefreshCcw,
  Save,
  ScrollText,
  Shield,
  Wrench,
} from "lucide-react";

import { MainLayout } from "@/components/layout/main";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { fetchAgentToolOptions, fetchAgents, updateAgentTools } from "@/lib/api";
import { Agent } from "@/lib/types";

const roleIcons = {
  ceo_interface: <Cpu className="size-5 text-yellow-600" />,
  cto: <Brain className="size-5 text-blue-700" />,
  chief_architect: <Asterisk className="size-5 text-purple-600" />,
  delivery_manager: <Brain className="size-5 text-blue-600" />,
  research_engineer: <ScrollText className="size-5 text-green-600" />,
  product_designer: <FileText className="size-5 text-pink-600" />,
  ui_designer: <FileText className="size-5 text-cyan-600" />,
  frontend_engineer: <FileCode className="size-5 text-orange-600" />,
  backend_engineer: <FileCode className="size-5 text-indigo-600" />,
  data_integration_engineer: <FileCode className="size-5 text-teal-600" />,
  qa_verification: <Shield className="size-5 text-blue-500" />,
  security_safety: <Shield className="size-5 text-red-500" />,
  evaluator: <Shield className="size-5 text-violet-500" />,
  llm_resource_manager: <Bot className="size-5 text-gray-500" />,
  cio: <Cpu className="size-5 text-emerald-600" />,
  internal_improvement: <Bot className="size-5 text-cyan-500" />,
};

const roleLabels: Record<string, string> = {
  ceo_interface: "User Intake",
  cto: "Technical Direction",
  cio: "Operations Review",
};

export default function AgentsPage() {
  const [agents, setAgents] = useState<Agent[]>([]);
  const [toolOptions, setToolOptions] = useState<string[]>([]);
  const [selectedAgentName, setSelectedAgentName] = useState<string | null>(null);
  const [draftTools, setDraftTools] = useState<string[]>([]);
  const [customTool, setCustomTool] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const selectedAgent = useMemo(
    () => agents.find((agent) => agent.name === selectedAgentName) ?? null,
    [agents, selectedAgentName],
  );
  const hasChanges = selectedAgent
    ? draftTools.join("\n") !== selectedAgent.tools.join("\n")
    : false;

  const load = useCallback(async (selection: string | null = null) => {
    try {
      const [agentsRes, toolsRes] = await Promise.all([fetchAgents(), fetchAgentToolOptions()]);
      setAgents(agentsRes);
      setToolOptions(toolsRes);
      const nextAgent = agentsRes.find((agent) => agent.name === selection) ?? agentsRes[0];
      setSelectedAgentName(nextAgent?.name ?? null);
      setDraftTools(nextAgent?.tools ?? []);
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
    setMessage(null);
    void load(selectedAgentName);
  }

  function selectAgent(agent: Agent) {
    setSelectedAgentName(agent.name);
    setDraftTools(agent.tools);
    setCustomTool("");
    setMessage(null);
    setError(null);
  }

  function toggleTool(tool: string) {
    setDraftTools((current) =>
      current.includes(tool)
        ? current.filter((item) => item !== tool)
        : [...current, tool],
    );
  }

  function addCustomTool(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const tool = customTool.trim();
    if (!tool) return;
    setDraftTools((current) => (current.includes(tool) ? current : [...current, tool]));
    setToolOptions((current) => (current.includes(tool) ? current : [...current, tool].sort()));
    setCustomTool("");
  }

  async function saveTools() {
    if (!selectedAgent) return;
    setSaving(true);
    setError(null);
    setMessage(null);
    try {
      const updated = await updateAgentTools(selectedAgent.name, draftTools);
      setAgents((current) =>
        current.map((agent) => (agent.name === updated.name ? updated : agent)),
      );
      setDraftTools(updated.tools);
      setToolOptions((current) => Array.from(new Set([...current, ...updated.tools])).sort());
      setMessage("Saved");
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
              <Bot className="size-5 text-primary" />
              <Badge variant="secondary">{agents.length} agents</Badge>
              <Badge variant="outline">{toolOptions.length} tools</Badge>
            </div>
            <h1 className="text-3xl font-semibold tracking-tight">Agents</h1>
          </div>
          <Button variant="outline" onClick={refresh} disabled={loading || saving}>
            <RefreshCcw className="size-4" />
            Refresh
          </Button>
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
          <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-3">
            {Array.from({ length: 6 }).map((_, index) => (
              <Card key={index} className="p-4">
                <Skeleton className="h-5 w-40" />
                <Skeleton className="mt-3 h-4 w-full" />
                <Skeleton className="mt-2 h-4 w-2/3" />
              </Card>
            ))}
          </div>
        ) : (
          <section className="grid min-h-0 flex-1 gap-4 lg:grid-cols-[minmax(320px,1fr)_420px]">
            <div className="grid content-start gap-3 md:grid-cols-2 xl:grid-cols-3">
              {agents.map((agent) => (
                <motion.button
                  key={agent.name}
                  type="button"
                  layout
                  initial={{ opacity: 0, y: 10 }}
                  animate={{ opacity: 1, y: 0 }}
                  onClick={() => selectAgent(agent)}
                  className={`rounded-lg border p-4 text-left shadow-sm transition hover:border-primary/40 hover:bg-card ${
                    selectedAgentName === agent.name ? "border-primary bg-card" : "bg-card"
                  }`}
                >
                  <div className="flex items-center gap-2">
                    {roleIcons[agent.name as keyof typeof roleIcons] ?? <Bot className="size-5" />}
                    <h2 className="truncate font-mono font-bold">
                      {roleLabel(agent.name)}
                    </h2>
                  </div>
                  <p className="mt-2 truncate text-xs text-muted-foreground">{agent.prompt_path}</p>
                  <p className="mt-2 text-sm text-muted-foreground">
                    Model: <span className="font-mono font-semibold text-foreground">{agent.model}</span>
                  </p>
                  <div className="mt-3 flex flex-wrap gap-1">
                    {agent.tools.slice(0, 4).map((tool) => (
                      <Badge key={tool} variant="secondary" className="text-xs">
                        {tool}
                      </Badge>
                    ))}
                    {agent.tools.length > 4 && (
                      <Badge variant="secondary" className="text-xs">
                        +{agent.tools.length - 4}
                      </Badge>
                    )}
                  </div>
                  <div className="mt-2 flex flex-wrap gap-1">
                    {agent.skills.slice(0, 3).map((skill) => (
                      <Badge key={skill} variant="outline" className="text-xs">
                        {skill}
                      </Badge>
                    ))}
                  </div>
                </motion.button>
              ))}
            </div>

            <Card className="self-start p-4">
              <div className="flex items-center justify-between gap-3">
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <Wrench className="size-5 text-primary" />
                    <h2 className="truncate font-semibold">
                      {selectedAgent ? roleLabel(selectedAgent.name) : "Toolset"}
                    </h2>
                  </div>
                  <p className="mt-1 truncate text-xs text-muted-foreground">
                    {selectedAgent?.prompt_path ?? "Select an agent"}
                  </p>
                </div>
                <Button
                  type="button"
                  disabled={!selectedAgent || !hasChanges || saving}
                  onClick={() => void saveTools()}
                >
                  <Save className="size-4" />
                  Save
                </Button>
              </div>

              <div className="mt-4 grid gap-2">
                {toolOptions.map((tool) => (
                  <label
                    key={tool}
                    className="flex min-h-9 items-center gap-3 rounded-md border border-border bg-background px-3 py-2 text-sm"
                  >
                    <input
                      type="checkbox"
                      checked={draftTools.includes(tool)}
                      onChange={() => toggleTool(tool)}
                      className="size-4 accent-primary"
                    />
                    <span className="min-w-0 flex-1 break-all font-mono">{tool}</span>
                  </label>
                ))}
              </div>

              <form onSubmit={addCustomTool} className="mt-4 flex gap-2">
                <input
                  value={customTool}
                  onChange={(event) => setCustomTool(event.target.value)}
                  className="h-9 min-w-0 flex-1 rounded-md border border-input bg-background px-3 text-sm outline-none transition focus-visible:ring-2 focus-visible:ring-ring/40"
                  placeholder="custom_tool_name"
                />
                <Button type="submit" variant="outline" disabled={!customTool.trim()}>
                  <Plus className="size-4" />
                  Add
                </Button>
              </form>

              {selectedAgent && (
                <div className="mt-4 flex flex-wrap gap-1">
                  {draftTools.map((tool) => (
                    <Badge key={tool} variant="secondary" className="text-xs">
                      {tool}
                    </Badge>
                  ))}
                </div>
              )}
            </Card>
          </section>
        )}
      </div>
    </MainLayout>
  );
}

function roleLabel(name: string): string {
  return roleLabels[name] ?? name.replace(/_/g, " ");
}
