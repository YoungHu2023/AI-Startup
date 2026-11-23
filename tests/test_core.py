from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import pytest

from llm_startup.artifacts import ArtifactStore
from llm_startup.approval_policy import ApprovalPolicy
from llm_startup.budget import BudgetGuard, BudgetLedger
from llm_startup.environment import ProductEnvironmentManager
from llm_startup.handoff import detect_decision_conflicts, validate_handoff
from llm_startup.mcp_tools import MCPToolLayer
from llm_startup.memory import RoleMemoryStore
from llm_startup.models import BudgetUsage, Decision, HandoffEnvelope
from llm_startup.paths import CONFIGS
from llm_startup.prompts import PromptLoader
from llm_startup.provider import ProviderRoster
from llm_startup.release import evaluate_release_gate
from llm_startup.registry import AgentRegistry
from llm_startup.sandbox import WorkspaceSandbox
from llm_startup.state import SQLiteRunState
from llm_startup.workflow import WorkflowEngine, WorkflowNode


def test_handoff_validation_and_conflict_detection() -> None:
    envelope = validate_handoff(
        {
            "schema_version": "1.0",
            "sender": "chief_architect",
            "recipient": "delivery_manager",
            "project_id": "proj_001",
            "task_id": "task_001",
            "status": "complete",
            "decisions": [{"id": "stack", "summary": "Use Manifest V3"}],
        }
    )
    other = HandoffEnvelope(
        sender="frontend_engineer",
        recipient="delivery_manager",
        project_id="proj_001",
        task_id="task_002",
        status="complete",
        decisions=[Decision("stack", "Use Node")],
    )
    conflicts = detect_decision_conflicts([envelope, other])
    assert conflicts[0]["decision_id"] == "stack"


def test_budget_guard_thresholds() -> None:
    guard = BudgetGuard.from_json(CONFIGS / "budgets.json")
    assert guard.check(BudgetUsage("default", 1, 1, 0.0))["status"] == "ok"
    assert guard.check(BudgetUsage("default", 50000, 1, 0.0))["status"] == "hard_exceeded"
    assert guard.check_token_ceiling(90000, 9999, "preflight")["status"] == "ok"
    assert guard.check_token_ceiling(90000, 10000, "preflight")["status"] == "hard_exceeded"
    ledger = BudgetLedger(guard)
    preflight = ledger.preflight("default", 1, 1, 0.0)
    actual = ledger.record_actual("default", BudgetUsage("default", 10, 5, 0.001))
    ceiling = ledger.record_token_ceiling(0, "actual")
    assert preflight["phase"] == "preflight"
    assert actual["phase"] == "actual"
    assert ceiling["scope"] == "run_token_ceiling"
    assert ledger.by_role()["default"]["tokens"] == 15
    assert ledger.actual_total_tokens() == 15


def test_approval_policy_classifies_risky_and_auto_approved_actions() -> None:
    policy = ApprovalPolicy()
    request_decisions = policy.evaluate_request("Build and publish a Chrome extension")
    assert request_decisions[0].requires_user is True
    dependency_decisions = policy.evaluate_dependency_install(
        Path("workspace/projects/demo/implementation/generated_demo"),
        ["requirements.txt"],
        "required",
    )
    assert {decision.action for decision in dependency_decisions} == {
        "python_dependency_install",
        "node_dependency_install",
    }
    assert all(decision.status == "approved" for decision in dependency_decisions)
    budget_decision = policy.evaluate_budget(
        "global",
        {"scope": "run_token_ceiling", "status": "hard_exceeded", "tokens": 100000, "hard_tokens": 100000},
    )
    assert budget_decision is not None
    assert budget_decision.action == "budget_hard_token_ceiling"
    assert budget_decision.requires_user is True


def test_mcp_tool_layer_validates_registry_tools() -> None:
    registry = AgentRegistry.load(Path("agents/registry.yaml"))
    layer = MCPToolLayer()
    manifest = layer.manifest({role.name: role.tools for role in registry.roles.values()})
    assert manifest["status"] == "ready"
    assert manifest["unknown_tools"] == {}
    assert layer.call("check_budget_status", {"role": "default"})["status"] == "unavailable"


def test_workflow_engine_runs_dependencies_and_blocks_approval() -> None:
    result = WorkflowEngine().run(
        [
            WorkflowNode("plan", "task"),
            WorkflowNode("review", "review", depends_on=["plan"]),
            WorkflowNode("release", "approval", depends_on=["review"]),
        ]
    )
    assert result.status == "blocked"
    assert result.nodes[-1]["status"] == "blocked"


