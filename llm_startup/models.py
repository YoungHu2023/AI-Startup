from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal


Status = Literal["queued", "running", "blocked", "complete", "failed", "approved", "rejected"]


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


@dataclass(frozen=True)
class Decision:
    id: str
    summary: str
    confidence: Literal["low", "medium", "high"] = "medium"
    source_refs: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Decision":
        return cls(
            id=str(data["id"]),
            summary=str(data["summary"]),
            confidence=data.get("confidence", "medium"),
            source_refs=list(data.get("source_refs", [])),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "summary": self.summary,
            "confidence": self.confidence,
            "source_refs": self.source_refs,
        }


@dataclass
class HandoffEnvelope:
    sender: str
    recipient: str
    project_id: str
    task_id: str
    status: str
    artifact_refs: list[str] = field(default_factory=list)
    decisions: list[Decision] = field(default_factory=list)
    open_questions: list[str] = field(default_factory=list)
    blocking_issues: list[str] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    next_recommended_tasks: list[str] = field(default_factory=list)
    schema_version: str = "1.0"

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "HandoffEnvelope":
        required = ["sender", "recipient", "project_id", "task_id", "status"]
        missing = [key for key in required if key not in data]
        if missing:
            raise ValueError(f"handoff missing required fields: {', '.join(missing)}")
        return cls(
            schema_version=str(data.get("schema_version", "1.0")),
            sender=str(data["sender"]),
            recipient=str(data["recipient"]),
            project_id=str(data["project_id"]),
            task_id=str(data["task_id"]),
            status=str(data["status"]),
            artifact_refs=list(data.get("artifact_refs", [])),
            decisions=[Decision.from_dict(item) for item in data.get("decisions", [])],
            open_questions=list(data.get("open_questions", [])),
            blocking_issues=list(data.get("blocking_issues", [])),
            assumptions=list(data.get("assumptions", [])),
            next_recommended_tasks=list(data.get("next_recommended_tasks", [])),
        )

    def validate(self) -> None:
        if self.schema_version != "1.0":
            raise ValueError(f"unsupported handoff schema version: {self.schema_version}")
        if not self.sender or not self.recipient:
            raise ValueError("handoff sender and recipient are required")
        if self.status not in {"queued", "running", "blocked", "complete", "failed"}:
            raise ValueError(f"invalid handoff status: {self.status}")
        for decision in self.decisions:
            if not decision.id or not decision.summary:
                raise ValueError("handoff decisions require id and summary")

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "sender": self.sender,
            "recipient": self.recipient,
            "project_id": self.project_id,
            "task_id": self.task_id,
            "status": self.status,
            "artifact_refs": self.artifact_refs,
            "decisions": [decision.to_dict() for decision in self.decisions],
            "open_questions": self.open_questions,
            "blocking_issues": self.blocking_issues,
            "assumptions": self.assumptions,
            "next_recommended_tasks": self.next_recommended_tasks,
        }


@dataclass
class ArtifactRef:
    artifact_id: str
    path: str
    kind: str
    created_at: str = field(default_factory=utc_now)

    def to_dict(self) -> dict[str, str]:
        return {
            "artifact_id": self.artifact_id,
            "path": self.path,
            "kind": self.kind,
            "created_at": self.created_at,
        }


@dataclass
class BudgetUsage:
    role: str
    input_tokens: int = 0
    output_tokens: int = 0
    estimated_cost_usd: float = 0.0

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens


@dataclass
class ApprovalRequest:
    approval_id: str
    run_id: str
    reason: str
    requested_by: str
    status: Literal["pending", "approved", "rejected"] = "pending"
    created_at: str = field(default_factory=utc_now)

    def to_dict(self) -> dict[str, str]:
        return {
            "approval_id": self.approval_id,
            "run_id": self.run_id,
            "reason": self.reason,
            "requested_by": self.requested_by,
            "status": self.status,
            "created_at": self.created_at,
        }
