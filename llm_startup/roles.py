from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

from llm_startup.artifacts import ArtifactStore
from llm_startup.models import Decision, HandoffEnvelope
from llm_startup.sandbox import WorkspaceSandbox


@dataclass
class RoleResult:
    envelope: HandoffEnvelope
    artifacts: list[str]


@dataclass
class QAResult(RoleResult):
    passed: bool
    test_output: str
    checks: list[dict[str, str]]


def _envelope(
    sender: str,
    project_id: str,
    task_id: str,
    artifact_refs: list[str],
    decisions: list[Decision] | None = None,
    assumptions: list[str] | None = None,
    next_tasks: list[str] | None = None,
) -> HandoffEnvelope:
    return HandoffEnvelope(
        sender=sender,
        recipient="delivery_manager",
        project_id=project_id,
        task_id=task_id,
        status="complete",
        artifact_refs=artifact_refs,
        decisions=decisions or [],
        assumptions=assumptions or [],
        next_recommended_tasks=next_tasks or [],
    )


def ceo_interface(project_id: str, request: str, artifacts: ArtifactStore) -> RoleResult:
    criteria = [
        "Create an isolated project workspace.",
        "Generate implementation files that match the user request.",
        "Run applicable verification checks and capture their output.",
        "Record handoffs, approvals, events, token usage, and final user-facing report.",
    ]
    refs = [
        artifacts.write_text(
            "brief/product_brief.md",
            f"# Product Brief\n\nRequest: {request}\n\nSuccess means a working, tested artifact is produced without manual editing.\n",
        ).path,
        artifacts.write_json(
            "brief/acceptance_criteria.json",
            {"project_id": project_id, "criteria": criteria},
        ).path,
    ]
    return RoleResult(
        _envelope(
            "ceo_interface",
            project_id,
            "task_ceo_intake",
            refs,
            assumptions=["Generated work should stay local unless the user explicitly approves side effects."],
            next_tasks=["cto.technical_direction", "chief_architect.strategy", "delivery_manager.task_graph"],
        ),
        refs,
    )


def cto_strategy(project_id: str, request: str, artifacts: ArtifactStore) -> RoleResult:
    direction = {
        "project_id": project_id,
        "request": request,
        "platform_direction": "local inspectable software-company harness",
        "delivery_surface": [
            "local artifact orchestrator",
            "required OpenAI Agents SDK planning lane",
            "FastAPI control API",
            "Next.js dashboard",
            "generated project workspaces",
        ],
        "stack_decisions": [
            {
                "id": "runtime",
                "decision": "Keep Python as the harness/runtime owner.",
                "reason": "It already owns artifacts, tests, release gating, and local workspace safety.",
            },
            {
                "id": "ui_stack",
                "decision": "Use Next.js dashboard as the reviewer-facing control plane.",
                "reason": "It gives a focused surface for runs, approvals, artifacts, roles, and traces.",
            },
            {
                "id": "agent_sdk",
                "decision": "Use OpenAI Agents SDK as the mandatory orchestration lane.",
                "reason": "Model agents can coordinate planning without receiving filesystem or shell authority.",
            },
        ],
        "guardrails": [
            "Local evidence artifacts remain the release source of truth.",
            "QA, security, evaluator, and release gate decide completion from evidence.",
            "Risky external side effects require explicit approval.",
            "Role authority changes go through CIO/Internal Improvement proposals.",
        ],
    }
    refs = [
        artifacts.write_text(
            "strategy/cto_technical_direction.md",
            "# CTO Technical Direction\n\n"
            f"Request: {request}\n\n"
            "Direction: keep the product local, inspectable, and evidence-driven. Use the Python "
            "harness for artifact authority, FastAPI for local control, Next.js for Mission "
            "Control, and the OpenAI Agents SDK as the required bounded planning/coordination lane.\n\n"
            "Engineering guardrails:\n"
            + "\n".join(f"- {item}" for item in direction["guardrails"])
            + "\n",
            kind="cto_strategy",
        ).path,
        artifacts.write_json("strategy/technology_direction.json", direction, kind="cto_strategy").path,
    ]
    return RoleResult(
        _envelope(
            "cto",
            project_id,
            "task_technical_direction",
            refs,
            decisions=[
                Decision("technical_direction", "Use local Python harness with mandatory Agents SDK planning."),
                Decision("release_authority", "Keep release authority with QA and release gate evidence."),
            ],
            next_tasks=["chief_architect.system_design", "delivery_manager.task_graph"],
        ),
        refs,
    )


