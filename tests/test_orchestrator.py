from __future__ import annotations

import json
import shutil
import time
import zipfile
from io import BytesIO
from pathlib import Path
from uuid import uuid4

import pytest

from llm_startup.environment import EnvironmentCheck, ProductEnvironment
from llm_startup.orchestrator import DeliveryManager


def _implementation_bundle(name: str = "generated_app") -> str:
    return json.dumps(
        {
            "summary": "Generated a Manifest V3 Chrome extension from the request.",
            "files": [
                {
                    "path": "manifest.json",
                    "content": json.dumps(
                        {
                            "manifest_version": 3,
                            "name": name,
                            "version": "0.1.0",
                            "description": "Test Chrome extension bundle.",
                            "action": {"default_popup": "popup.html"},
                            "permissions": ["storage"],
                        },
                        indent=2,
                    )
                    + "\n",
                },
                {"path": "popup.html", "content": "<!doctype html><button id=\"toggle\">Highlight</button><script src=\"popup.js\"></script>\n"},
                {"path": "popup.js", "content": "document.getElementById('toggle').textContent = 'Ready';\n"},
                {
                    "path": "package.json",
                    "content": (
                        "{\n"
                        f"  \"name\": \"{name}\",\n"
                        "  \"version\": \"0.1.0\",\n"
                        "  \"scripts\": {\n"
                        "    \"build\": \"node scripts/validate-extension.mjs\"\n"
                        "  }\n"
                        "}\n"
                    ),
                },
                {
                    "path": "scripts/validate-extension.mjs",
                    "content": (
                        "import fs from 'node:fs';\n"
                        "const manifest = JSON.parse(fs.readFileSync('manifest.json', 'utf8'));\n"
                        "if (manifest.manifest_version !== 3) throw new Error('Manifest V3 required');\n"
                        "if (!manifest.action?.default_popup) throw new Error('Popup required');\n"
                    ),
                },
            ],
            "test_commands": [["npm", "run", "build"]],
        }
    )


def _stub_agents_runner(
    monkeypatch,
    final_output: str = "SDK manager produced a bounded task order.",
    implementation_output: str | None = None,
    implementation_outputs: list[str] | None = None,
) -> None:
    import agents

    class FakeUsage:
        requests = 1
        input_tokens = 25
        output_tokens = 15
        total_tokens = 40

    class FakeRawResponse:
        usage = FakeUsage()

    class FakeRunResult:
        raw_responses = [FakeRawResponse()]
        interruptions = []

        def __init__(self, output: str) -> None:
            self.final_output = output

    outputs = list(implementation_outputs or [implementation_output or _implementation_bundle()])

    async def fake_run(*args, **kwargs):
        agent_name = getattr(args[0], "name", "") if args else ""
        if agent_name in {"Implementation Generator", "Implementation Repair Generator"}:
            output = outputs.pop(0) if outputs else _implementation_bundle()
        else:
            output = final_output
        return FakeRunResult(output)

    monkeypatch.setattr(agents.Runner, "run", fake_run)

    def fake_prepare(self):
        root = self.implementation_root
        venv_path = root / ".venv"
        python_path = venv_path / "Scripts" / "python.exe"
        return ProductEnvironment(
            implementation_root=root,
            python_venv=venv_path,
            python_executable=python_path,
            checks=[
                EnvironmentCheck("environment:python_venv", "passed", str(venv_path)),
                EnvironmentCheck(
                    "environment:npm_install",
                    "skipped",
                    "package.json does not declare installable dependencies.",
                ),
            ],
            python_requirements=[],
            node_install="not_required",
        )

    monkeypatch.setattr("llm_startup.orchestrator.ProductEnvironmentManager.prepare", fake_prepare)


