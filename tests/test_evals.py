from __future__ import annotations

import json
from types import SimpleNamespace

from llm_startup.evals import evaluate_spec, load_mini_projects, match_mini_project
from llm_startup.paths import EVALS


def test_eval_specs_load() -> None:
    specs = load_mini_projects(EVALS)
    ids = {spec.id for spec in specs}
    assert "chrome_popup_counter" in ids
    assert "chrome_content_highlighter" in ids
    assert "chrome_options_storage" in ids
    assert "chrome_tab_summary" in ids
    assert "chrome_devtools_helper" in ids


def test_match_eval_by_request() -> None:
    specs = load_mini_projects(EVALS)
    spec = match_mini_project(
        specs,
        "Build a Chrome extension that highlights unread GitHub notification counts.",
    )
    assert spec.id == "chrome_content_highlighter"


def test_llm_judge_records_accuracy_and_hallucination_risk(monkeypatch, isolated_workspace) -> None:
    monkeypatch.setenv("API_KEY", "test-key")
    project_root = isolated_workspace / "projects" / "proj_eval"
    (project_root / "brief").mkdir(parents=True)
    (project_root / "traces").mkdir(parents=True)
    (project_root / "implementation" / "generated_build_a_chrome_extension").mkdir(parents=True)
    (project_root / "brief" / "product_brief.md").write_text(
        "Request: Build a Chrome extension with a popup counter that saves its value.\n",
        encoding="utf-8",
    )
    (project_root / "implementation" / "generated_build_a_chrome_extension" / "manifest.json").write_text(
        json.dumps({"manifest_version": 3, "name": "Counter", "version": "1.0.0"}),
        encoding="utf-8",
    )
    (project_root / "traces" / "implementation_generation.json").write_text(
        json.dumps(
            {
                "provider": "tritonai",
                "model": "api-gpt-oss-120b",
                "litellm_model": "openai/api-gpt-oss-120b",
            }
        ),
        encoding="utf-8",
    )
    spec = next(item for item in load_mini_projects(EVALS) if item.id == "chrome_popup_counter")
    def fake_completion(**kwargs):
        assert kwargs["model"] == "openai/api-gpt-oss-120b"
        assert kwargs["api_key"] == "test-key"
        assert "popup counter" in kwargs["messages"][1]["content"]
        content = json.dumps(
            {
                "accuracy_score": 0.82,
                "hallucination_risk": "medium",
                "findings": ["Manifest exists but popup files are missing."],
            }
        )
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
        )

    result = evaluate_spec("proj_eval", project_root, spec, run_tests=False, completion_fn=fake_completion)
    judge = result.llm_judge

    assert judge is not None
    assert judge["accuracy_score"] == 0.82
    assert judge["hallucination_risk"] == "medium"
    assert judge["passed"] is True
    assert judge["model"] == "api-gpt-oss-120b"
    assert judge["evaluated_model"]["model"] == "api-gpt-oss-120b"
    assert result.accuracy_score == 0.82
    assert result.hallucination_risk == "medium"