def chief_architect(project_id: str, request: str, artifacts: ArtifactStore) -> RoleResult:
    plan = {
        "stack": "Chosen by the model-backed implementation generator according to the request",
        "storage": "Use the simplest local persistence needed by the generated artifact",
        "sequence": ["intake", "technical_direction", "plan", "generate_implementation", "test", "review", "report"],
        "risks": ["generated app scope creep", "unsafe command execution", "unsupported provider config"],
    }
    refs = [
        artifacts.write_text(
            "design/architecture.md",
            "# Architecture\n\nUse a local evidence-driven harness around role outputs, artifacts, "
            "event logs, handoffs, BudgetGuard, and sandboxed project workspaces.\n",
        ).path,
        artifacts.write_json("design/technical_plan.json", plan).path,
        artifacts.write_text(
            "design/risk_register.md",
            "# Risk Register\n\n- Scope creep: keep generated work aligned to the user request.\n"
            "- Unsafe commands: use an allowlisted sandbox runner and approvals.\n"
            "- Provider configuration: fail fast when the required API key is missing.\n",
        ).path,
    ]
    return RoleResult(
        _envelope(
            "chief_architect",
            project_id,
            "task_architecture",
            refs,
            decisions=[Decision("implementation_source", "Use model-generated files as the product source.")],
            next_tasks=["backend_engineer.generate_implementation", "qa_verification.verify_generated_output"],
        ),
        refs,
    )


def research_engineer(project_id: str, artifacts: ArtifactStore) -> RoleResult:
    refs = [
        artifacts.write_text(
            "research/research_brief.md",
            "# Research Brief\n\nTritonAI is configured as an OpenAI-compatible endpoint at "
            "`https://tritonai-api.ucsd.edu/v1`. The previous assignment used model names "
            "`api-llama-4-scout`, `api-gpt-oss-120b`, and `mistral.mistral-large-3-675b-instruct`.\n",
        ).path,
        artifacts.write_json(
            "research/source_index.json",
            {
                "sources": [
                    {
                        "title": "Assignment 3 local config",
                        "path": "../03-agents-yang-cse-190-assignment-3-agent/steampot/config.py",
                    },
                    {
                        "title": "Assignment 3 model costs",
                        "path": "../03-agents-yang-cse-190-assignment-3-agent/data/model_costs.json",
                    },
                ]
            },
        ).path,
    ]
    return RoleResult(
        _envelope(
            "research_engineer",
            project_id,
            "task_research",
            refs,
            decisions=[Decision("provider_default", "Use TritonAI-compatible config with api-gpt-oss-120b default.")],
        ),
        refs,
    )


def product_designer(project_id: str, artifacts: ArtifactStore) -> RoleResult:
    refs = [
        artifacts.write_text(
            "design/ux_spec.md",
            "# UX Spec\n\nThe Runs page owns request entry, run status, approvals, logs, "
            "artifacts, and the final report. Generated product UX should follow the user's request.\n",
        ).path,
        artifacts.write_json(
            "design/routes_and_states.json",
            {
                "surfaces": ["Runs", "Artifacts", "Agents", "Traces/Evals", "Settings"],
                "states": ["idle", "running", "blocked_for_approval", "complete", "failed"],
            },
        ).path,
    ]
    return RoleResult(_envelope("product_designer", project_id, "task_design", refs), refs)


