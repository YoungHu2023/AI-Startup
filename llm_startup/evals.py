from __future__ import annotations

import argparse
import json
import re
import shlex
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from llm_startup.allowlists import load_allowlists
from llm_startup.models import utc_now
from llm_startup.paths import CONFIGS, EVALS, configured_workspace_root, ensure_base_dirs
from llm_startup.provider import ProviderRoster
from llm_startup.state import SQLiteRunState


EvalStatus = Literal["passed", "failed", "not_run"]


def _merge_prefixes(
    base: list[tuple[str, ...]],
    extras: list[tuple[str, ...]],
) -> list[tuple[str, ...]]:
    seen: set[tuple[str, ...]] = set()
    merged: list[tuple[str, ...]] = []
    for prefix in list(base) + list(extras):
        if prefix in seen:
            continue
        seen.add(prefix)
        merged.append(prefix)
    return merged

ALLOWED_TEST_PREFIXES: list[tuple[str, ...]] = _merge_prefixes(
    load_allowlists().command_prefixes,
    [("pytest",), ("npm", "run", "build")],
)


@dataclass(frozen=True)
class MiniProjectSpec:
    id: str
    title: str
    request: str
    expected_artifacts: list[str]
    required_tests: list[str]
    grader: str

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "MiniProjectSpec":
        return cls(
            id=str(data["id"]),
            title=str(data["title"]),
            request=str(data["request"]),
            expected_artifacts=list(data.get("expected_artifacts", [])),
            required_tests=list(data.get("required_tests", [])),
            grader=str(data.get("grader", "artifact_presence")),
        )


@dataclass
class EvalResult:
    project_id: str
    eval_id: str
    status: EvalStatus
    checked_at: str
    missing_artifacts: list[str] = field(default_factory=list)
    test_results: list[dict[str, str]] = field(default_factory=list)
    accuracy_score: float | None = None
    hallucination_risk: str | None = None
    llm_judge: dict[str, Any] | None = None
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "project_id": self.project_id,
            "eval_id": self.eval_id,
            "status": self.status,
            "checked_at": self.checked_at,
            "missing_artifacts": self.missing_artifacts,
            "test_results": self.test_results,
            "accuracy_score": self.accuracy_score,
            "hallucination_risk": self.hallucination_risk,
            "llm_judge": self.llm_judge,
            "notes": self.notes,
        }


def load_mini_projects(evals_root: Path = EVALS) -> list[MiniProjectSpec]:
    mini_root = evals_root / "mini_projects"
    if not mini_root.exists():
        return []
    specs: list[MiniProjectSpec] = []
    for path in sorted(mini_root.glob("*.json")):
        specs.append(MiniProjectSpec.from_dict(json.loads(path.read_text(encoding="utf-8"))))
    return specs


def match_mini_project(
    specs: list[MiniProjectSpec], request: str | None, eval_id: str | None = None
) -> MiniProjectSpec:
    if not specs:
        raise ValueError("no mini-project specs available")
    if eval_id:
        match = next((spec for spec in specs if spec.id == eval_id), None)
        if match is None:
            raise ValueError(f"unknown eval id: {eval_id}")
        return match
    if request:
        lowered = request.lower()
        if "react" in lowered and "fastapi" in lowered:
            match = _find_spec(specs, "react_fastapi_todo")
            if match:
                return match
        if "fastapi" in lowered:
            match = _find_spec(specs, "fastapi_crud_basic")
            if match:
                return match
        if "react" in lowered:
            match = _find_spec(specs, "react_component_basic")
            if match:
                return match
        if "hello" in lowered:
            match = _find_spec(specs, "py_cli_hello_world")
            if match:
                return match
        if "todo" in lowered:
            match = _find_spec(specs, "py_cli_todo_json")
            if match:
                return match
    return specs[0]


def resolve_project(
    *,
    run_id: str | None,
    project_id: str | None,
    project_root: str | None,
    workspace: Path | None = None,
) -> tuple[str, Path, str | None]:
    workspace_root = workspace or _workspace_root()
    projects_root = workspace_root / "projects"
    ensure_base_dirs(workspace_root)
    request = None
    if project_root:
        root = Path(project_root).resolve()
        if project_id is None:
            project_id = root.name
        request = _request_from_brief(root)
        return project_id, root, request
    state = SQLiteRunState(workspace_root / "company" / "runs.db")
    if run_id:
        run = state.get_run(run_id)
        if run is None:
            raise ValueError(f"run not found: {run_id}")
        request = run.get("request")
        project_id = run["project_id"]
        return project_id, projects_root / project_id, request
    if project_id:
        root = projects_root / project_id
        request = _request_from_brief(root)
        return project_id, root, request
    raise ValueError("run-id, project-id, or project-root is required")


