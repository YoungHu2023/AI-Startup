from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Literal

from llm_startup.artifacts import ArtifactStore


ReleaseStatus = Literal["complete", "blocked", "failed"]


@dataclass
class ReleaseGateResult:
    status: ReleaseStatus
    findings: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return self.status == "complete"


def evaluate_release_gate(artifacts: ArtifactStore) -> ReleaseGateResult:
    findings: list[str] = []
    status: ReleaseStatus = "complete"

    acceptance = _read_json(artifacts, "tests/acceptance_report.json")
    if acceptance.get("passed") is not True:
        return ReleaseGateResult("failed", ["Acceptance report did not pass."])

    blockers = _read_json(artifacts, "release/blocking_findings.json")
    blocking_findings = blockers.get("blocking_findings", [])
    if blocking_findings:
        return ReleaseGateResult("failed", [f"Blocking finding: {item}" for item in blocking_findings])

    accuracy = _read_json(artifacts, "release/accuracy_metrics.json")
    if accuracy.get("passed") is not True:
        issues = accuracy.get("blocking_issues") or ["Accuracy metrics did not pass."]
        return ReleaseGateResult("failed", [f"Accuracy metric failed: {item}" for item in issues])

    conflicts = _read_json(artifacts, "delivery/conflict_review.json")
    if conflicts.get("status") not in {"none", "resolved_by_architect"}:
        status = "blocked"
        findings.append("Handoff conflicts are unresolved.")

    coordination = _read_json(artifacts, "delivery/role_coordination.json")
    if coordination.get("status") != "ready":
        status = "blocked"
        findings.append("Role coordination review is not ready.")

    mcp_tools = _read_json(artifacts, "delivery/mcp_tool_layer.json")
    if mcp_tools.get("status") != "ready":
        status = "blocked"
        findings.append("MCP tool layer is not ready.")

    workflow = _read_json(artifacts, "delivery/workflow_execution.json")
    if workflow.get("status") != "complete":
        status = "blocked"
        findings.append("Workflow execution did not complete.")

    memory_context = _read_json(artifacts, "traces/memory_context.json")
    if not memory_context.get("roles"):
        status = "blocked"
        findings.append("Role memory context was not recorded.")

    memory_updates = _read_json(artifacts, "traces/memory_updates.json")
    if not memory_updates.get("entries"):
        status = "blocked"
        findings.append("Role memory updates were not recorded.")

    approvals = _read_json(artifacts, "approvals/approval_requests.json")
    pending_approvals = [
        approval for approval in approvals.get("requests", []) if approval.get("status") == "pending"
    ]
    if pending_approvals:
        status = "blocked"
        findings.append(f"{len(pending_approvals)} approval request(s) are still pending.")

    budget = _read_json(artifacts, "traces/budget_status.json")
    hard_exceeded = [
        check for check in budget.get("checks", []) if check.get("status") == "hard_exceeded"
    ]
    if hard_exceeded:
        status = "blocked"
        findings.append("BudgetGuard hard threshold exceeded.")

    return ReleaseGateResult(status, findings)


def write_release_gate(artifacts: ArtifactStore, result: ReleaseGateResult) -> str:
    return artifacts.write_json(
        "release/release_gate.json",
        {
            "status": result.status,
            "passed": result.passed,
            "findings": result.findings,
        },
        kind="release_gate",
    ).path


def _read_json(artifacts: ArtifactStore, path: str) -> dict[str, Any]:
    return json.loads(artifacts.read_text(path))