def test_delivery_manager_runs_end_to_end(monkeypatch, isolated_workspace: Path) -> None:
    monkeypatch.setenv("API_KEY", "test-key")
    _stub_agents_runner(monkeypatch)
    result = DeliveryManager(root=isolated_workspace).run(
        "Build a Chrome extension that highlights unread GitHub notification counts."
    )
    project_root = Path(result["project_root"])
    assert result["status"] == "complete"
    assert result["tests_passed"] is True
    assert (project_root / "brief" / "product_brief.md").exists()
    assert (project_root / "strategy" / "cto_technical_direction.md").exists()
    assert (project_root / "design" / "architecture.md").exists()
    assert (project_root / "delivery" / "task_graph.json").exists()
    assert (project_root / "delivery" / "mcp_tool_layer.json").exists()
    assert (project_root / "delivery" / "workflow_execution.json").exists()
    assert (
        project_root
        / "implementation"
        / "generated_build_a_chrome_extension"
        / "manifest.json"
    ).exists()
    assert (project_root / "release" / "ceo_status.md").exists()
    qa_checks = json.loads((project_root / "tests" / "qa_checks.json").read_text(encoding="utf-8"))
    assert qa_checks["passed"] is True
    assert {check["id"] for check in qa_checks["checks"]} >= {"command:1"}
    acceptance = json.loads((project_root / "tests" / "acceptance_report.json").read_text(encoding="utf-8"))
    assert acceptance["independent_verification"] is True
    task_graph = json.loads((project_root / "delivery" / "task_graph.json").read_text(encoding="utf-8"))
    owners = {node["owner"] for node in task_graph["nodes"]}
    assert {"cto", "cio", "llm_resource_manager"}.issubset(owners)
    coordination = json.loads((project_root / "delivery" / "role_coordination.json").read_text(encoding="utf-8"))
    assert coordination["status"] == "ready"
    assert {"cto", "cio", "llm_resource_manager", "qa_verification"}.issubset(
        set(coordination["active_roles"])
    )
    assert coordination["blocking_issues"] == []
    meeting = json.loads((project_root / "delivery" / "meeting_room.json").read_text(encoding="utf-8"))
    assert "cto" in meeting["participants"]
    assert "cio" in meeting["participants"]
    assert "llm_resource_manager" in meeting["participants"]
    assert "qa_verification" in meeting["participants"]
    assert meeting["timeline_events"] >= 11
    meeting_timeline = (project_root / "delivery" / "meeting_room.jsonl").read_text(encoding="utf-8")
    assert "meeting_opened" in meeting_timeline
    assert "handoff_recorded" in meeting_timeline
    assert "meeting_closed" in meeting_timeline
    ceo_office = isolated_workspace / "company" / "ceo_office" / result["project_id"]
    assert (ceo_office / "status.md").exists()
    assert (ceo_office / "final_report.md").exists()
    assert (ceo_office / "approvals.json").exists()
    assert (ceo_office / "workspace_manifest.json").exists()
    ceo_messages = (ceo_office / "messages.jsonl").read_text(encoding="utf-8")
    assert "office_opened" in ceo_messages
    assert "final_report_published" in ceo_messages
    assert (project_root / "release" / "ceo_office_manifest.json").exists()
    accuracy_metrics = json.loads(
        (project_root / "release" / "accuracy_metrics.json").read_text(encoding="utf-8")
    )
    assert accuracy_metrics["passed"] is True
    assert accuracy_metrics["hallucination_risk"] == "low"
    assert accuracy_metrics["unsupported_claim_count"] == 0
    assert accuracy_metrics["accuracy_score"] >= 0.9
    assert (project_root / "operations" / "cio_operating_review.md").exists()
    assert (project_root / "operations" / "budget_policy_report.md").exists()
    budget_report = json.loads(
        (project_root / "operations" / "budget_policy_report.json").read_text(encoding="utf-8")
    )
    assert budget_report["status"] == "within_policy"
    assert budget_report["recommendation"] == "Proceed under the current budget policy."
    assert (project_root / "delivery" / "agents_sdk_orchestration.md").exists()
    assert (project_root / "delivery" / "implementation_generation.md").exists()
    assert (project_root / "traces" / "agents_sdk_run.json").exists()
    assert (project_root / "traces" / "implementation_generation.json").exists()
    assert (project_root / "traces" / "memory_context.json").exists()
    assert (project_root / "traces" / "memory_updates.json").exists()
    release_gate = json.loads((project_root / "release" / "release_gate.json").read_text(encoding="utf-8"))
    assert release_gate["status"] == "complete"
    assert release_gate["passed"] is True
    assert not (project_root / "improvement").exists()
    budget = json.loads((project_root / "traces" / "budget_status.json").read_text(encoding="utf-8"))
    assert budget["model"] == "api-gpt-oss-120b"
    assert budget["ledger"]
    assert budget["totals_by_role"]["delivery_manager"]["tokens"] == 40
    assert budget["totals_by_role"]["backend_engineer"]["tokens"] == 40
    assert result["usage"]["input_tokens"] == 50
    assert result["usage"]["output_tokens"] == 30
    assert result["usage"]["total_tokens"] == 80
    assert result["usage"]["estimated_cost_usd"] == 0.000025
    stored_run = DeliveryManager(root=isolated_workspace).state.get_run(result["run_id"])
    assert stored_run is not None
    assert stored_run["metadata"]["usage"]["estimated_cost_usd"] == 0.000025
    assert stored_run["metadata"]["stage"] == "complete"
    state_events = DeliveryManager(root=isolated_workspace).state.events(result["run_id"])
    stage_events = [
        event["payload"]["stage"]
        for event in state_events
        if event["type"] == "stage_changed"
    ]
    assert stage_events == ["planning", "building", "testing"]
    conversation = DeliveryManager(root=isolated_workspace).state.conversation(result["run_id"])
    conversation_roles = [message["role"] for message in conversation]
    for expected_role in [
        "User",
        "Delivery Manager",
        "Implementation Engineer",
        "User Intake",
    ]:
        assert expected_role in conversation_roles
    assert any(
        message["metadata"].get("kind") == "product_summary"
        and "Product summary:" in message["content"]
        for message in conversation
    )


