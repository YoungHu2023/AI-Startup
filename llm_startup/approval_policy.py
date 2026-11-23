from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ApprovalDecision:
    action: str
    requested_by: str
    reason: str
    requires_user: bool
    status: str = "pending"

    def to_record(self) -> dict[str, str | bool]:
        return {
            "action": self.action,
            "requested_by": self.requested_by,
            "reason": self.reason,
            "requires_user": self.requires_user,
            "status": self.status,
        }


class ApprovalPolicy:
    """Deterministic approval classifier for risky harness actions."""

    destructive_terms = (
        "delete",
        "remove files",
        "wipe",
        "reset database",
        "drop table",
    )
    publishing_terms = ("deploy", "publish", "push", "chrome web store", "release publicly")
    install_terms = ("install package", "npm install", "pip install", "add dependency")

    def evaluate_request(self, request: str) -> list[ApprovalDecision]:
        lowered = request.lower()
        decisions: list[ApprovalDecision] = []
        if any(term in lowered for term in self.destructive_terms):
            decisions.append(
                ApprovalDecision(
                    "destructive_request",
                    "security_safety",
                    "Request mentions destructive file, database, or reset behavior.",
                    True,
                )
            )
        if any(term in lowered for term in self.publishing_terms):
            decisions.append(
                ApprovalDecision(
                    "publishing_request",
                    "security_safety",
                    "Request mentions publishing, deployment, pushing, or public release.",
                    True,
                )
            )
        if any(term in lowered for term in self.install_terms):
            decisions.append(
                ApprovalDecision(
                    "dependency_request",
                    "security_safety",
                    "Request explicitly asks for dependency installation or package changes.",
                    True,
                )
            )
        return decisions

    def evaluate_dependency_install(
        self,
        implementation_root: Path,
        python_requirements: list[str],
        node_install: str,
    ) -> list[ApprovalDecision]:
        decisions: list[ApprovalDecision] = []
        if python_requirements:
            decisions.append(
                ApprovalDecision(
                    "python_dependency_install",
                    "security_safety",
                    (
                        "Generated product declares Python requirements installed inside "
                        f"{implementation_root / '.venv'}."
                    ),
                    False,
                    "approved",
                )
            )
        if node_install == "required":
            decisions.append(
                ApprovalDecision(
                    "node_dependency_install",
                    "security_safety",
                    (
                        "Generated product declares npm dependencies installed product-locally "
                        "with lifecycle scripts disabled."
                    ),
                    False,
                    "approved",
                )
            )
        return decisions

    def evaluate_budget(self, role: str, check: dict[str, str | float | int]) -> ApprovalDecision | None:
        status = str(check.get("status", "ok"))
        if status == "hard_exceeded":
            if check.get("scope") == "run_token_ceiling":
                return ApprovalDecision(
                    "budget_hard_token_ceiling",
                    "llm_resource_manager",
                    (
                        "Run token usage reached the configured hard ceiling "
                        f"({check.get('tokens')} / {check.get('hard_tokens')} tokens)."
                    ),
                    True,
                )
            return ApprovalDecision(
                "budget_hard_limit",
                "llm_resource_manager",
                f"BudgetGuard hard threshold would be exceeded before model work for {role}.",
                True,
            )
        if status == "soft_exceeded":
            return ApprovalDecision(
                "budget_soft_limit",
                "llm_resource_manager",
                f"BudgetGuard soft threshold warning before model work for {role}.",
                False,
                "approved",
            )
        return None
