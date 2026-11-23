from __future__ import annotations

import json
from pathlib import Path

from llm_startup.models import HandoffEnvelope


def validate_handoff(payload: dict) -> HandoffEnvelope:
    envelope = HandoffEnvelope.from_dict(payload)
    envelope.validate()
    return envelope


def append_handoff(path: Path, envelope: HandoffEnvelope) -> None:
    envelope.validate()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(envelope.to_dict(), sort_keys=True) + "\n")


def detect_decision_conflicts(envelopes: list[HandoffEnvelope]) -> list[dict[str, str]]:
    seen: dict[str, HandoffEnvelope] = {}
    conflicts: list[dict[str, str]] = []
    for envelope in envelopes:
        for decision in envelope.decisions:
            previous = seen.get(decision.id)
            if previous is None:
                seen[decision.id] = envelope
                continue
            previous_decision = next(d for d in previous.decisions if d.id == decision.id)
            if previous_decision.summary != decision.summary:
                conflicts.append(
                    {
                        "decision_id": decision.id,
                        "first_sender": previous.sender,
                        "second_sender": envelope.sender,
                        "first_summary": previous_decision.summary,
                        "second_summary": decision.summary,
                    }
                )
    return conflicts