def test_delivery_manager_runs_agents_sdk_lane(monkeypatch, isolated_workspace: Path) -> None:
    monkeypatch.setenv("API_KEY", "test-key")
    _stub_agents_runner(
        monkeypatch,
        "SDK manager consulted specialists and produced a bounded task order.",
    )

    result = DeliveryManager(root=isolated_workspace).run(
        "Build a Chrome extension that summarizes the current tab title."
    )
    project_root = Path(result["project_root"])

    assert result["status"] == "complete"
    sdk_output = project_root / "delivery" / "agents_sdk_orchestration.md"
    sdk_trace = project_root / "traces" / "agents_sdk_run.json"
    assert sdk_output.exists()
    assert "bounded task order" in sdk_output.read_text(encoding="utf-8")
    trace = json.loads(sdk_trace.read_text(encoding="utf-8"))
    assert trace["enabled"] is True
    assert trace["usage"]["total_tokens"] == 40
    assert {"cto", "cio"}.issubset(set(trace["specialist_roles"]))
    events = (project_root / "traces" / "events.jsonl").read_text(encoding="utf-8")
    assert "agents_sdk_completed" in events


def test_delivery_manager_blocks_and_prompts_when_token_ceiling_is_reached(
    monkeypatch, isolated_workspace: Path
) -> None:
    monkeypatch.setenv("API_KEY", "test-key")
    budgets_path = Path("configs/budgets.json")
    original_budgets = budgets_path.read_text(encoding="utf-8")
    try:
        budgets = json.loads(original_budgets)
        budgets["global"] = {"hard_token_ceiling": 1}
        budgets_path.write_text(json.dumps(budgets, indent=2) + "\n", encoding="utf-8")
        manager = DeliveryManager(root=isolated_workspace)

        run = manager.start("Build a Chrome extension with a popup counter.")
        deadline = time.time() + 5
        stored = manager.state.get_run(run["run_id"])
        while stored and stored["status"] == "running" and time.time() < deadline:
            time.sleep(0.05)
            stored = manager.state.get_run(run["run_id"])

        assert stored is not None
        assert stored["status"] == "blocked"
        approvals = manager.state.list_approvals(run["run_id"])
        assert len(approvals) == 1
        assert approvals[0]["status"] == "pending"
        assert "hard ceiling" in approvals[0]["reason"]
        conversation = manager.state.conversation(run["run_id"])
        assert any(message["metadata"].get("kind") == "budget_limit" for message in conversation)
    finally:
        budgets_path.write_text(original_budgets, encoding="utf-8")


def test_delivery_manager_retries_invalid_implementation_json(
    monkeypatch, isolated_workspace: Path
) -> None:
    monkeypatch.setenv("API_KEY", "test-key")
    _stub_agents_runner(
        monkeypatch,
        implementation_outputs=[
            "not json",
            "```json\n{\"summary\": \"missing files\"}\n```",
            _implementation_bundle("retried_extension"),
        ],
    )

    result = DeliveryManager(root=isolated_workspace).run(
        "Build a Chrome extension with a popup counter."
    )
    project_root = Path(result["project_root"])

    assert result["status"] == "complete"
    trace = json.loads((project_root / "traces" / "implementation_generation.json").read_text(encoding="utf-8"))
    assert trace["retry_attempts"] == 3
    assert [attempt["status"] for attempt in trace["attempts"]] == ["failed", "failed", "passed"]
    assert "valid JSON" in trace["attempts"][0]["error"]


