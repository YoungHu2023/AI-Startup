from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from llm_startup.models import BudgetUsage


@dataclass(frozen=True)
class BudgetPolicy:
    role: str
    soft_tokens: int
    hard_tokens: int
    soft_cost_usd: float
    hard_cost_usd: float


class BudgetGuard:
    def __init__(self, policies: dict[str, BudgetPolicy], hard_token_ceiling: int | None = None):
        self.policies = policies
        self.hard_token_ceiling = hard_token_ceiling

    @classmethod
    def from_json(cls, path: Path) -> "BudgetGuard":
        raw = json.loads(path.read_text(encoding="utf-8"))
        return cls(
            {
                role: BudgetPolicy(
                    role=role,
                    soft_tokens=int(values["soft_tokens"]),
                    hard_tokens=int(values["hard_tokens"]),
                    soft_cost_usd=float(values["soft_cost_usd"]),
                    hard_cost_usd=float(values["hard_cost_usd"]),
                )
                for role, values in raw["roles"].items()
            },
            hard_token_ceiling=_hard_token_ceiling(raw),
        )

    def check(self, usage: BudgetUsage) -> dict[str, str | float | int]:
        policy = self.policies.get(usage.role) or self.policies["default"]
        status = "ok"
        if usage.total_tokens >= policy.hard_tokens or usage.estimated_cost_usd >= policy.hard_cost_usd:
            status = "hard_exceeded"
        elif usage.total_tokens >= policy.soft_tokens or usage.estimated_cost_usd >= policy.soft_cost_usd:
            status = "soft_exceeded"
        return {
            "role": usage.role,
            "status": status,
            "tokens": usage.total_tokens,
            "estimated_cost_usd": round(usage.estimated_cost_usd, 6),
            "soft_tokens": policy.soft_tokens,
            "hard_tokens": policy.hard_tokens,
        }

    def preflight(self, role: str, input_tokens: int, output_tokens: int, estimated_cost_usd: float) -> dict:
        check = self.check(BudgetUsage(role, input_tokens, output_tokens, estimated_cost_usd))
        return {
            **check,
            "phase": "preflight",
            "projected_input_tokens": input_tokens,
            "projected_output_tokens": output_tokens,
            "requires_approval": check["status"] == "hard_exceeded",
            "warning": check["status"] == "soft_exceeded",
        }

    def check_token_ceiling(self, current_tokens: int, additional_tokens: int, phase: str) -> dict:
        projected_tokens = current_tokens + additional_tokens
        status = "ok"
        if self.hard_token_ceiling is not None and projected_tokens >= self.hard_token_ceiling:
            status = "hard_exceeded"
        return {
            "role": "global",
            "scope": "run_token_ceiling",
            "phase": phase,
            "status": status,
            "tokens": projected_tokens,
            "current_tokens": current_tokens,
            "additional_tokens": additional_tokens,
            "hard_tokens": self.hard_token_ceiling,
            "requires_approval": status == "hard_exceeded",
            "warning": False,
        }


class BudgetLedger:
    def __init__(self, guard: BudgetGuard):
        self.guard = guard
        self.entries: list[dict] = []

    def preflight(
        self,
        role: str,
        input_tokens: int,
        output_tokens: int,
        estimated_cost_usd: float,
    ) -> dict:
        entry = self.guard.preflight(role, input_tokens, output_tokens, estimated_cost_usd)
        self.entries.append(entry)
        return entry

    def record_actual(self, role: str, usage: BudgetUsage) -> dict:
        check = self.guard.check(usage)
        entry = {
            **check,
            "phase": "actual",
            "input_tokens": usage.input_tokens,
            "output_tokens": usage.output_tokens,
            "requires_approval": check["status"] == "hard_exceeded",
            "warning": check["status"] == "soft_exceeded",
        }
        self.entries.append(entry)
        return entry

    def record_token_ceiling(self, additional_tokens: int, phase: str) -> dict:
        entry = self.guard.check_token_ceiling(self.actual_total_tokens(), additional_tokens, phase)
        self.entries.append(entry)
        return entry

    def actual_total_tokens(self) -> int:
        return sum(
            int(entry.get("tokens", 0))
            for entry in self.entries
            if entry.get("phase") == "actual" and entry.get("scope") != "run_token_ceiling"
        )

    def by_role(self) -> dict[str, dict[str, float | int | str]]:
        totals: dict[str, dict[str, float | int | str]] = {}
        for entry in self.entries:
            if entry.get("phase") != "actual":
                continue
            role = str(entry["role"])
            current = totals.setdefault(
                role,
                {
                    "role": role,
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "tokens": 0,
                    "estimated_cost_usd": 0.0,
                    "status": "ok",
                },
            )
            current["input_tokens"] = int(current["input_tokens"]) + int(entry.get("input_tokens", 0))
            current["output_tokens"] = int(current["output_tokens"]) + int(entry.get("output_tokens", 0))
            current["tokens"] = int(current["tokens"]) + int(entry.get("tokens", 0))
            current["estimated_cost_usd"] = round(
                float(current["estimated_cost_usd"]) + float(entry.get("estimated_cost_usd", 0.0)),
                6,
            )
            if entry.get("status") == "hard_exceeded":
                current["status"] = "hard_exceeded"
            elif entry.get("status") == "soft_exceeded" and current["status"] == "ok":
                current["status"] = "soft_exceeded"
        return totals


def _hard_token_ceiling(raw: dict) -> int | None:
    value = raw.get("hard_token_ceiling")
    if value is None and isinstance(raw.get("global"), dict):
        value = raw["global"].get("hard_token_ceiling")
    if value is None:
        return None
    ceiling = int(value)
    if ceiling <= 0:
        raise ValueError("hard token ceiling must be greater than 0")
    return ceiling