def evaluate_spec(
    project_id: str,
    project_root: Path,
    spec: MiniProjectSpec,
    run_tests: bool,
    completion_fn: Any | None = None,
) -> EvalResult:
    missing = [path for path in spec.expected_artifacts if not (project_root / path).exists()]
    notes: list[str] = []
    test_results: list[dict[str, str]] = []
    if run_tests and spec.required_tests:
        for command in spec.required_tests:
            test_results.append(_run_test(command, project_root))
    elif spec.required_tests:
        notes.append("Tests not run. Use --run-tests to execute.")
    status: EvalStatus = "passed"
    if missing:
        status = "failed"
    elif any(result["status"] == "failed" for result in test_results):
        status = "failed"
    elif spec.required_tests and not run_tests:
        status = "not_run"
    result = EvalResult(
        project_id=project_id,
        eval_id=spec.id,
        status=status,
        checked_at=utc_now(),
        missing_artifacts=missing,
        test_results=test_results,
        notes=notes,
    )
    judge = judge_with_llm(project_id, project_root, spec, result, completion_fn=completion_fn)
    result.llm_judge = judge
    result.accuracy_score = float(judge["accuracy_score"])
    result.hallucination_risk = str(judge["hallucination_risk"])
    if judge.get("passed") is False:
        result.status = "failed"
    return result


def write_eval_result(output_root: Path, spec: MiniProjectSpec, result: EvalResult) -> Path:
    output_root.mkdir(parents=True, exist_ok=True)
    payload = {
        **result.to_dict(),
        "spec": {
            "id": spec.id,
            "title": spec.title,
            "request": spec.request,
            "expected_artifacts": spec.expected_artifacts,
            "required_tests": spec.required_tests,
            "grader": spec.grader,
        },
    }
    path = output_root / f"eval_{spec.id}.json"
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path


def write_eval_summary(
    output_root: Path,
    spec: MiniProjectSpec,
    result: EvalResult,
    request: str | None,
    project_root: Path,
) -> Path:
    summary = [
        "# Eval Summary",
        "",
        f"Project: `{result.project_id}`",
        f"Eval: `{spec.id}` - {spec.title}",
        f"Status: `{result.status}`",
        "",
        f"Request: {request or spec.request}",
        "",
    ]
    if result.missing_artifacts:
        summary.append("Missing artifacts:")
        summary.extend(f"- {item}" for item in result.missing_artifacts)
        summary.append("")
    if result.test_results:
        summary.append("Test results:")
        for test in result.test_results:
            summary.append(f"- {test['command']}: {test['status']}")
        summary.append("")
    if result.notes:
        summary.append("Notes:")
        summary.extend(f"- {note}" for note in result.notes)
        summary.append("")
    if result.llm_judge:
        summary.append("LLM judge:")
        summary.append(f"- Model: `{result.llm_judge['model']}`")
        summary.append(f"- Accuracy score: {result.accuracy_score}")
        summary.append(f"- Hallucination risk: `{result.hallucination_risk}`")
        for finding in result.llm_judge.get("findings", []):
            summary.append(f"- {finding}")
        summary.append("")
    summary.append(f"Project root: {project_root}")
    path = output_root / "eval_summary.md"
    path.write_text("\n".join(summary) + "\n", encoding="utf-8")
    return path