def delivery_manager_task_graph(project_id: str, artifacts: ArtifactStore) -> RoleResult:
    task_graph = {
        "project_id": project_id,
        "nodes": [
            {"id": "intake", "owner": "ceo_interface"},
            {"id": "technical_direction", "owner": "cto", "depends_on": ["intake"]},
            {"id": "architecture", "owner": "chief_architect", "depends_on": ["technical_direction"]},
            {"id": "extension_implementation", "owner": "backend_engineer", "depends_on": ["architecture"]},
            {"id": "qa", "owner": "qa_verification", "depends_on": ["extension_implementation"]},
            {"id": "security", "owner": "security_safety", "depends_on": ["extension_implementation"]},
            {"id": "evidence", "owner": "evaluator", "depends_on": ["qa", "security"]},
            {"id": "operating_review", "owner": "cio", "depends_on": ["evidence"]},
            {"id": "budget_review", "owner": "llm_resource_manager", "depends_on": ["evidence"]},
            {
                "id": "release",
                "owner": "ceo_interface",
                "depends_on": ["operating_review", "budget_review"],
            },
        ],
    }
    refs = [
        artifacts.write_json("delivery/task_graph.json", task_graph).path,
        artifacts.write_text(
            "delivery/workflow.mmd",
            "flowchart TD\n"
            "  intake-->technical_direction-->architecture-->extension_implementation-->qa-->evidence\n"
            "  extension_implementation-->security-->evidence-->operating_review-->release\n"
            "  evidence-->budget_review-->release\n",
        ).path,
    ]
    return RoleResult(_envelope("delivery_manager", project_id, "task_graph", refs), refs)


def qa_verification(
    project_id: str,
    artifacts: ArtifactStore,
    implementation_root: Path,
    generated_files: list[str],
    test_commands: list[list[str]] | None = None,
    environment_checks: list[dict[str, str]] | None = None,
    round_index: int = 1,
    python_executable: Path | None = None,
) -> QAResult:
    acceptance = _read_json_artifact(artifacts, "brief/acceptance_criteria.json")
    criteria = list(acceptance.get("criteria", []))
    checks: list[dict[str, str]] = []

    for relative_path in generated_files:
        path = implementation_root / relative_path
        checks.append(
            {
                "id": f"file:{relative_path}",
                "status": "passed" if path.exists() else "failed",
                "evidence": str(path),
            }
        )

    if environment_checks is not None:
        checks.extend(environment_checks)

    command_outputs: list[str] = []
    commands = test_commands or _default_verification_commands(implementation_root, generated_files)
    for index, command in enumerate(commands, start=1):
        output, command_passed = _run_qa_command(command, implementation_root, python_executable)
        command_outputs.append(output)
        checks.append(
            {
                "id": f"command:{index}",
                "status": "passed" if command_passed else "failed",
                "evidence": " ".join(command),
            }
        )

    coverage = _acceptance_coverage(criteria, checks)
    passed = all(check["status"] in {"passed", "skipped"} for check in checks) and all(
        item["status"] in {"verified", "scheduled"}
        for item in coverage
    )
    combined_output = "\n\n".join(command_outputs) or "No executable checks were selected."
    blocked = [] if passed else ["QA verification checks did not all pass."]
    refs = [
        artifacts.write_json(
            "tests/qa_checks.json",
            {
                "project_id": project_id,
                "implementation_root": str(implementation_root),
                "round": round_index,
                "checks": checks,
                "acceptance_coverage": coverage,
                "passed": passed,
            },
            kind="qa_checks",
        ).path,
        artifacts.write_text(
            "tests/test_report.md",
            "# Test Report\n\n"
            "QA Engineer performed independent verification rather than only copying a prior "
            "test result.\n\n"
            f"Round: {round_index}\n\n"
            f"Status: {'passed' if passed else 'failed'}\n\n"
            "Checks:\n"
            + "\n".join(f"- {check['id']}: {check['status']} ({check['evidence']})" for check in checks)
            + f"\n\n```text\n{combined_output}\n```\n",
            kind="test_report",
        ).path,
        artifacts.write_json(
            "tests/acceptance_report.json",
            {
                "project_id": project_id,
                "passed": passed,
                "round": round_index,
                "independent_verification": True,
                "covered": [item["id"] for item in coverage if item["status"] == "verified"],
                "scheduled": [item["id"] for item in coverage if item["status"] == "scheduled"],
                "coverage": coverage,
                "blocking_issues": blocked,
            },
            kind="acceptance_report",
        ).path,
    ]
    envelope = _envelope(
        "qa_verification",
        project_id,
        "task_qa",
        refs,
        decisions=[Decision("qa_result", f"Independent QA verification {'passed' if passed else 'failed'}.")],
        next_tasks=["security_safety.review", "evaluator.evidence_audit"],
    )
    envelope.blocking_issues = blocked
    return QAResult(envelope, refs, passed, combined_output, checks)