def test_role_memory_store_reads_static_and_appends_workspace_memory() -> None:
    workspace = _runtime_path("memory")
    store = RoleMemoryStore(workspace)
    store.append("delivery_manager", "proj_1", "Remember this run.", ["release/ceo_status.md"])
    context = store.context("delivery_manager")
    assert "delivery_manager" in context["static_memory_path"]
    assert context["recent_entries"][0]["summary"] == "Remember this run."
    assert store.compaction_proposal("delivery_manager")["status"] == "not_needed"


def test_registry_and_prompt_loader() -> None:
    registry = AgentRegistry.load(Path("agents/registry.yaml"))
    ceo = registry.get("ceo_interface")
    assert "requirements-to-acceptance" in ceo.skills
    metadata = PromptLoader(Path(".")).metadata(ceo.prompt_path)
    assert metadata["prompt_version"] == "v1"
    assert len(metadata["prompt_sha"]) == 16


def test_registry_can_persist_agent_tool_updates() -> None:
    source = Path("agents/registry.yaml")
    root = Path("tests_runtime") / f"registry_{uuid4().hex}"
    root.mkdir(parents=True, exist_ok=True)
    target = root / "registry.yaml"
    target.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")

    registry = AgentRegistry.load(target)
    updated = registry.with_role_tools("ceo_interface", ["read_artifacts", "write_artifact"])
    updated.save(target)

    reloaded = AgentRegistry.load(target)
    assert reloaded.get("ceo_interface").tools == ["read_artifacts", "write_artifact"]


def test_implementation_roles_are_registered_with_contracts() -> None:
    registry = AgentRegistry.load(Path("agents/registry.yaml"))
    expected = {
        "cto": {"architecture-review", "requirements-to-acceptance"},
        "frontend_engineer": {"implementation", "test-harness"},
        "backend_engineer": {"implementation", "test-harness"},
        "ui_designer": {"requirements-to-acceptance", "implementation"},
        "cio": {"prompt-improvement", "architecture-review"},
    }
    for role_name, skills in expected.items():
        role = registry.get(role_name)
        assert skills.issubset(set(role.skills))
        assert PromptLoader(Path(".")).load(role.prompt_path)
        role_root = Path("workspace/company/roles") / role_name
        assert (role_root / "TOOLS.md").exists()
        assert (role_root / "OUTPUT_SCHEMA.json").exists()


def _runtime_path(name: str) -> Path:
    path = Path("tests_runtime") / f"{name}_{uuid4().hex}"
    path.mkdir(parents=True, exist_ok=True)
    return path


def test_artifact_store_writes_index() -> None:
    store = ArtifactStore(_runtime_path("artifacts"))
    ref = store.write_text("brief/product_brief.md", "hello")
    assert ref.path == "brief/product_brief.md"
    assert store.list_refs()[0]["artifact_id"] == ref.artifact_id


def test_artifact_store_blocks_path_escape() -> None:
    store = ArtifactStore(_runtime_path("artifacts_escape"))
    with pytest.raises(ValueError):
        store.write_text("../outside.md", "nope")


def test_provider_roster_requires_configured_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    models_path = (CONFIGS / "models.json").resolve()
    monkeypatch.delenv("API_KEY", raising=False)
    monkeypatch.chdir(_runtime_path("no_env"))
    with pytest.raises(RuntimeError, match="API_KEY"):
        ProviderRoster.from_json(models_path)


def test_provider_roster_loads_configured_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("API_KEY", "test-key")
    roster = ProviderRoster.from_json(CONFIGS / "models.json")
    assert roster.default().base_url == "https://tritonai-api.ucsd.edu/v1"
    assert roster.default().api_key == "test-key"


def test_sandbox_blocks_unapproved_command() -> None:
    sandbox = WorkspaceSandbox(_runtime_path("sandbox"))
    with pytest.raises(PermissionError):
        sandbox.run(["powershell", "-Command", "Write-Output unsafe"])


def test_sandbox_blocks_command_paths_outside_workspace() -> None:
    sandbox = WorkspaceSandbox(_runtime_path("sandbox_escape"))
    with pytest.raises(ValueError, match="escapes sandbox"):
        sandbox.run(["git", "status", ".."])


def test_sandbox_allows_command_paths_inside_workspace() -> None:
    sandbox = WorkspaceSandbox(_runtime_path("sandbox_inside"))
    result = sandbox.run(["git", "status", "."])
    assert result.command == ["git", "status", "."]


def test_sandbox_blocks_write_paths_outside_workspace() -> None:
    sandbox = WorkspaceSandbox(_runtime_path("sandbox_write_escape"))
    with pytest.raises(ValueError, match="escapes sandbox"):
        sandbox.write_text("../outside.txt", "nope")


