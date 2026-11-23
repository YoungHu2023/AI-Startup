from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from llm_startup.artifacts import ArtifactStore
from llm_startup.budget import BudgetGuard


ToolHandler = Callable[[dict], dict]


@dataclass(frozen=True)
class MCPTool:
    name: str
    capability: str
    approval: str
    description: str

    def to_dict(self) -> dict[str, str]:
        return {
            "name": self.name,
            "capability": self.capability,
            "approval": self.approval,
            "description": self.description,
        }


class MCPToolLayer:
    """MCP-shaped local tool registry for harness-native capabilities.

    It does not expose arbitrary shell or filesystem authority. The layer gives role tool names a
    concrete, inspectable protocol surface that can later be swapped for real MCP servers.
    """

    def __init__(
        self,
        artifacts: ArtifactStore | None = None,
        budget: BudgetGuard | None = None,
        project_root: Path | None = None,
    ) -> None:
        self.artifacts = artifacts
        self.budget = budget
        self.project_root = project_root
        self.tools = _default_tools()

    def validate_role_tools(self, role_tools: dict[str, list[str]]) -> dict[str, list[str]]:
        unknown = {
            role: [tool for tool in tools if tool not in self.tools]
            for role, tools in role_tools.items()
        }
        return {role: tools for role, tools in unknown.items() if tools}

    def manifest(self, role_tools: dict[str, list[str]]) -> dict:
        unknown = self.validate_role_tools(role_tools)
        return {
            "protocol": "mcp-shaped-local",
            "status": "ready" if not unknown else "incomplete",
            "unknown_tools": unknown,
            "tools": [tool.to_dict() for tool in self.tools.values()],
            "role_tools": role_tools,
        }

    def call(self, name: str, payload: dict | None = None) -> dict:
        payload = payload or {}
        if name not in self.tools:
            raise KeyError(f"unknown MCP tool: {name}")
        handler = getattr(self, f"_call_{name}", None)
        if handler is None:
            return {
                "tool": name,
                "status": "declared",
                "payload": payload,
                "message": "Tool is declared for role routing and approval policy, not direct execution.",
            }
        return handler(payload)

    def _call_read_artifacts(self, payload: dict) -> dict:
        if self.artifacts is None:
            return {"tool": "read_artifacts", "status": "unavailable", "artifacts": []}
        return {"tool": "read_artifacts", "status": "ok", "artifacts": self.artifacts.list_refs()}

    def _call_write_artifact(self, payload: dict) -> dict:
        if self.artifacts is None:
            return {"tool": "write_artifact", "status": "unavailable"}
        path = str(payload.get("path") or "")
        content = str(payload.get("content") or "")
        kind = str(payload.get("kind") or "mcp_tool")
        ref = self.artifacts.write_text(path, content, kind=kind)
        return {"tool": "write_artifact", "status": "ok", "artifact": ref.to_dict()}

    def _call_check_budget_status(self, payload: dict) -> dict:
        if self.budget is None:
            return {"tool": "check_budget_status", "status": "unavailable"}
        role = str(payload.get("role") or "default")
        input_tokens = int(payload.get("input_tokens", 0))
        output_tokens = int(payload.get("output_tokens", 0))
        estimated_cost = float(payload.get("estimated_cost_usd", 0.0))
        from llm_startup.models import BudgetUsage

        return {
            "tool": "check_budget_status",
            "status": "ok",
            "check": self.budget.check(BudgetUsage(role, input_tokens, output_tokens, estimated_cost)),
        }

    def _call_read_traces(self, payload: dict) -> dict:
        if self.project_root is None:
            return {"tool": "read_traces", "status": "unavailable", "events": []}
        path = self.project_root / "traces" / "events.jsonl"
        if not path.exists():
            return {"tool": "read_traces", "status": "ok", "events": []}
        events = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        return {"tool": "read_traces", "status": "ok", "events": events}


def _default_tools() -> dict[str, MCPTool]:
    tools = [
        MCPTool("read_artifacts", "artifact.read", "none", "List project artifact references."),
        MCPTool("write_artifact", "artifact.write", "workspace", "Write a project artifact."),
        MCPTool("read_repo", "repo.read", "none", "Read repository files through the harness."),
        MCPTool("repo_lookup", "repo.search", "none", "Search repository and local source context."),
        MCPTool("apply_patch", "repo.patch", "approval", "Propose or apply scoped code changes."),
        MCPTool("run_command", "sandbox.command", "policy", "Run allowlisted sandbox commands."),
        MCPTool("run_tests", "sandbox.tests", "policy", "Run allowlisted verification commands."),
        MCPTool("browser_preview", "browser.preview", "local", "Preview local browser surfaces."),
        MCPTool("request_approval", "approval.request", "none", "Create a user approval request."),
        MCPTool("check_budget_status", "budget.check", "none", "Check BudgetGuard thresholds."),
        MCPTool("read_traces", "trace.read", "none", "Read project trace events."),
        MCPTool("read_logs", "log.read", "none", "Read run logs and process events."),
        MCPTool("read_evals", "eval.read", "none", "Read evaluation outputs."),
        MCPTool("approve_technical_direction", "decision.record", "none", "Record CTO direction."),
        MCPTool("run_workflow", "workflow.run", "none", "Execute a workflow graph."),
    ]
    return {tool.name: tool for tool in tools}