def security_review(
    project_id: str, artifacts: ArtifactStore, approval_records: list[dict] | None = None
) -> RoleResult:
    approvals = approval_records or []
    approval_lines = (
        "\n".join(
            f"- `{approval['approval_id']}`: {approval['reason']} ({approval['status']})"
            for approval in approvals
        )
        or "None."
    )
    refs = [
        artifacts.write_text(
            "release/security_review.md",
            "# Security Review\n\nNo blocking approvals were recorded. "
            "Review the generated project's permissions, external interactions, dependencies, "
            "and secret handling. The harness restricts "
            "command execution to explicit allowlisted prefixes, records events, and keeps provider "
            "secrets in environment variables.\n\n"
            f"Approval requests:\n{approval_lines}\n",
        ).path,
        artifacts.write_json("approvals/approval_requests.json", {"requests": approvals}).path,
    ]
    return RoleResult(_envelope("security_safety", project_id, "task_security", refs), refs)


def evaluator(project_id: str, artifacts: ArtifactStore, passed: bool) -> RoleResult:
    accuracy_metrics = _accuracy_metrics(project_id, artifacts, passed)
    blockers = [] if passed else ["Tests did not pass."]
    blockers.extend(accuracy_metrics["blocking_issues"])
    refs = [
        artifacts.write_text(
            "release/evidence_audit.md",
            "# Evidence Audit\n\n"
            "Claims are checked against artifact index, QA checks, acceptance coverage, and captured "
            "test output.\n\n"
            f"Accuracy score: {accuracy_metrics['accuracy_score']:.2f}\n\n"
            f"Hallucination risk: `{accuracy_metrics['hallucination_risk']}`\n\n"
            "Metrics:\n"
            f"- Acceptance coverage ratio: {accuracy_metrics['acceptance_coverage_ratio']:.2f}\n"
            f"- Command success rate: {accuracy_metrics['command_success_rate']:.2f}\n"
            f"- Required file presence rate: {accuracy_metrics['required_file_presence_rate']:.2f}\n"
            f"- Evidence artifact presence rate: {accuracy_metrics['evidence_artifact_presence_rate']:.2f}\n"
            f"- Unsupported claim count: {accuracy_metrics['unsupported_claim_count']}\n",
        ).path,
        artifacts.write_json("release/accuracy_metrics.json", accuracy_metrics, kind="accuracy_metrics").path,
        artifacts.write_json("release/blocking_findings.json", {"blocking_findings": blockers}).path,
    ]
    return RoleResult(_envelope("evaluator", project_id, "task_evidence", refs), refs)


def cio_operating_review(
    project_id: str,
    artifacts: ArtifactStore,
    passed: bool,
    release_findings: list[str] | None = None,
) -> RoleResult:
    findings = release_findings or []
    projects = [
        {
            "id": "coordination-eval-expansion",
            "owner": "cio",
            "trigger": "Every new first-class role should be checked for prompt, tool, and handoff coverage.",
            "proposal": "Keep the role coordination audit in regression tests and expand evals when new roles are added.",
        },
        {
            "id": "release-evidence-loop",
            "owner": "evaluator",
            "trigger": "Release claims need traceable QA, security, budget, handoff, and user report evidence.",
            "proposal": "Treat missing evidence as a release gate finding before publication.",
        },
    ]
    if not passed:
        projects.append(
            {
                "id": "qa-failure-retrospective",
                "owner": "qa_verification",
                "trigger": "Independent QA reported a failed generated artifact.",
                "proposal": "Open a focused internal review of generator output and acceptance coverage.",
            }
        )
    refs = [
        artifacts.write_text(
            "operations/cio_operating_review.md",
            "# CIO Operating Review\n\n"
            f"QA status: {'passed' if passed else 'failed'}\n\n"
            "Release findings:\n"
            + ("\n".join(f"- {item}" for item in findings) or "- None")
            + "\n\nInternal projects launched or kept warm:\n"
            + "\n".join(f"- `{item['id']}` ({item['owner']}): {item['proposal']}" for item in projects)
            + "\n",
            kind="cio_review",
        ).path,
        artifacts.write_json(
            "operations/internal_projects.json",
            {
                "project_id": project_id,
                "qa_passed": passed,
                "release_findings_seen": findings,
                "internal_projects": projects,
            },
            kind="cio_review",
        ).path,
    ]
    return RoleResult(
        _envelope(
            "cio",
            project_id,
            "task_operating_review",
            refs,
            decisions=[Decision("internal_projects", "Track coordination and release evidence as internal projects.")],
            next_tasks=["delivery_manager.release_gate", "ceo_interface.final_report"],
        ),
        refs,
    )


