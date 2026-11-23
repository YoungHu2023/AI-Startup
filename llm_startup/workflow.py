from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Literal


NodeKind = Literal["task", "sequence", "parallel", "join", "review", "approval", "loop"]
NodeStatus = Literal["queued", "running", "blocked", "complete", "failed", "skipped"]
TaskHandler = Callable[[dict], dict]


@dataclass(frozen=True)
class WorkflowNode:
    id: str
    kind: NodeKind
    owner: str = "delivery_manager"
    depends_on: list[str] = field(default_factory=list)
    payload: dict = field(default_factory=dict)
    max_iterations: int = 1


@dataclass
class WorkflowResult:
    status: NodeStatus
    nodes: list[dict]
    blocking_issues: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "status": self.status,
            "nodes": self.nodes,
            "blocking_issues": self.blocking_issues,
        }


class WorkflowEngine:
    """Small deterministic workflow runner for Delivery Manager task graphs."""

    def __init__(self, handlers: dict[str, TaskHandler] | None = None):
        self.handlers = handlers or {}

    def run(self, nodes: list[WorkflowNode]) -> WorkflowResult:
        by_id = {node.id: node for node in nodes}
        statuses: dict[str, NodeStatus] = {node.id: "queued" for node in nodes}
        results: list[dict] = []
        blocking: list[str] = []

        while any(status == "queued" for status in statuses.values()):
            progressed = False
            for node in nodes:
                if statuses[node.id] != "queued":
                    continue
                missing = [dep for dep in node.depends_on if dep not in statuses]
                if missing:
                    statuses[node.id] = "failed"
                    issue = f"{node.id} depends on unknown node(s): {', '.join(missing)}"
                    blocking.append(issue)
                    results.append(self._row(node, "failed", {"error": issue}))
                    progressed = True
                    continue
                if any(statuses[dep] in {"queued", "running"} for dep in node.depends_on):
                    continue
                if any(statuses[dep] in {"blocked", "failed"} for dep in node.depends_on):
                    statuses[node.id] = "skipped"
                    results.append(self._row(node, "skipped", {"reason": "dependency did not complete"}))
                    progressed = True
                    continue
                status, output = self._execute(node)
                statuses[node.id] = status
                if status in {"blocked", "failed"}:
                    blocking.append(str(output.get("reason") or output.get("error") or node.id))
                results.append(self._row(node, status, output))
                progressed = True
            if not progressed:
                unresolved = [node_id for node_id, status in statuses.items() if status == "queued"]
                return WorkflowResult(
                    "failed",
                    results,
                    [f"workflow could not make progress: {', '.join(unresolved)}"],
                )

        if any(status == "failed" for status in statuses.values()):
            return WorkflowResult("failed", results, blocking)
        if any(status == "blocked" for status in statuses.values()):
            return WorkflowResult("blocked", results, blocking)
        return WorkflowResult("complete", results, blocking)

    def _execute(self, node: WorkflowNode) -> tuple[NodeStatus, dict]:
        if node.kind == "approval" and node.payload.get("approved") is not True:
            return "blocked", {"reason": "approval required"}
        if node.kind == "loop":
            iterations = max(1, int(node.max_iterations))
            last_output: dict = {}
            for index in range(1, iterations + 1):
                last_output = {"iteration": index}
                handler = self.handlers.get(node.id)
                if handler:
                    last_output = handler({"iteration": index, **node.payload})
                if last_output.get("passed") is True:
                    return "complete", last_output
            return "failed", {"reason": "loop exhausted", **last_output}
        handler = self.handlers.get(node.id)
        if handler:
            output = handler(node.payload)
            status = str(output.get("status", "complete"))
            if status in {"queued", "running", "blocked", "complete", "failed", "skipped"}:
                return status, output
            return "failed", {"error": f"invalid handler status: {status}"}
        return "complete", {"message": f"{node.kind} node completed deterministically"}

    @staticmethod
    def _row(node: WorkflowNode, status: NodeStatus, output: dict) -> dict:
        return {
            "id": node.id,
            "kind": node.kind,
            "owner": node.owner,
            "depends_on": node.depends_on,
            "status": status,
            "output": output,
        }


def nodes_from_task_graph(task_graph: dict) -> list[WorkflowNode]:
    nodes = []
    for item in task_graph.get("nodes", []):
        node_id = str(item["id"])
        kind = "task"
        if node_id == "qa":
            kind = "review"
        elif node_id == "release":
            kind = "approval"
        nodes.append(
            WorkflowNode(
                id=node_id,
                kind=kind,  # type: ignore[arg-type]
                owner=str(item.get("owner") or "delivery_manager"),
                depends_on=list(item.get("depends_on", [])),
                payload={"approved": True} if node_id == "release" else {},
            )
        )
    return nodes
