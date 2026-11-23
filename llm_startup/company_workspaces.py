from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from llm_startup.artifacts import ArtifactStore
from llm_startup.models import HandoffEnvelope, utc_now


class MeetingRoom:
    """Structured per-run coordination workspace.

    The Meeting Room records an auditable timeline of invited roles, handoffs, decisions, blockers,
    and generated minutes. Human-readable minutes are still produced, but they are now derived from
    structured meeting state instead of being the only artifact.
    """

    def __init__(self, company_root: Path, project_id: str, request: str, project_root: Path):
        self.project_id = project_id
        self.request = request
        self.project_root = project_root
        self.root = company_root / "meetings"
        self.root.mkdir(parents=True, exist_ok=True)
        self.timeline_path = self.root / f"{project_id}.jsonl"
        self.minutes_path = self.root / f"{project_id}_minutes.md"
        self.index_path = self.root / "index.json"
        self.participants: set[str] = set()
        self.decision_count = 0
        self.blocker_count = 0

    def open(self, run_id: str) -> None:
        self._append(
            "meeting_opened",
            {
                "run_id": run_id,
                "project_id": self.project_id,
                "request": self.request,
                "agenda": [
                    "intake",
                    "research",
                    "architecture",
                    "design",
                    "implementation",
                    "qa",
                    "security",
                    "release",
                ],
            },
        )
        self._update_index("open")

    def record_handoff(self, envelope: HandoffEnvelope) -> None:
        self.participants.add(envelope.sender)
        self.decision_count += len(envelope.decisions)
        self.blocker_count += len(envelope.blocking_issues)
        self._append(
            "handoff_recorded",
            {
                "sender": envelope.sender,
                "recipient": envelope.recipient,
                "task_id": envelope.task_id,
                "status": envelope.status,
                "artifact_refs": envelope.artifact_refs,
                "decisions": [decision.to_dict() for decision in envelope.decisions],
                "open_questions": envelope.open_questions,
                "blocking_issues": envelope.blocking_issues,
                "next_recommended_tasks": envelope.next_recommended_tasks,
            },
        )

    def close(self, artifacts: ArtifactStore, release_status: str, findings: list[str]) -> list[str]:
        timeline = self._timeline()
        decisions = [
            decision
            for event in timeline
            if event["type"] == "handoff_recorded"
            for decision in event["payload"].get("decisions", [])
        ]
        blockers = [
            issue
            for event in timeline
            if event["type"] == "handoff_recorded"
            for issue in event["payload"].get("blocking_issues", [])
        ]
        minutes = self._minutes(decisions, blockers, release_status, findings)
        self.minutes_path.write_text(minutes, encoding="utf-8")
        self._append(
            "meeting_closed",
            {
                "release_status": release_status,
                "findings": findings,
                "participant_count": len(self.participants),
                "decision_count": len(decisions),
                "blocker_count": len(blockers),
            },
        )
        self._update_index(release_status)
        refs = [
            artifacts.write_text("delivery/handoff_notes.md", minutes, kind="meeting_minutes").path,
            artifacts.write_json(
                "delivery/meeting_room.json",
                {
                    "project_id": self.project_id,
                    "status": release_status,
                    "participants": sorted(self.participants),
                    "decision_count": len(decisions),
                    "blocker_count": len(blockers),
                    "timeline_events": len(timeline) + 1,
                    "company_timeline": str(self.timeline_path),
                    "company_minutes": str(self.minutes_path),
                },
                kind="meeting_room",
            ).path,
            artifacts.write_text(
                "delivery/meeting_room.jsonl",
                "\n".join(json.dumps(event, sort_keys=True) for event in self._timeline()) + "\n",
                kind="meeting_timeline",
            ).path,
        ]
        return refs

    def _append(self, event_type: str, payload: dict[str, Any]) -> None:
        self.timeline_path.parent.mkdir(parents=True, exist_ok=True)
        with self.timeline_path.open("a", encoding="utf-8") as handle:
            handle.write(
                json.dumps(
                    {"ts": utc_now(), "type": event_type, "project_id": self.project_id, "payload": payload},
                    sort_keys=True,
                )
                + "\n"
            )

    def _timeline(self) -> list[dict[str, Any]]:
        if not self.timeline_path.exists():
            return []
        return [
            json.loads(line)
            for line in self.timeline_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def _minutes(
        self,
        decisions: list[dict[str, Any]],
        blockers: list[str],
        release_status: str,
        findings: list[str],
    ) -> str:
        participant_text = "\n".join(f"- {role}" for role in sorted(self.participants)) or "- None"
        decision_text = (
            "\n".join(f"- {item['id']}: {item['summary']}" for item in decisions) or "- None"
        )
        blocker_text = "\n".join(f"- {item}" for item in blockers) or "- None"
        finding_text = "\n".join(f"- {item}" for item in findings) or "- None"
        return (
            f"# Meeting Minutes: {self.project_id}\n\n"
            f"Request: {self.request}\n\n"
            f"Release status: `{release_status}`\n\n"
            f"Participants:\n{participant_text}\n\n"
            f"Decisions:\n{decision_text}\n\n"
            f"Open blockers:\n{blocker_text}\n\n"
            f"Release findings:\n{finding_text}\n"
        )

    def _update_index(self, status: str) -> None:
        index = []
        if self.index_path.exists():
            index = json.loads(self.index_path.read_text(encoding="utf-8"))
        row = {
            "project_id": self.project_id,
            "request": self.request,
            "status": status,
            "minutes": str(self.minutes_path),
            "timeline": str(self.timeline_path),
            "updated_at": utc_now(),
        }
        next_index = [item for item in index if item.get("project_id") != self.project_id]
        next_index.append(row)
        self.index_path.write_text(json.dumps(next_index, indent=2) + "\n", encoding="utf-8")


class CEOOffice:
    """User-facing workspace with message timeline, status, approvals, and report artifacts."""

    def __init__(self, company_root: Path, project_id: str, request: str, project_root: Path):
        self.project_id = project_id
        self.request = request
        self.project_root = project_root
        self.root = company_root / "ceo_office" / project_id
        self.root.mkdir(parents=True, exist_ok=True)

    def open(self, run_id: str) -> None:
        self._message(
            "office_opened",
            {
                "run_id": run_id,
                "request": self.request,
                "owner": "ceo_interface",
                "read_scope": "user-facing summaries, approvals, and final report",
            },
        )

    def record_approval_requests(self, approval_records: list[dict[str, Any]]) -> None:
        self._write_json("approvals.json", {"requests": approval_records})
        for approval in approval_records:
            self._message(
                "approval_requested",
                {
                    "approval_id": approval["approval_id"],
                    "reason": approval["reason"],
                    "requested_by": approval["requested_by"],
                    "status": approval["status"],
                },
            )

    def publish_final_report(
        self,
        report: str,
        report_path: Path,
        release_status: str,
        findings: list[str],
        approvals: dict[str, Any],
    ) -> list[str]:
        status = {
            "project_id": self.project_id,
            "request": self.request,
            "release_status": release_status,
            "final_report": str(report_path),
            "findings": findings,
            "updated_at": utc_now(),
        }
        self._write_json("status.json", status)
        self._write_text(
            "status.md",
            "# Status\n\n"
            f"Project: `{self.project_id}`\n\n"
            f"Release status: `{release_status}`\n\n"
            f"Final report: `{report_path}`\n",
        )
        self._write_text("final_report.md", report)
        self._write_json("approvals.json", approvals)
        self._write_json(
            "workspace_manifest.json",
            {
                "project_id": self.project_id,
                "purpose": "user-facing run workspace",
                "files": [
                    "status.json",
                    "status.md",
                    "final_report.md",
                    "approvals.json",
                    "messages.jsonl",
                    "workspace_manifest.json",
                ],
                "owners": ["ceo_interface", "delivery_manager"],
                "read_policy": "user-facing roles by default; other reads should be logged.",
            },
        )
        self._message(
            "final_report_published",
            {
                "release_status": release_status,
                "final_report": str(report_path),
                "finding_count": len(findings),
            },
        )
        return [
            str(self.root / "status.json"),
            str(self.root / "final_report.md"),
            str(self.root / "messages.jsonl"),
            str(self.root / "workspace_manifest.json"),
        ]

    def _write_text(self, name: str, content: str) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / name).write_text(content, encoding="utf-8")

    def _write_json(self, name: str, payload: Any) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / name).write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    def _message(self, message_type: str, payload: dict[str, Any]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        with (self.root / "messages.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(
                json.dumps(
                    {
                        "ts": utc_now(),
                        "type": message_type,
                        "project_id": self.project_id,
                        "payload": payload,
                    },
                    sort_keys=True,
                )
                + "\n"
            )