def test_delivery_manager_reports_error_after_three_invalid_implementation_json_attempts(
    monkeypatch, isolated_workspace: Path
) -> None:
    monkeypatch.setenv("API_KEY", "test-key")
    _stub_agents_runner(
        monkeypatch,
        implementation_outputs=["not json", "still not json", "{\"summary\":\"no files\"}"],
    )

    with pytest.raises(RuntimeError, match="implementation generator failed after 3 attempts"):
        DeliveryManager(root=isolated_workspace).run(
            "Build a Chrome extension with a popup counter."
        )


def test_delivery_manager_repairs_failed_qa_before_release(monkeypatch, isolated_workspace: Path) -> None:
    monkeypatch.setenv("API_KEY", "test-key")
    broken = json.loads(_implementation_bundle("broken_extension"))
    for file in broken["files"]:
        if file["path"] == "scripts/validate-extension.mjs":
            file["content"] = "throw new Error('round one failure');\n"
            break
    repaired = _implementation_bundle("repaired_extension")
    _stub_agents_runner(
        monkeypatch,
        implementation_outputs=[json.dumps(broken), repaired],
    )

    result = DeliveryManager(root=isolated_workspace).run(
        "Build a Chrome extension with a repairable popup."
    )
    project_root = Path(result["project_root"])

    assert result["status"] == "complete"
    assert result["tests_passed"] is True
    assert (project_root / "tests" / "qa_feedback_round_1.json").exists()
    assert (project_root / "delivery" / "implementation_repair_round_2.md").exists()
    qa_checks = json.loads((project_root / "tests" / "qa_checks.json").read_text(encoding="utf-8"))
    assert qa_checks["round"] == 2
    assert qa_checks["passed"] is True
    trace = json.loads(
        (project_root / "traces" / "implementation_repair_round_2.json").read_text(encoding="utf-8")
    )
    assert trace["file_count"] >= 1
    state_events = DeliveryManager(root=isolated_workspace).state.events(result["run_id"])
    qa_events = [event for event in state_events if event["type"] == "qa_completed"]
    assert [event["payload"]["round"] for event in qa_events] == [1, 2]
    conversation = DeliveryManager(root=isolated_workspace).state.conversation(result["run_id"])
    assert any(message["metadata"].get("kind") == "qa_feedback" for message in conversation)
    assert any(message["metadata"].get("kind") == "implementation_repair" for message in conversation)


def test_agents_sdk_failure_does_not_continue_to_deterministic_harness(
    monkeypatch, isolated_workspace: Path
) -> None:
    import agents

    async def fake_run(*args, **kwargs):
        raise RuntimeError("SDK unavailable")

    monkeypatch.setenv("API_KEY", "test-key")
    monkeypatch.setattr(agents.Runner, "run", fake_run)
    manager = DeliveryManager(root=isolated_workspace)
    before = {path.name for path in manager.projects_root.iterdir()} if manager.projects_root.exists() else set()

    with pytest.raises(RuntimeError, match="SDK unavailable"):
        manager.run("Build a Chrome extension that summarizes the current tab title.")

    created = [path for path in manager.projects_root.iterdir() if path.name not in before]
    assert len(created) == 1
    project_root = created[0]
    trace = json.loads((project_root / "traces" / "agents_sdk_run.json").read_text(encoding="utf-8"))
    assert trace["status"] == "failed"
    assert not (project_root / "implementation").exists()


def test_risky_request_records_approval(monkeypatch, isolated_workspace: Path) -> None:
    monkeypatch.setenv("API_KEY", "test-key")
    _stub_agents_runner(monkeypatch)
    result = DeliveryManager(root=isolated_workspace).run("Build a Chrome extension and publish it.")
    project_root = Path(result["project_root"])
    assert result["status"] == "blocked"
    assert "approval" in result["release_findings"][0]
    approvals = json.loads(
        (project_root / "approvals" / "approval_requests.json").read_text(encoding="utf-8")
    )
    assert approvals["requests"][0]["status"] == "pending"
    assert approvals["requests"][0]["requested_by"] == "security_safety"
    ceo_office = isolated_workspace / "company" / "ceo_office" / result["project_id"]
    assert "approval_requested" in (ceo_office / "messages.jsonl").read_text(encoding="utf-8")
    release_gate = json.loads((project_root / "release" / "release_gate.json").read_text(encoding="utf-8"))
    assert release_gate["status"] == "blocked"


def test_dashboard_api_app_imports(monkeypatch, isolated_workspace: Path) -> None:
    monkeypatch.setenv("API_KEY", "test-key")
    monkeypatch.setenv("LLM_STARTUP_PAIRING_TOKEN", "dev-pairing-token")
    from llm_startup.api import app as api_app

    api_app.manager = DeliveryManager(root=isolated_workspace)
    assert api_app.app.title == "AI Startup"


