from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from llm_startup.models import utc_now


@dataclass(frozen=True)
class MemoryEntry:
    role: str
    project_id: str
    summary: str
    refs: list[str]
    created_at: str

    def to_dict(self) -> dict:
        return {
            "role": self.role,
            "project_id": self.project_id,
            "summary": self.summary,
            "refs": self.refs,
            "created_at": self.created_at,
        }


class RoleMemoryStore:
    """Workspace-backed role memory with static role notes as read-only seed context."""

    def __init__(self, workspace_root: Path, role_docs_root: Path = Path("workspace/company/roles")):
        self.workspace_root = workspace_root
        self.memory_root = workspace_root / "company" / "memory"
        self.role_docs_root = role_docs_root
        self.memory_root.mkdir(parents=True, exist_ok=True)

    def context(self, role: str, limit: int = 5) -> dict:
        static_path = self.role_docs_root / role / "MEMORY.md"
        static_notes = static_path.read_text(encoding="utf-8") if static_path.exists() else ""
        entries = self.entries(role)[-limit:]
        return {
            "role": role,
            "static_memory_path": str(static_path),
            "static_notes": static_notes.strip(),
            "recent_entries": [entry.to_dict() for entry in entries],
        }

    def entries(self, role: str) -> list[MemoryEntry]:
        path = self._path(role)
        if not path.exists():
            return []
        entries = []
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            payload = json.loads(line)
            entries.append(
                MemoryEntry(
                    role=str(payload["role"]),
                    project_id=str(payload["project_id"]),
                    summary=str(payload["summary"]),
                    refs=list(payload.get("refs", [])),
                    created_at=str(payload["created_at"]),
                )
            )
        return entries

    def append(self, role: str, project_id: str, summary: str, refs: list[str] | None = None) -> MemoryEntry:
        entry = MemoryEntry(role, project_id, summary, refs or [], utc_now())
        path = self._path(role)
        path.parent.mkdir(parents=True, exist_ok=True)
        prior = path.read_text(encoding="utf-8") if path.exists() else ""
        path.write_text(prior + json.dumps(entry.to_dict()) + "\n", encoding="utf-8")
        return entry

    def compaction_proposal(self, role: str, threshold: int = 20) -> dict:
        count = len(self.entries(role))
        return {
            "role": role,
            "entry_count": count,
            "status": "needed" if count >= threshold else "not_needed",
            "reason": "memory entry count exceeds threshold" if count >= threshold else "memory is still concise",
        }

    def _path(self, role: str) -> Path:
        safe = "".join(char if char.isalnum() or char in {"_", "-"} else "_" for char in role)
        return self.memory_root / f"{safe}.jsonl"