def judge_with_llm(
    project_id: str,
    project_root: Path,
    spec: MiniProjectSpec,
    result: EvalResult,
    completion_fn: Any | None = None,
) -> dict[str, Any]:
    provider = ProviderRoster.from_json(CONFIGS / "models.json").default()
    prompt = _judge_prompt(project_id, project_root, spec, result)
    if completion_fn is None:
        from litellm import completion

        completion_fn = completion
    response = completion_fn(
        model=provider.litellm_model(provider.default_model),
        api_key=provider.api_key,
        base_url=provider.base_url,
        temperature=0,
        max_tokens=900,
        response_format={"type": "json_object"},
        messages=[
            {
                "role": "system",
                "content": (
                    "You are an independent evaluator for generated software projects. "
                    "Judge semantic correctness against the requested mini-project and evidence. "
                    "Return only JSON."
                ),
            },
            {"role": "user", "content": prompt},
        ],
    )
    content = response.choices[0].message.content
    payload = _parse_judge_json(str(content))
    accuracy_score = max(0.0, min(1.0, float(payload.get("accuracy_score", 0.0))))
    hallucination_risk = str(payload.get("hallucination_risk", "high")).lower()
    if hallucination_risk not in {"low", "medium", "high"}:
        hallucination_risk = "high"
    findings = payload.get("findings", [])
    if not isinstance(findings, list):
        findings = [str(findings)]
    return {
        "project_id": project_id,
        "eval_id": spec.id,
        "evaluated_model": _evaluated_model(project_root),
        "provider": provider.name,
        "model": provider.default_model,
        "litellm_model": provider.litellm_model(provider.default_model),
        "accuracy_score": accuracy_score,
        "hallucination_risk": hallucination_risk,
        "passed": accuracy_score >= 0.75 and hallucination_risk != "high",
        "findings": [str(item) for item in findings],
        "raw_response": payload,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a mini-project evaluation.")
    parser.add_argument("--run-id")
    parser.add_argument("--project-id")
    parser.add_argument("--project-root")
    parser.add_argument("--eval-id")
    parser.add_argument("--run-tests", action="store_true")
    args = parser.parse_args()

    workspace_root = _workspace_root()
    project_id, project_root, request = resolve_project(
        run_id=args.run_id,
        project_id=args.project_id,
        project_root=args.project_root,
        workspace=workspace_root,
    )
    specs = load_mini_projects(EVALS)
    spec = match_mini_project(specs, request, args.eval_id)
    result = evaluate_spec(
        project_id,
        project_root,
        spec,
        args.run_tests,
    )

    output_root = workspace_root / "company" / "evals" / project_id
    write_eval_result(output_root, spec, result)
    write_eval_summary(output_root, spec, result, request, project_root)
    print(json.dumps(result.to_dict()))


def _find_spec(specs: list[MiniProjectSpec], spec_id: str) -> MiniProjectSpec | None:
    return next((spec for spec in specs if spec.id == spec_id), None)


def _workspace_root() -> Path:
    return configured_workspace_root()


def _request_from_brief(project_root: Path) -> str | None:
    brief_path = project_root / "brief" / "product_brief.md"
    if not brief_path.exists():
        return None
    for line in brief_path.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^Request:\s*(.+)$", line.strip())
        if match:
            return match.group(1).strip()
    return None


def _judge_prompt(
    project_id: str,
    project_root: Path,
    spec: MiniProjectSpec,
    result: EvalResult,
) -> str:
    evidence = {
        "project_id": project_id,
        "eval_spec": {
            "id": spec.id,
            "title": spec.title,
            "request": spec.request,
            "expected_artifacts": spec.expected_artifacts,
            "required_tests": spec.required_tests,
            "grader": spec.grader,
        },
        "deterministic_result": {
            "status": result.status,
            "missing_artifacts": result.missing_artifacts,
            "test_results": [
                {
                    "command": item.get("command"),
                    "status": item.get("status"),
                    "output_excerpt": str(item.get("output", ""))[-1200:],
                }
                for item in result.test_results
            ],
        },
        "project_evidence": _project_evidence(project_root, spec.expected_artifacts),
    }
    return (
        "Evaluate whether the generated software satisfies the mini-project request. "
        "Do not reward missing artifacts, generic boilerplate, unsupported release claims, or files "
        "that exist but do not implement the requested behavior.\n\n"
        "Return JSON with exactly these keys:\n"
        "- accuracy_score: number from 0 to 1\n"
        "- hallucination_risk: one of low, medium, high\n"
        "- findings: array of short strings explaining the score\n\n"
        f"Evidence:\n{json.dumps(evidence, indent=2)}"
    )


def _project_evidence(project_root: Path, expected_artifacts: list[str]) -> dict[str, str]:
    evidence_paths = list(dict.fromkeys(
        expected_artifacts
        + [
            "brief/product_brief.md",
            "brief/acceptance_criteria.json",
            "tests/qa_checks.json",
            "tests/test_report.md",
            "tests/acceptance_report.json",
            "release/accuracy_metrics.json",
            "release/release_gate.json",
            "release/ceo_status.md",
        ]
    ))
    evidence: dict[str, str] = {}
    for relative_path in evidence_paths:
        path = project_root / relative_path
        if path.exists() and path.is_file():
            evidence[relative_path] = path.read_text(encoding="utf-8", errors="replace")[:4000]
        else:
            evidence[relative_path] = "<missing>"
    return evidence


def _parse_judge_json(content: str) -> dict[str, Any]:
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", content, flags=re.DOTALL)
        if not match:
            raise ValueError(f"LLM judge did not return JSON: {content[:200]}") from None
        parsed = json.loads(match.group(0))
    if not isinstance(parsed, dict):
        raise ValueError("LLM judge JSON must be an object")
    return parsed


def _evaluated_model(project_root: Path) -> dict[str, Any] | None:
    for relative_path in [
        "traces/implementation_generation.json",
        "traces/agents_sdk_run.json",
    ]:
        path = project_root / relative_path
        if not path.exists():
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        return {
            "trace": relative_path,
            "provider": payload.get("provider"),
            "model": payload.get("model"),
            "litellm_model": payload.get("litellm_model"),
        }
    return None


def _run_test(command: str, cwd: Path) -> dict[str, str]:
    try:
        args = shlex.split(command)
    except ValueError as exc:
        return {"command": command, "status": "skipped", "output": f"parse error: {exc}"}
    if not args:
        return {"command": command, "status": "skipped", "output": "empty command"}
    if not any(tuple(args[: len(prefix)]) == prefix for prefix in ALLOWED_TEST_PREFIXES):
        return {"command": command, "status": "skipped", "output": "command not allowlisted"}
    try:
        completed = subprocess.run(
            args,
            cwd=cwd,
            text=True,
            capture_output=True,
            timeout=120,
            check=False,
        )
    except FileNotFoundError:
        return {"command": command, "status": "skipped", "output": "command not available"}
    output = f"$ {command}\n{completed.stdout}\n{completed.stderr}"
    status = "passed" if completed.returncode == 0 else "failed"
    return {"command": command, "status": status, "output": output}


if __name__ == "__main__":
    main()