def test_product_environment_creates_per_product_virtualenv() -> None:
    root = _runtime_path("product_env")
    (root / "main.py").write_text("print('hello')\n", encoding="utf-8")
    environment = ProductEnvironmentManager(root).prepare()

    assert environment.python_venv.exists()
    assert environment.python_executable.exists()
    assert environment.node_install in {"not_applicable", "not_required"}
    assert environment.passed is True
    gitignore = (root / ".gitignore").read_text(encoding="utf-8")
    assert ".venv/" in gitignore
    assert ".tmp/" in gitignore
    assert "node_modules/" in gitignore


def test_approval_decisions_are_idempotent() -> None:
    state = SQLiteRunState(_runtime_path("state") / "runs.db")
    state.create_run("run_1", "proj_1", "Build something")
    approval = state.create_approval("approval_1", "run_1", "Needs permission", "security_safety")
    assert approval["status"] == "pending"

    decided = state.decide_approval("run_1", "approval_1", True)
    assert decided["status"] == "approved"
    assert decided["decision"] == {"approved": True}

    repeated = state.decide_approval("run_1", "approval_1", False)
    assert repeated["status"] == "approved"
    assert repeated["decision"] == {"approved": True}
    events = [event for event in state.events("run_1") if event["type"] == "approval_decided"]
    assert len(events) == 1


def test_release_gate_blocks_pending_approval() -> None:
    store = ArtifactStore(_runtime_path("release_gate"))
    store.write_json("tests/acceptance_report.json", {"passed": True})
    store.write_json("release/blocking_findings.json", {"blocking_findings": []})
    store.write_json("release/accuracy_metrics.json", {"passed": True, "blocking_issues": []})
    store.write_json("delivery/conflict_review.json", {"status": "none"})
    store.write_json("delivery/role_coordination.json", {"status": "ready"})
    store.write_json("delivery/mcp_tool_layer.json", {"status": "ready"})
    store.write_json("delivery/workflow_execution.json", {"status": "complete"})
    store.write_json("traces/memory_context.json", {"roles": [{"role": "delivery_manager"}]})
    store.write_json("traces/memory_updates.json", {"entries": [{"role": "delivery_manager"}]})
    store.write_json("traces/budget_status.json", {"checks": []})
    store.write_json(
        "approvals/approval_requests.json",
        {"requests": [{"approval_id": "approval_1", "status": "pending"}]},
    )
    result = evaluate_release_gate(store)
    assert result.status == "blocked"
    assert "approval" in result.findings[0]


def test_release_gate_blocks_missing_mcp_tool_layer() -> None:
    store = ArtifactStore(_runtime_path("release_gate_mcp"))
    store.write_json("tests/acceptance_report.json", {"passed": True})
    store.write_json("release/blocking_findings.json", {"blocking_findings": []})
    store.write_json("release/accuracy_metrics.json", {"passed": True, "blocking_issues": []})
    store.write_json("delivery/conflict_review.json", {"status": "none"})
    store.write_json("delivery/role_coordination.json", {"status": "ready"})
    store.write_json("delivery/mcp_tool_layer.json", {"status": "incomplete"})
    store.write_json("delivery/workflow_execution.json", {"status": "complete"})
    store.write_json("traces/memory_context.json", {"roles": [{"role": "delivery_manager"}]})
    store.write_json("traces/memory_updates.json", {"entries": [{"role": "delivery_manager"}]})
    store.write_json("approvals/approval_requests.json", {"requests": []})
    store.write_json("traces/budget_status.json", {"checks": []})

    result = evaluate_release_gate(store)

    assert result.status == "blocked"
    assert "MCP tool layer" in result.findings[0]


def test_release_gate_fails_failed_accuracy_metrics() -> None:
    store = ArtifactStore(_runtime_path("release_gate_accuracy"))
    store.write_json("tests/acceptance_report.json", {"passed": True})
    store.write_json("release/blocking_findings.json", {"blocking_findings": []})
    store.write_json(
        "release/accuracy_metrics.json",
        {
            "passed": False,
            "blocking_issues": ["Missing evidence artifacts: tests/test_report.md"],
        },
    )

    result = evaluate_release_gate(store)

    assert result.status == "failed"
    assert "Accuracy metric failed" in result.findings[0]


def test_release_gate_fails_failed_acceptance() -> None:
    store = ArtifactStore(_runtime_path("release_gate_failed"))
    store.write_json("tests/acceptance_report.json", {"passed": False})
    result = evaluate_release_gate(store)
    assert result.status == "failed"