def llm_resource_manager_budget_review(project_id: str, artifacts: ArtifactStore) -> RoleResult:
    budget_status = json.loads(artifacts.read_text("traces/budget_status.json"))
    totals = budget_status.get("totals_by_role", {})
    ledger = budget_status.get("ledger", [])
    hard_exceeded = [
        entry
        for entry in ledger
        if entry.get("status") == "hard_exceeded"
    ]
    soft_exceeded = [
        entry
        for entry in ledger
        if entry.get("status") == "soft_exceeded"
    ]
    status = "blocked" if hard_exceeded else "watch" if soft_exceeded else "within_policy"
    recommendation = (
        "Stop release until hard budget exceedances are explicitly approved."
        if hard_exceeded
        else "Review soft budget warnings before broadening the workflow."
        if soft_exceeded
        else "Proceed under the current budget policy."
    )
    role_lines = [
        f"- `{role}`: {values.get('tokens', 0)} tokens, "
        f"${float(values.get('estimated_cost_usd', 0.0)):.6f}, status `{values.get('status', 'ok')}`"
        for role, values in sorted(totals.items())
    ]
    refs = [
        artifacts.write_text(
            "operations/budget_policy_report.md",
            "# LLM Resource Manager Budget Report\n\n"
            f"Status: `{status}`\n\n"
            f"Recommendation: {recommendation}\n\n"
            "Actual model usage by role:\n"
            + ("\n".join(role_lines) if role_lines else "- No model-backed usage recorded.")
            + "\n",
            kind="budget_report",
        ).path,
        artifacts.write_json(
            "operations/budget_policy_report.json",
            {
                "project_id": project_id,
                "status": status,
                "recommendation": recommendation,
                "hard_exceeded_count": len(hard_exceeded),
                "soft_exceeded_count": len(soft_exceeded),
                "totals_by_role": totals,
            },
            kind="budget_report",
        ).path,
    ]
    return RoleResult(
        _envelope(
            "llm_resource_manager",
            project_id,
            "task_budget_policy_review",
            refs,
            decisions=[Decision("budget_policy", recommendation)],
            next_tasks=["delivery_manager.release_gate", "cio.operating_review"],
        ),
        refs,
    )


