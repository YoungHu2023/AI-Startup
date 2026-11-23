from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from llm_startup.evals import (
    evaluate_spec,
    load_mini_projects,
    match_mini_project,
    resolve_project,
    write_eval_result,
    write_eval_summary,
)
from llm_startup.models import utc_now
from llm_startup.paths import configured_workspace_root, ensure_base_dirs


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate improvement proposal scaffolds.")
    parser.add_argument("--run-id")
    parser.add_argument("--project-id")
    parser.add_argument("--project-root")
    parser.add_argument("--eval-id")
    parser.add_argument("--run-tests", action="store_true")
    args = parser.parse_args()

    workspace_root = _workspace_root()
    ensure_base_dirs(workspace_root)
    project_id, project_root, request = resolve_project(
        run_id=args.run_id,
        project_id=args.project_id,
        project_root=args.project_root,
        workspace=workspace_root,
    )
    specs = load_mini_projects()
    spec = match_mini_project(specs, request, args.eval_id)
    result = evaluate_spec(project_id, project_root, spec, args.run_tests)

    eval_root = workspace_root / "company" / "evals" / project_id
    eval_path = write_eval_result(eval_root, spec, result)
    summary_path = write_eval_summary(eval_root, spec, result, request, project_root)
    trace_path = _write_trace_review(eval_root, project_root)

    study_root = workspace_root / "company" / "study_room"
    proposal_root = study_root / "proposals" / project_id
    prompt_path = _write_prompt_proposal(proposal_root, project_id, request, eval_path, summary_path, trace_path)
    skill_path = _write_skill_proposal(proposal_root, project_id, request, eval_path, summary_path, trace_path)
    backlog_path = _update_backlog(study_root / "harness_backlog.json", project_id, result)
    retro_path = _write_retrospective(study_root, project_id)

    payload = {
        "project_id": project_id,
        "eval": str(eval_path),
        "summary": str(summary_path),
        "trace_review": str(trace_path),
        "prompt_proposal": str(prompt_path),
        "skill_proposal": str(skill_path),
        "backlog": str(backlog_path),
        "retrospective": str(retro_path),
    }
    print(json.dumps(payload))


def _write_trace_review(output_root: Path, project_root: Path) -> Path:
    counts: dict[str, int] = {}
    events_path = project_root / "traces" / "events.jsonl"
    if events_path.exists():
        for line in events_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            event_type = str(event.get("type", "unknown"))
            counts[event_type] = counts.get(event_type, 0) + 1
    payload = {
        "project_root": str(project_root),
        "event_counts": counts,
        "total_events": sum(counts.values()),
        "reviewed_at": utc_now(),
    }
    output_root.mkdir(parents=True, exist_ok=True)
    path = output_root / "trace_review.json"
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path


def _workspace_root() -> Path:
    return configured_workspace_root()


def _write_prompt_proposal(
    proposal_root: Path,
    project_id: str,
    request: str | None,
    eval_path: Path,
    summary_path: Path,
    trace_path: Path,
) -> Path:
    proposal_root.mkdir(parents=True, exist_ok=True)
    content = [
        "# Prompt Change Proposals",
        "",
        "Status: not_run",
        "",
        f"Project: `{project_id}`",
        f"Request: {request or 'unknown'}",
        "",
        "Evidence:",
        f"- {eval_path}",
        f"- {summary_path}",
        f"- {trace_path}",
        "",
        "Proposed change:",
        "- None yet. Review eval findings and trace review before proposing edits.",
        "",
        "Rollback plan:",
        "- Revert prompt file changes via Git if a proposal is approved later.",
        "",
    ]
    path = proposal_root / "prompt_change_proposals.md"
    path.write_text("\n".join(content), encoding="utf-8")
    return path


def _write_skill_proposal(
    proposal_root: Path,
    project_id: str,
    request: str | None,
    eval_path: Path,
    summary_path: Path,
    trace_path: Path,
) -> Path:
    proposal_root.mkdir(parents=True, exist_ok=True)
    content = [
        "# Skill Change Proposals",
        "",
        "Status: not_run",
        "",
        f"Project: `{project_id}`",
        f"Request: {request or 'unknown'}",
        "",
        "Evidence:",
        f"- {eval_path}",
        f"- {summary_path}",
        f"- {trace_path}",
        "",
        "Proposed change:",
        "- None yet. Review eval findings and trace review before proposing edits.",
        "",
        "Rollback plan:",
        "- Revert skill file changes via Git if a proposal is approved later.",
        "",
    ]
    path = proposal_root / "skill_change_proposals.md"
    path.write_text("\n".join(content), encoding="utf-8")
    return path


def _update_backlog(path: Path, project_id: str, result: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    items = []
    if path.exists():
        try:
            items = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            items = []
    item_id = f"backlog_{project_id}"
    if any(item.get("id") == item_id for item in items if isinstance(item, dict)):
        return path
    summary = "Review eval results and propose improvements."
    if getattr(result, "status", None) == "failed":
        summary = "Address failed eval artifacts or tests before proposing improvements."
    items.append(
        {
            "id": item_id,
            "title": summary,
            "status": "open",
            "project_id": project_id,
            "created_at": utc_now(),
        }
    )
    path.write_text(json.dumps(items, indent=2) + "\n", encoding="utf-8")
    return path


def _write_retrospective(study_root: Path, project_id: str) -> Path:
    sources_path = study_root / "source_index.json"
    sources = []
    if sources_path.exists():
        try:
            payload = json.loads(sources_path.read_text(encoding="utf-8"))
            sources = payload.get("sources", [])
        except json.JSONDecodeError:
            sources = []
    content = [
        "# Study Room Retrospective",
        "",
        f"Project: `{project_id}`",
        f"Generated: {utc_now()}",
        "",
        "Sources reviewed:",
    ]
    if sources:
        for item in sources:
            title = item.get("title", "source")
            path = item.get("path", "")
            content.append(f"- {title} ({path})")
    else:
        content.append("- None recorded.")
    content.append("")
    content.append("Notes:")
    content.append("- Summarize reusable patterns and file them as skill proposals after review.")
    content.append("")
    path = study_root / f"retrospective_{project_id}.md"
    path.write_text("\n".join(content), encoding="utf-8")
    return path


if __name__ == "__main__":
    main()