def test_dashboard_api_create_run_returns_planning_stage(monkeypatch, isolated_workspace: Path) -> None:
    monkeypatch.setenv("API_KEY", "test-key")
    monkeypatch.setenv("LLM_STARTUP_PAIRING_TOKEN", "dev-pairing-token")
    from fastapi.testclient import TestClient

    from llm_startup.api import app as api_app

    api_app.manager = DeliveryManager(root=isolated_workspace)
    manager = api_app.manager

    def fake_start(request: str, parent_run_id: str | None = None) -> dict:
        suffix = uuid4().hex[:8]
        run_id = f"run_stage_{suffix}"
        project_id = f"proj_stage_{suffix}"
        manager.state.create_run(
            run_id,
            project_id,
            request,
            {
                "stage": "planning",
                "stage_label": "planning",
                "parent_run_id": parent_run_id,
            },
        )
        run = manager.state.get_run(run_id)
        assert run is not None
        return run

    monkeypatch.setattr(manager, "start", fake_start)

    client = TestClient(api_app.app)
    response = client.post(
        "/runs",
        headers={"X-Pairing-Token": "dev-pairing-token"},
        json={"request": "Build a Chrome extension that summarizes tabs."},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "running"
    assert payload["metadata"]["stage"] == "planning"
    assert payload["metadata"]["stage_label"] == "planning"


def test_dashboard_api_settings_and_agent_tool_update(monkeypatch, isolated_workspace: Path) -> None:
    monkeypatch.setenv("API_KEY", "test-key")
    monkeypatch.setenv("LLM_STARTUP_PAIRING_TOKEN", "dev-pairing-token")
    from fastapi.testclient import TestClient

    from llm_startup.api import app as api_app

    api_app.manager = DeliveryManager(root=isolated_workspace)
    manager = api_app.manager

    registry_path = Path("agents/registry.yaml")
    models_path = Path("configs/models.json")
    allowlists_path = Path("configs/allowlists.json")
    budgets_path = Path("configs/budgets.json")
    runtime_path = Path("configs/runtime.json")
    original_registry = registry_path.read_text(encoding="utf-8")
    original_models = models_path.read_text(encoding="utf-8")
    original_allowlists = allowlists_path.read_text(encoding="utf-8")
    original_budgets = budgets_path.read_text(encoding="utf-8")
    original_runtime = runtime_path.read_text(encoding="utf-8") if runtime_path.exists() else None
    original_tools = list(manager.registry.get("ceo_interface").tools)
    try:
        client = TestClient(api_app.app)
        settings_response = client.get(
            "/settings",
            headers={"X-Pairing-Token": "dev-pairing-token"},
        )
        assert settings_response.status_code == 200
        settings = settings_response.json()
        assert settings["provider"]["api_key_env"] == "API_KEY"
        assert settings["provider"]["api_key_configured"] is True
        assert settings["budget"]["hard_token_ceiling"] > 0

        tools_response = client.post(
            "/agents/ceo_interface/tools",
            headers={"X-Pairing-Token": "dev-pairing-token"},
            json={"tools": ["read_artifacts", "write_artifact"]},
        )
        assert tools_response.status_code == 200
        assert tools_response.json()["tools"] == ["read_artifacts", "write_artifact"]
        assert manager.registry.get("ceo_interface").tools == ["read_artifacts", "write_artifact"]
        assert "tools: [read_artifacts, write_artifact]" in registry_path.read_text(encoding="utf-8")

        update_response = client.post(
            "/settings",
            headers={"X-Pairing-Token": "dev-pairing-token"},
            json={
                "workspace_root": str(isolated_workspace),
                "provider": {
                    "name": "tritonai",
                    "base_url": "https://example.test/v1",
                    "base_url_env": "",
                    "api_key_env": "API_KEY",
                    "default_model": "api-gpt-oss-120b",
                    "cost_per_million_input": 0.2,
                    "cost_per_million_output": 0.7,
                },
                "budget": {"hard_token_ceiling": 12345},
                "dashboard_origins": ["http://localhost:3000"],
                "command_prefixes": ["python -m pytest", "git status"],
            },
        )
        assert update_response.status_code == 200
        updated_settings = update_response.json()
        assert updated_settings["provider"]["base_url"] == "https://example.test/v1"
        assert updated_settings["budget"]["hard_token_ceiling"] == 12345
        assert updated_settings["dashboard_origins"] == ["http://localhost:3000"]
        assert json.loads(models_path.read_text(encoding="utf-8"))["providers"]["tritonai"][
            "cost_per_million_output"
        ] == 0.7

        reset_response = client.post(
            "/settings/reset",
            headers={"X-Pairing-Token": "dev-pairing-token"},
        )
        assert reset_response.status_code == 200
        assert reset_response.json()["provider"]["base_url"] == "https://tritonai-api.ucsd.edu/v1"
    finally:
        registry_path.write_text(original_registry, encoding="utf-8")
        models_path.write_text(original_models, encoding="utf-8")
        allowlists_path.write_text(original_allowlists, encoding="utf-8")
        budgets_path.write_text(original_budgets, encoding="utf-8")
        if original_runtime is None:
            runtime_path.unlink(missing_ok=True)
        else:
            runtime_path.write_text(original_runtime, encoding="utf-8")
        api_app.allowlists = api_app.load_allowlists()
        api_app._refresh_origins()
        manager.registry = manager.registry.with_role_tools("ceo_interface", original_tools)
        api_app.manager = DeliveryManager(root=isolated_workspace)


def test_dashboard_api_lists_generated_product_artifacts(
    monkeypatch, isolated_workspace: Path
) -> None:
    monkeypatch.setenv("API_KEY", "test-key")
    monkeypatch.setenv("LLM_STARTUP_PAIRING_TOKEN", "dev-pairing-token")
    from fastapi.testclient import TestClient

    from llm_startup.api import app as api_app

    api_app.manager = DeliveryManager(root=isolated_workspace)
    manager = api_app.manager

    suffix = uuid4().hex[:8]
    run_id = f"run_artifacts_{suffix}"
    project_id = f"proj_artifacts_{suffix}"
    project_root = manager.projects_root / project_id
    implementation = project_root / "implementation" / "generated_tab_summary"
    implementation.mkdir(parents=True, exist_ok=True)
    venv_dir = implementation / ".venv" / "Lib"
    venv_dir.mkdir(parents=True, exist_ok=True)
    (venv_dir / "ignored.py").write_text("print('internal')\n", encoding="utf-8")
    (project_root / "artifact_index.json").write_text("[]\n", encoding="utf-8")
    (implementation / "manifest.json").write_text('{"manifest_version":3,"name":"demo","version":"0.1.0"}\n', encoding="utf-8")
    (implementation / "popup.html").write_text(
        '<!doctype html><link rel="stylesheet" href="popup.css"><button id="run">Run</button><script src="popup.js"></script>\n',
        encoding="utf-8",
    )
    (implementation / "popup.css").write_text("button { color: green; }\n", encoding="utf-8")
    (implementation / "popup.js").write_text("document.body.textContent = 'demo';\n", encoding="utf-8")
    tests_dir = project_root / "tests"
    tests_dir.mkdir(parents=True, exist_ok=True)
    (tests_dir / "qa_checks.json").write_text("{}\n", encoding="utf-8")
    manager.state.create_run(run_id, project_id, "Inspect generated Chrome extension")

    try:
        client = TestClient(api_app.app)
        response = client.get(
            f"/runs/{run_id}/artifacts",
            headers={"X-Pairing-Token": "dev-pairing-token"},
        )

        assert response.status_code == 200
        paths = {item["path"]: item for item in response.json()}
        assert paths["implementation/generated_tab_summary/manifest.json"]["kind"] == "generated_product"
        assert not any(".venv" in path for path in paths)
        artifact_id = paths["implementation/generated_tab_summary/popup.js"]["artifact_id"]

        content_response = client.get(
            f"/runs/{run_id}/artifacts/{artifact_id}",
            headers={"X-Pairing-Token": "dev-pairing-token"},
        )
        assert content_response.status_code == 200
        assert content_response.json()["content"] == "document.body.textContent = 'demo';\n"

        product_response = client.get(
            f"/runs/{run_id}/product",
            headers={"X-Pairing-Token": "dev-pairing-token"},
        )
        assert product_response.status_code == 200
        product = product_response.json()
        assert product["manifest"]["manifest_version"] == 3
        assert product["preview"]["available"] is True
        assert "<iframe" not in product["preview"]["html"]
        assert "document.body.textContent = 'demo';" in product["preview"]["html"]
        assert "button { color: green; }" in product["preview"]["html"]

        download_response = client.get(
            f"/runs/{run_id}/product/download",
            headers={"X-Pairing-Token": "dev-pairing-token"},
        )
        assert download_response.status_code == 200
        assert download_response.headers["content-type"] == "application/zip"
        with zipfile.ZipFile(BytesIO(download_response.content)) as archive:
            names = set(archive.namelist())
        assert {"manifest.json", "popup.html", "popup.css", "popup.js"}.issubset(names)
        assert "tests/qa_checks.json" not in names
        assert ".venv/Lib/ignored.py" not in names
    finally:
        try:
            manager.state.delete_run(run_id)
        except KeyError:
            pass
        shutil.rmtree(project_root, ignore_errors=True)


def test_dashboard_packages_a_project_without_a_browser_manifest(
    monkeypatch, isolated_workspace: Path
) -> None:
    monkeypatch.setenv("LLM_STARTUP_PAIRING_TOKEN", "dev-pairing-token")
    from fastapi.testclient import TestClient

    from llm_startup.api import app as api_app

    manager = DeliveryManager(root=isolated_workspace, require_api_key=False)
    monkeypatch.setattr(api_app, "manager", manager)
    run_id, project_id = "run_cli_example", "proj_cli_例"
    root = manager.projects_root / project_id / "implementation" / "generated_cli"
    for name, content in {
        "main.py": "print('Build complete')\n",
        "tests/test_cli.py": "# Retain project tests in the ZIP\n",
        "node_modules/internal/index.js": "// Exclude installed dependencies\n",
        ".env": "API_KEY=local-only\n",
    }.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    manager.state.create_run(run_id, project_id, "Build a Python CLI")
    manager.state.add_event(run_id, "run_completed", {})
    manager.state.update_status(run_id, "complete")

    client = TestClient(api_app.app, headers={"X-Pairing-Token": "dev-pairing-token"})
    product = client.get(f"/runs/{run_id}/product").json()
    assert product["manifest"] == {}
    assert product["preview"]["available"] is False
    assert {file["product_path"] for file in product["files"]} == {"main.py", "tests/test_cli.py"}
    response = client.get(f"/runs/{run_id}/product/download")
    assert "filename*=UTF-8''proj_cli_%E4%BE%8B.zip" in response.headers["content-disposition"]
    with zipfile.ZipFile(BytesIO(response.content)) as archive:
        assert set(archive.namelist()) == {"main.py", "tests/test_cli.py"}
    assert "run_completed" in client.get(f"/runs/{run_id}/events").text
    assert client.post("/runs", json={"request": "    "}).status_code == 422


def test_dashboard_api_conversation_follow_up_starts_revision(
    monkeypatch, isolated_workspace: Path
) -> None:
    monkeypatch.setenv("API_KEY", "test-key")
    monkeypatch.setenv("LLM_STARTUP_PAIRING_TOKEN", "dev-pairing-token")
    _stub_agents_runner(monkeypatch)
    from fastapi.testclient import TestClient

    from llm_startup.api import app as api_app

    api_app.manager = DeliveryManager(root=isolated_workspace)
    manager = api_app.manager
    initial = manager.run("Build a Chrome extension with a popup counter.")

    client = TestClient(api_app.app)
    before_response = client.get(
        f"/runs/{initial['run_id']}/conversation",
        headers={"X-Pairing-Token": "dev-pairing-token"},
    )
    assert before_response.status_code == 200
    assert any(
        item["metadata"].get("kind") == "product_summary"
        for item in before_response.json()
    )

    follow_up_response = client.post(
        f"/runs/{initial['run_id']}/conversation",
        headers={"X-Pairing-Token": "dev-pairing-token"},
        json={"message": "Add an options page for changing the highlight color."},
    )
    assert follow_up_response.status_code == 200
    revised = follow_up_response.json()
    for _ in range(60):
        child = manager.state.get_run(revised["run_id"])
        if child and child["status"] != "running":
            break
        time.sleep(0.05)
    assert revised["run_id"] != initial["run_id"]
    assert revised["metadata"]["parent_run_id"] == initial["run_id"]
    assert "New user requirement" in revised["request"]
    assert "changing the highlight color" in revised["request"]

    source_messages = manager.state.conversation(initial["run_id"])
    assert any(
        message["metadata"].get("kind") == "follow_up_requirement"
        and "highlight color" in message["content"]
        for message in source_messages
    )
    assert any(
        message["metadata"].get("child_run_id") == revised["run_id"]
        for message in source_messages
    )


def test_dashboard_api_reports_usage_summary(monkeypatch, isolated_workspace: Path) -> None:
    monkeypatch.setenv("API_KEY", "test-key")
    monkeypatch.setenv("LLM_STARTUP_PAIRING_TOKEN", "dev-pairing-token")
    from fastapi.testclient import TestClient

    from llm_startup.api import app as api_app

    api_app.manager = DeliveryManager(root=isolated_workspace)
    manager = api_app.manager

    suffix = uuid4().hex[:8]
    run_id = f"run_usage_{suffix}"
    project_id = f"proj_usage_{suffix}"
    project_root = manager.projects_root / project_id
    traces = project_root / "traces"
    traces.mkdir(parents=True, exist_ok=True)
    (project_root / "artifact_index.json").write_text("[]\n", encoding="utf-8")
    (traces / "agents_sdk_run.json").write_text(
        json.dumps(
            {
                "provider": "tritonai",
                "model": "api-gpt-oss-120b",
                "raw_response_count": 2,
                "usage": {
                    "requests": 2,
                    "input_tokens": 1000,
                    "output_tokens": 500,
                    "total_tokens": 1500,
                },
            }
        ),
        encoding="utf-8",
    )
    manager.state.create_run(run_id, project_id, "Track usage")
    manager.state.update_status(run_id, "complete")

    try:
        client = TestClient(api_app.app)
        response = client.get("/usage", headers={"X-Pairing-Token": "dev-pairing-token"})
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"]["total_tokens"] == 1500
        assert payload["total"]["estimated_cost_usd"] == 0.00045
        assert payload["last_run"]["run_id"] == run_id
        assert payload["last_run"]["usage"]["estimated_cost_usd"] == 0.00045
    finally:
        try:
            manager.state.delete_run(run_id)
        except KeyError:
            pass
        shutil.rmtree(project_root, ignore_errors=True)


def test_delete_run_removes_state_and_generated_project(monkeypatch, isolated_workspace: Path) -> None:
    monkeypatch.setenv("API_KEY", "test-key")
    monkeypatch.setenv("LLM_STARTUP_PAIRING_TOKEN", "dev-pairing-token")
    from fastapi.testclient import TestClient

    from llm_startup.api import app as api_app

    api_app.manager = DeliveryManager(root=isolated_workspace)
    manager = api_app.manager

    suffix = uuid4().hex[:8]
    run_id = f"run_delete_{suffix}"
    project_id = f"proj_delete_{suffix}"
    project_root = manager.projects_root / project_id
    project_root.mkdir(parents=True, exist_ok=True)
    (project_root / "artifact_index.json").write_text("[]\n", encoding="utf-8")
    ceo_office = manager.root / "company" / "ceo_office" / project_id
    ceo_office.mkdir(parents=True, exist_ok=True)
    (ceo_office / "status.md").write_text("delete me\n", encoding="utf-8")
    meetings_root = manager.root / "company" / "meetings"
    meetings_root.mkdir(parents=True, exist_ok=True)
    (meetings_root / f"{project_id}.jsonl").write_text("{}\n", encoding="utf-8")
    (meetings_root / f"{project_id}_minutes.md").write_text("delete me\n", encoding="utf-8")
    index_path = meetings_root / "index.json"
    prior_index = index_path.read_text(encoding="utf-8") if index_path.exists() else "[]\n"
    index_path.write_text(
        json.dumps(json.loads(prior_index) + [{"project_id": project_id, "status": "complete"}], indent=2)
        + "\n",
        encoding="utf-8",
    )
    manager.state.create_run(run_id, project_id, "Delete this generated project")
    manager.state.add_event(run_id, "run_started", {"project_id": project_id})
    manager.state.create_approval(f"approval_delete_{suffix}", run_id, "Delete test", "security_safety")

    response = TestClient(api_app.app).delete(
        f"/runs/{run_id}",
        headers={"X-Pairing-Token": "dev-pairing-token"},
    )

    assert response.status_code == 200
    assert response.json() == {"run_id": run_id, "project_id": project_id, "status": "deleted"}
    assert manager.state.get_run(run_id) is None
    assert manager.state.events(run_id) == []
    assert manager.state.list_approvals(run_id) == []
    assert manager.state.conversation(run_id) == []
    assert not project_root.exists()
    assert not ceo_office.exists()
    assert not (meetings_root / f"{project_id}.jsonl").exists()
    assert not (meetings_root / f"{project_id}_minutes.md").exists()
    assert project_id not in index_path.read_text(encoding="utf-8")


def test_orchestrator_module_command_runs(monkeypatch, isolated_workspace: Path) -> None:
    pytest.skip("module command exercises the real Agents SDK/provider and is not faked in unit tests")