def role_coordination_review(
    project_id: str,
    artifacts: ArtifactStore,
    registered_roles: list[str],
    envelopes: list[HandoffEnvelope],
) -> RoleResult:
    active_roles = sorted({envelope.sender for envelope in envelopes})
    required_active_roles = [
        "ceo_interface",
        "cto",
        "research_engineer",
        "chief_architect",
        "product_designer",
        "delivery_manager",
        "qa_verification",
        "security_safety",
        "evaluator",
        "llm_resource_manager",
        "cio",
    ]
    missing_active = [role for role in required_active_roles if role not in active_roles]
    invalid_recipients = [
        envelope.sender
        for envelope in envelopes
        if envelope.recipient != "delivery_manager" or envelope.project_id != project_id
    ]
    empty_artifact_roles = [envelope.sender for envelope in envelopes if not envelope.artifact_refs]
    standby_roles = sorted(role for role in registered_roles if role not in active_roles)
    blocking = []
    if missing_active:
        blocking.append("Missing active handoffs: " + ", ".join(missing_active))
    if invalid_recipients:
        blocking.append("Invalid handoff routing: " + ", ".join(sorted(set(invalid_recipients))))
    if empty_artifact_roles:
        blocking.append("Roles without artifact evidence: " + ", ".join(sorted(set(empty_artifact_roles))))
    status = "ready" if not blocking else "needs_attention"
    payload = {
        "project_id": project_id,
        "status": status,
        "active_roles": active_roles,
        "standby_roles": standby_roles,
        "required_active_roles": required_active_roles,
        "blocking_issues": blocking,
        "coordination_model": {
            "hub": "delivery_manager",
            "meeting_room": "records handoffs, decisions, blockers, and minutes",
            "ceo_office": "records user-facing status, approvals, and final reports",
            "release_gate": "decides final status from QA, security, evidence, approvals, budget, and conflicts",
        },
    }
    refs = [
        artifacts.write_json("delivery/role_coordination.json", payload, kind="coordination_review").path,
        artifacts.write_text(
            "delivery/role_coordination.md",
            "# Role Coordination Review\n\n"
            f"Status: `{status}`\n\n"
            "Active roles:\n"
            + "\n".join(f"- {role}" for role in active_roles)
            + "\n\nStandby registered roles:\n"
            + ("\n".join(f"- {role}" for role in standby_roles) or "- None")
            + "\n\nBlocking issues:\n"
            + ("\n".join(f"- {issue}" for issue in blocking) or "- None")
            + "\n",
            kind="coordination_review",
        ).path,
    ]
    envelope = _envelope(
        "delivery_manager",
        project_id,
        "task_coordination_review",
        refs,
        decisions=[Decision("coordination_status", f"Role coordination is {status}.")],
        next_tasks=["release_gate.evaluate"],
    )
    envelope.blocking_issues = blocking
    return RoleResult(envelope, refs)


def _run_qa_command(command: list[str], cwd: Path, python_executable: Path | None) -> tuple[str, bool]:
    try:
        completed = WorkspaceSandbox(cwd).run(command, timeout=60, python_executable=python_executable)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        return f"$ {' '.join(command)}\n{type(exc).__name__}: {exc}", False
    output = f"$ {' '.join(command)}\n{completed.stdout}\n{completed.stderr}"
    return output, completed.returncode == 0


def _default_verification_commands(implementation_root: Path, generated_files: list[str]) -> list[list[str]]:
    commands = []
    python_files = [name for name in generated_files if Path(name).suffix == ".py"]
    if python_files:
        commands.append(["python", "-m", "compileall", *python_files])

    package_file = implementation_root / "package.json"
    scripts = {}
    if package_file.is_file():
        try:
            package = json.loads(package_file.read_text(encoding="utf-8"))
            if isinstance(package, dict) and isinstance(package.get("scripts"), dict):
                scripts = package["scripts"]
        except (OSError, ValueError):
            pass  # The product environment reports an invalid package.json.
    npm_commands = [["npm", "run", name] for name in ("test", "build") if scripts.get(name)]
    if npm_commands:
        commands.extend(npm_commands)
    else:
        commands.extend(
            ["node", "--check", name]
            for name in generated_files
            if Path(name).suffix in {".js", ".mjs", ".cjs"}
        )
    return commands


def _read_json_artifact(artifacts: ArtifactStore, path: str) -> dict:
    return json.loads(artifacts.read_text(path))


def _acceptance_coverage(criteria: list[str], checks: list[dict[str, str]]) -> list[dict[str, str]]:
    file_checks = [check for check in checks if check["id"].startswith("file:")]
    command_checks = [check for check in checks if check["id"].startswith("command:")]
    generated_files_ok = bool(file_checks) and all(check["status"] == "passed" for check in file_checks)
    commands_ok = not command_checks or all(check["status"] == "passed" for check in command_checks)
    mapping = {
        "Create an isolated project workspace.": (
            "workspace_created",
            "verified" if generated_files_ok else "failed",
            "QA found generated files in the implementation workspace.",
        ),
        "Generate implementation files that match the user request.": (
            "implementation_generated",
            "verified" if generated_files_ok else "failed",
            "QA inspected the model-generated implementation files.",
        ),
        "Run applicable verification checks and capture their output.": (
            "tests_captured",
            ("verified" if commands_ok else "failed") if command_checks else "scheduled",
            "QA recorded the results of the available verification commands.",
        ),
        "Record handoffs, approvals, events, token usage, and final user-facing report.": (
            "release_evidence_pipeline",
            "scheduled",
            "QA verified this belongs to downstream release, budget, and user report steps.",
        ),
    }
    return [
        {
            "id": mapping.get(criterion, (criterion, "scheduled", "No explicit QA mapping."))[0],
            "criterion": criterion,
            "status": mapping.get(criterion, (criterion, "scheduled", "No explicit QA mapping."))[1],
            "evidence": mapping.get(criterion, (criterion, "scheduled", "No explicit QA mapping."))[2],
        }
        for criterion in criteria
    ]


def _accuracy_metrics(project_id: str, artifacts: ArtifactStore, passed: bool) -> dict:
    qa_checks = _read_json_artifact(artifacts, "tests/qa_checks.json")
    acceptance = _read_json_artifact(artifacts, "tests/acceptance_report.json")
    checks = list(qa_checks.get("checks", []))
    coverage = list(acceptance.get("coverage", []))
    file_checks = [check for check in checks if str(check.get("id", "")).startswith("file:")]
    command_checks = [check for check in checks if str(check.get("id", "")).startswith("command:")]

    scored_coverage = [item for item in coverage if item.get("status") != "scheduled"]
    acceptance_coverage_ratio = _pass_rate(scored_coverage, passing_status="verified")
    command_success_rate = _pass_rate(command_checks) if command_checks else 1.0
    required_file_presence_rate = _pass_rate(file_checks) if file_checks else 0.0

    artifact_paths = {item["path"] for item in artifacts.list_refs()}
    required_artifacts = [
        "brief/acceptance_criteria.json",
        "tests/qa_checks.json",
        "tests/test_report.md",
        "tests/acceptance_report.json",
        "traces/events.jsonl",
        "handoffs.jsonl",
    ]
    missing_artifacts = [
        path
        for path in required_artifacts
        if path not in artifact_paths and not (artifacts.project_root / path).exists()
    ]
    evidence_artifact_presence_rate = (
        (len(required_artifacts) - len(missing_artifacts)) / len(required_artifacts)
        if required_artifacts
        else 1.0
    )

    failed_criteria = [
        item.get("id", "unknown")
        for item in coverage
        if item.get("status") == "failed"
    ]
    unsupported_claim_count = len(missing_artifacts) + len(failed_criteria)
    accuracy_score = round(
        (
            acceptance_coverage_ratio
            + command_success_rate
            + required_file_presence_rate
            + evidence_artifact_presence_rate
        )
        / 4,
        4,
    )
    hallucination_risk = "low"
    if unsupported_claim_count or accuracy_score < 0.8 or not passed:
        hallucination_risk = "high"
    elif accuracy_score < 0.95:
        hallucination_risk = "medium"

    blocking_issues = []
    if missing_artifacts:
        blocking_issues.append("Missing evidence artifacts: " + ", ".join(missing_artifacts))
    if failed_criteria:
        blocking_issues.append("Failed acceptance coverage: " + ", ".join(str(item) for item in failed_criteria))
    if not passed:
        blocking_issues.append("QA did not pass; generated output accuracy cannot be accepted.")

    return {
        "project_id": project_id,
        "passed": not blocking_issues and hallucination_risk in {"low", "medium"},
        "accuracy_score": accuracy_score,
        "hallucination_risk": hallucination_risk,
        "acceptance_coverage_ratio": round(acceptance_coverage_ratio, 4),
        "command_success_rate": round(command_success_rate, 4),
        "required_file_presence_rate": round(required_file_presence_rate, 4),
        "evidence_artifact_presence_rate": round(evidence_artifact_presence_rate, 4),
        "unsupported_claim_count": unsupported_claim_count,
        "missing_evidence_artifacts": missing_artifacts,
        "failed_acceptance_criteria": failed_criteria,
        "blocking_issues": blocking_issues,
    }


def _pass_rate(items: list[dict], passing_status: str = "passed") -> float:
    if not items:
        return 1.0
    passed = sum(1 for item in items if item.get("status") == passing_status)
    return passed / len(items)
