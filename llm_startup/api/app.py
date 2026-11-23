from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import stat
import uuid
import zipfile
from datetime import datetime, timezone
from hashlib import sha1
from io import BytesIO
from pathlib import Path
from urllib.parse import quote

from llm_startup.allowlists import load_allowlists
from llm_startup.orchestrator import DeliveryManager
from llm_startup.paths import CONFIGS, ROOT, RUNTIME_CONFIG, configured_workspace_root
from llm_startup.provider import ProviderRoster, configured_env_value
from llm_startup.registry import AgentRegistry
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool


class RunCreate(BaseModel):
    request: str


class ConversationCreate(BaseModel):
    message: str


class ApprovalDecision(BaseModel):
    approved: bool


class AgentToolsUpdate(BaseModel):
    tools: list[str]


class ProviderSettingsUpdate(BaseModel):
    name: str = "tritonai"
    base_url: str
    base_url_env: str | None = None
    api_key_env: str
    default_model: str
    cost_per_million_input: float
    cost_per_million_output: float


class BudgetSettingsUpdate(BaseModel):
    hard_token_ceiling: int


class SettingsUpdate(BaseModel):
    workspace_root: str
    provider: ProviderSettingsUpdate
    budget: BudgetSettingsUpdate | None = None
    dashboard_origins: list[str]
    command_prefixes: list[str]


DEFAULT_RUNTIME_CONFIG = {"workspace_root": "workspace"}
DEFAULT_MODELS_CONFIG = {
    "providers": {
        "tritonai": {
            "base_url": "https://tritonai-api.ucsd.edu/v1",
            "base_url_env": "API_BASE_URL",
            "api_key_env": "API_KEY",
            "default_model": "api-gpt-oss-120b",
            "cost_per_million_input": 0.15,
            "cost_per_million_output": 0.6,
        }
    }
}
DEFAULT_ALLOWLISTS_CONFIG = {
    "commands": [
        ["python", "-m", "pytest"],
        ["python", "-m", "unittest"],
        ["python", "-m", "compileall"],
        ["python", "-m", "venv"],
        ["python", "-m", "pip", "install"],
        ["git", "status"],
        ["git", "diff"],
        ["git", "init"],
        ["git", "add"],
        ["git", "commit"],
        ["npm", "install"],
        ["npm", "test"],
        ["npm", "run", "test"],
        ["npm", "run", "build"],
        ["node", "--check"],
        ["node", "--test"],
    ],
    "dashboard_origins": [
        "http://127.0.0.1:3000",
        "http://localhost:3000",
    ],
    "network": {
        "research_read_only": True,
        "dependency_install_requires_approval": True,
    },
}
DEFAULT_BUDGETS_CONFIG = {
    "global": {"hard_token_ceiling": 100000},
    "roles": {
        "default": {
            "soft_tokens": 20000,
            "hard_tokens": 40000,
            "soft_cost_usd": 0.25,
            "hard_cost_usd": 0.75,
        },
        "delivery_manager": {
            "soft_tokens": 30000,
            "hard_tokens": 60000,
            "soft_cost_usd": 0.35,
            "hard_cost_usd": 1.0,
        },
        "llm_resource_manager": {
            "soft_tokens": 25000,
            "hard_tokens": 50000,
            "soft_cost_usd": 0.3,
            "hard_cost_usd": 0.8,
        },
    },
}


def require_pairing_token(x_pairing_token: str | None = Header(default=None)) -> None:
    expected = _required_env("LLM_STARTUP_PAIRING_TOKEN")
    if x_pairing_token != expected:
        raise HTTPException(status_code=401, detail="invalid pairing token")


app = FastAPI(title="AI Startup", version="0.1.0")
allowlists = load_allowlists()
origins: list[str] = []


def _refresh_origins() -> None:
    origins.clear()
    env_origins = [
        origin.strip()
        for origin in configured_env_value("LLM_STARTUP_CORS_ORIGINS").split(",")
        if origin.strip()
    ]
    for origin in allowlists.dashboard_origins + env_origins:
        if origin not in origins:
            origins.append(origin)


_refresh_origins()
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=False,
    allow_methods=["DELETE", "GET", "POST"],
    allow_headers=["X-Pairing-Token", "Content-Type"],
)
manager = DeliveryManager(require_api_key=False)
API_SESSION_ID = uuid.uuid4().hex


@app.get("/health")
def health() -> dict[str, str | bool]:
    return {
        "status": "ok",
        "version": "0.1.0",
        "session_id": API_SESSION_ID,
        "provider_configured": bool(configured_env_value(manager.providers.default().api_key_env)),
    }


@app.get("/runs", dependencies=[Depends(require_pairing_token)])
def list_runs() -> list[dict]:
    return [_decorate_run_with_usage(run) for run in manager.state.list_runs()]


@app.get("/usage", dependencies=[Depends(require_pairing_token)])
def usage_summary() -> dict:
    runs = [_decorate_run_with_usage(run) for run in manager.state.list_runs()]
    total = {
        "input_tokens": 0,
        "output_tokens": 0,
        "total_tokens": 0,
        "requests": 0,
        "estimated_cost_usd": 0.0,
    }
    for run in runs:
        usage = run.get("usage") or {}
        total["input_tokens"] += int(usage.get("input_tokens", 0))
        total["output_tokens"] += int(usage.get("output_tokens", 0))
        total["total_tokens"] += int(usage.get("total_tokens", 0))
        total["requests"] += int(usage.get("requests", 0))
        total["estimated_cost_usd"] += float(usage.get("estimated_cost_usd", 0.0))
    total["estimated_cost_usd"] = round(float(total["estimated_cost_usd"]), 6)
    return {
        "total": total,
        "last_run": runs[0] if runs else None,
    }


@app.get("/agents", dependencies=[Depends(require_pairing_token)])
def list_agents() -> list[dict]:
    return [_role_to_dict(role) for role in manager.registry.roles.values()]


@app.get("/agents/tool-options", dependencies=[Depends(require_pairing_token)])
def agent_tool_options() -> dict[str, list[str]]:
    tools = sorted({tool for role in manager.registry.roles.values() for tool in role.tools})
    return {"tools": tools}


@app.post("/agents/{agent_name}/tools", dependencies=[Depends(require_pairing_token)])
def update_agent_tools(agent_name: str, payload: AgentToolsUpdate) -> dict:
    try:
        next_registry = manager.registry.with_role_tools(agent_name, payload.tools)
    except KeyError:
        raise HTTPException(status_code=404, detail="agent not found") from None
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    registry_path = Path("agents/registry.yaml")
    next_registry.save(registry_path)
    manager.registry = AgentRegistry.load(registry_path)
    return _role_to_dict(manager.registry.get(agent_name))


@app.get("/settings", dependencies=[Depends(require_pairing_token)])
def settings() -> dict:
    return _settings_payload()


@app.post("/settings", dependencies=[Depends(require_pairing_token)])
def update_settings(payload: SettingsUpdate) -> dict:
    _write_runtime_config(payload.workspace_root)
    _write_models_config(payload.provider)
    if payload.budget is not None:
        _write_budgets_config(payload.budget)
    _write_allowlists_config(payload.dashboard_origins, payload.command_prefixes)
    _reload_runtime_settings()
    return _settings_payload()


@app.post("/settings/reset", dependencies=[Depends(require_pairing_token)])
def reset_settings() -> dict:
    _write_json(CONFIGS / "models.json", DEFAULT_MODELS_CONFIG)
    _write_json(CONFIGS / "allowlists.json", DEFAULT_ALLOWLISTS_CONFIG)
    _write_json(CONFIGS / "budgets.json", DEFAULT_BUDGETS_CONFIG)
    _write_json(RUNTIME_CONFIG, DEFAULT_RUNTIME_CONFIG)
    _reload_runtime_settings()
    return _settings_payload()


def _settings_payload() -> dict:
    default_provider = manager.providers.default()
    return {
        "workspace_root": str(manager.root.resolve()),
        "projects_root": str(manager.projects_root.resolve()),
        "config_root": str(CONFIGS.resolve()),
        "backend_session_id": API_SESSION_ID,
        "provider": {
            "name": default_provider.name,
            "base_url": default_provider.base_url,
            "base_url_env": default_provider.base_url_env,
            "api_key_env": default_provider.api_key_env,
            "api_key_configured": bool(configured_env_value(default_provider.api_key_env)),
            "default_model": default_provider.default_model,
            "cost_per_million_input": default_provider.cost_per_million_input,
            "cost_per_million_output": default_provider.cost_per_million_output,
        },
        "budget": {
            "hard_token_ceiling": manager.budget.hard_token_ceiling,
        },
        "dashboard_origins": allowlists.dashboard_origins,
        "command_prefixes": [" ".join(prefix) for prefix in allowlists.command_prefixes],
    }


def _decorate_run_with_usage(run: dict) -> dict:
    usage = _usage_for_run(run)
    metadata = dict(run.get("metadata") or {})
    if usage:
        metadata["usage"] = usage
    return {
        **run,
        "metadata": metadata,
        "usage": usage,
    }


def _usage_for_run(run: dict) -> dict:
    metadata_usage = (run.get("metadata") or {}).get("usage")
    if isinstance(metadata_usage, dict):
        return metadata_usage

    project_id = run.get("project_id") or (run.get("metadata") or {}).get("project_id")
    if not project_id:
        return _empty_usage()
    trace_path = manager.projects_root / str(project_id) / "traces" / "agents_sdk_run.json"
    if not trace_path.exists():
        return _empty_usage()
    try:
        trace = json.loads(trace_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return _empty_usage()
    usage = trace.get("usage")
    if not isinstance(usage, dict):
        return _empty_usage()

    provider = manager.providers.default()
    input_tokens = int(usage.get("input_tokens", 0))
    output_tokens = int(usage.get("output_tokens", 0))
    model = str(trace.get("model") or provider.default_model)
    try:
        estimated_cost = manager.providers.estimate_cost(model, input_tokens, output_tokens)
    except RuntimeError:
        estimated_cost = manager.providers.estimate_cost(
            provider.default_model,
            input_tokens,
            output_tokens,
        )
    return {
        "provider": str(trace.get("provider") or provider.name),
        "model": model,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": int(usage.get("total_tokens", input_tokens + output_tokens)),
        "requests": int(usage.get("requests", 0)),
        "raw_response_count": int(trace.get("raw_response_count", 0)),
        "estimated_cost_usd": round(estimated_cost, 6),
    }


def _empty_usage() -> dict[str, float | int | str]:
    provider = manager.providers.default()
    return {
        "provider": provider.name,
        "model": provider.default_model,
        "input_tokens": 0,
        "output_tokens": 0,
        "total_tokens": 0,
        "requests": 0,
        "raw_response_count": 0,
        "estimated_cost_usd": 0.0,
    }


@app.post("/runs", dependencies=[Depends(require_pairing_token)])
def create_run(payload: RunCreate) -> dict:
    if not payload.request.strip():
        raise HTTPException(status_code=422, detail="project request is required")
    _require_provider_for_build()
    return _decorate_run_with_usage(manager.start(payload.request))


@app.delete("/runs/{run_id}", dependencies=[Depends(require_pairing_token)])
def delete_run(run_id: str) -> dict[str, str]:
    run = manager.state.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    if run["status"] == "running" and run["metadata"].get("stage"):
        raise HTTPException(status_code=409, detail="wait for the build to finish before deleting it")
    project_id = str(run["project_id"])
    project_root = _project_root(project_id, manager.projects_root)
    if not project_root.exists():
        raise HTTPException(
            status_code=409,
            detail=f"project workspace is missing for run {run_id}: {project_root}",
        )
    _remove_tree(project_root)
    _delete_company_artifacts(project_id, manager.root)
    deleted = manager.state.delete_run(run_id)
    return {
        "run_id": deleted["run_id"],
        "project_id": deleted["project_id"],
        "status": "deleted",
    }


@app.get("/runs/{run_id}", dependencies=[Depends(require_pairing_token)])
def get_run(run_id: str) -> dict:
    run = manager.state.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    return _decorate_run_with_usage(run)


@app.get("/runs/{run_id}/events", dependencies=[Depends(require_pairing_token)])
def run_events(run_id: str) -> StreamingResponse:
    state = manager.state
    if state.get_run(run_id) is None:
        raise HTTPException(status_code=404, detail="run not found")

    async def stream():
        last_id = 0
        while True:
            run = await run_in_threadpool(state.get_run, run_id)
            events = await run_in_threadpool(state.events, run_id, after_id=last_id)
            for event in events:
                last_id = event["id"]
                yield f"data: {json.dumps(event)}\n\n"
            if not run or run["status"] != "running":
                return
            await asyncio.sleep(0.75)

    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


@app.get("/runs/{run_id}/conversation", dependencies=[Depends(require_pairing_token)])
def run_conversation(run_id: str) -> list[dict]:
    if manager.state.get_run(run_id) is None:
        raise HTTPException(status_code=404, detail="run not found")
    return manager.state.conversation(run_id)


@app.post("/runs/{run_id}/conversation", dependencies=[Depends(require_pairing_token)])
def continue_conversation(run_id: str, payload: ConversationCreate) -> dict:
    message = payload.message.strip()
    if not message:
        raise HTTPException(status_code=400, detail="message is required")
    run = manager.state.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    _require_provider_for_build()
    manager.state.add_conversation_message(
        run_id,
        "user",
        "User",
        message,
        {"kind": "follow_up_requirement"},
    )
    project_root = _project_root(str(run["project_id"]), manager.projects_root)
    follow_up_request = _follow_up_request(run, project_root, message)
    manager.state.add_conversation_message(
        run_id,
        "delivery_manager",
        "Delivery Manager",
        "I captured that change request and started a revised project build.",
        {"kind": "revision_started"},
    )
    new_run = manager.start(follow_up_request, parent_run_id=run_id)
    manager.state.add_conversation_message(
        run_id,
        "delivery_manager",
        "Delivery Manager",
        f"Revision build `{new_run['project_id']}` is now running.",
        {"kind": "revision_started", "child_run_id": new_run["run_id"]},
    )
    return _decorate_run_with_usage(new_run)


@app.get("/runs/{run_id}/artifacts", dependencies=[Depends(require_pairing_token)])
def run_artifacts(run_id: str) -> list[dict]:
    run = manager.state.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    project_root = manager.projects_root / run["project_id"]
    return _run_artifacts(project_root)


@app.get("/runs/{run_id}/artifacts/{artifact_id}", dependencies=[Depends(require_pairing_token)])
def run_artifact(run_id: str, artifact_id: str) -> dict[str, str]:
    run = manager.state.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    project_root = manager.projects_root / run["project_id"]
    artifacts = _run_artifacts(project_root)
    match = next((item for item in artifacts if item["artifact_id"] == artifact_id), None)
    if match is None:
        raise HTTPException(status_code=404, detail="artifact not found")
    path = (project_root / match["path"]).resolve()
    if project_root.resolve() not in path.parents:
        raise HTTPException(status_code=403, detail="artifact path escapes project")
    if not path.exists() or not path.is_file():
        raise HTTPException(status_code=404, detail="artifact file not found")
    try:
        content = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise HTTPException(status_code=415, detail="download the project to open this binary file") from None
    return {"artifact_id": artifact_id, "content": content}


@app.get("/runs/{run_id}/product", dependencies=[Depends(require_pairing_token)])
def run_product(run_id: str) -> dict:
    project_root = _project_root_for_run(run_id)
    product_root = _product_root(project_root)
    manifest = _read_product_metadata(product_root / "manifest.json")
    if manifest.get("manifest_version") not in (2, 3):
        manifest = {}
    package = manifest or _read_product_metadata(product_root / "package.json")
    preview_path, preview_html = _product_preview(product_root, manifest)
    root_label = product_root.relative_to(project_root).as_posix()
    files = []
    for path in _product_files(product_root):
        relative = path.relative_to(product_root).as_posix()
        files.append({
            "path": path.relative_to(project_root).as_posix(),
            "product_path": relative,
            "extension_path": relative,
            "size": path.stat().st_size,
            "kind": "generated_product",
        })
    return {
        "run_id": run_id,
        "project_id": project_root.name,
        "name": str(package.get("name") or project_root.name),
        "version": str(package.get("version") or ""),
        "manifest": manifest,
        "product_root": root_label,
        "extension_root": root_label,
        "files": files,
        "download_filename": f"{project_root.name}.zip",
        "preview": {
            "path": preview_path.relative_to(product_root).as_posix() if preview_path else None,
            "html": preview_html,
            "available": preview_html is not None,
        },
    }


@app.get("/runs/{run_id}/product/download", dependencies=[Depends(require_pairing_token)])
def download_run_product(run_id: str) -> Response:
    project_root = _project_root_for_run(run_id)
    product_root = _product_root(project_root)
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in _product_files(product_root):
            archive.write(path, path.relative_to(product_root).as_posix())
    filename = f"{project_root.name}.zip"
    disposition = (
        f'attachment; filename="{filename}"' if filename.isascii()
        else f"attachment; filename=project.zip; filename*=UTF-8''{quote(filename)}"
    )
    return Response(
        content=buffer.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": disposition},
    )


@app.get("/runs/{run_id}/approvals", dependencies=[Depends(require_pairing_token)])
def run_approvals(run_id: str) -> list[dict]:
    if manager.state.get_run(run_id) is None:
        raise HTTPException(status_code=404, detail="run not found")
    return manager.state.list_approvals(run_id)


@app.post("/runs/{run_id}/approvals/{approval_id}", dependencies=[Depends(require_pairing_token)])
def decide_approval(run_id: str, approval_id: str, payload: ApprovalDecision) -> dict:
    if manager.state.get_run(run_id) is None:
        raise HTTPException(status_code=404, detail="run not found")
    try:
        return manager.state.decide_approval(run_id, approval_id, payload.approved)
    except KeyError:
        raise HTTPException(status_code=404, detail="approval not found") from None


@app.post("/runs/{run_id}/pause", dependencies=[Depends(require_pairing_token)])
def pause_run(run_id: str) -> dict[str, str]:
    manager.state.update_status(run_id, "blocked")
    return {"run_id": run_id, "status": "blocked"}


@app.post("/runs/{run_id}/resume", dependencies=[Depends(require_pairing_token)])
def resume_run(run_id: str) -> dict[str, str]:
    manager.state.update_status(run_id, "running")
    return {"run_id": run_id, "status": "running"}


def _required_env(name: str) -> str:
    value = configured_env_value(name)
    if not value:
        raise RuntimeError(f"missing API configuration: set {name}")
    return value


def _require_provider_for_build() -> None:
    key_name = manager.providers.default().api_key_env
    if not configured_env_value(key_name):
        raise HTTPException(status_code=503, detail=f"configure {key_name} on the backend to start a build")


def _project_root(project_id: str, projects_root: Path) -> Path:
    projects_root = projects_root.resolve()
    path = (projects_root / project_id).resolve()
    if path == projects_root or projects_root not in path.parents:
        raise HTTPException(status_code=403, detail="project path escapes projects root")
    return path


def _project_root_for_run(run_id: str) -> Path:
    run = manager.state.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    return _project_root(str(run["project_id"]), manager.projects_root)


def _follow_up_request(run: dict, project_root: Path, message: str) -> str:
    summary = _read_product_summary_from_conversation(str(run["run_id"]))
    return (
        "Revise the existing software project based on this follow-up.\n\n"
        f"Previous project: {run['project_id']}\n"
        f"Previous request: {str(run['request'])[:2000]}\n\n"
        f"New user requirement:\n{message}\n\n"
        f"Current product summary:\n{(summary or 'No saved summary.')[:2000]}\n\n"
        "The following JSON contains existing source files for reference. Preserve unrelated "
        "behavior and return the full updated project.\n"
        f"{_revision_sources(project_root)}"
    )


def _revision_sources(project_root: Path) -> str:
    try:
        root = _product_root(project_root)
    except HTTPException:
        return "[]"
    remaining = 12000
    sources = []
    for path in _product_files(root):
        if path.name in {"package-lock.json", "pnpm-lock.yaml", "yarn.lock"}:
            continue
        try:
            if path.stat().st_size > remaining:
                continue
            content = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            continue
        sources.append({"path": path.relative_to(root).as_posix(), "content": content})
        remaining -= len(content) + len(sources[-1]["path"]) + 32
    return json.dumps(sources, ensure_ascii=False)


def _read_product_summary_from_conversation(run_id: str) -> str | None:
    for message in reversed(manager.state.conversation(run_id)):
        if message.get("metadata", {}).get("kind") == "product_summary":
            return str(message.get("content") or "").strip()
    return None


def _run_artifacts(project_root: Path) -> list[dict]:
    index = project_root / "artifact_index.json"
    indexed = json.loads(index.read_text(encoding="utf-8")) if index.exists() else []
    by_id = {item["artifact_id"]: item for item in indexed}
    for item in _generated_product_artifacts(project_root):
        by_id.setdefault(item["artifact_id"], item)
    return list(by_id.values())


def _product_root(project_root: Path) -> Path:
    implementation = project_root / "implementation"
    if implementation.is_dir() and implementation.resolve().parent == project_root:
        candidates = sorted(implementation.glob("generated_*"))
        for path in [*candidates, implementation]:
            if path.is_dir() and path.resolve() == path and next(_product_files(path), None):
                return path
    raise HTTPException(status_code=404, detail="generated project files are missing")


def _read_product_metadata(path: Path) -> dict:
    try:
        if path.is_symlink():
            return {}
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


_RUNTIME_DIRS = {
    ".git", ".tmp", ".venv", "venv", ".next", ".pytest_cache", ".mypy_cache",
    ".ruff_cache", "__pycache__", "node_modules", "tests_runtime",
}


def _product_files(root: Path):
    for current, dirs, files in os.walk(root):
        directory = Path(current)
        dirs[:] = sorted(
            name for name in dirs
            if name not in _RUNTIME_DIRS and (directory / name).resolve().parent == directory.resolve()
        )
        for name in sorted(files):
            path = directory / name
            if (
                name == "generation_manifest.json"
                or (name.startswith(".env") and name != ".env.example")
                or path.suffix in {".pyc", ".pyo"}
                or path.is_symlink()
                or not path.is_file()
            ):
                continue
            yield path


def _product_preview(root: Path, manifest: dict) -> tuple[Path | None, str | None]:
    candidates = []
    if manifest:
        action = manifest.get("action") or manifest.get("browser_action")
        if isinstance(action, dict):
            candidates.append(action.get("default_popup"))
        options = manifest.get("options_ui")
        if isinstance(options, dict):
            candidates.append(options.get("page"))
        candidates.extend([manifest.get("options_page"), "popup.html", "options.html"])
    candidates.extend(["index.html", "public/index.html"])
    for candidate in candidates:
        if not isinstance(candidate, str):
            continue
        path = _safe_preview_file(root, root, candidate)
        if path and path.suffix.lower() in {".html", ".htm"}:
            try:
                return path, _inline_preview_html(root, path, bool(manifest))
            except (OSError, UnicodeError):
                continue
    return None, None


def _safe_preview_file(root: Path, directory: Path, reference: str) -> Path | None:
    relative = re.split(r"[?#]", reference, maxsplit=1)[0].strip().replace("\\", "/")
    if not relative or ":" in relative or relative.startswith("/"):
        return None
    candidate = (directory / relative).resolve()
    if root not in candidate.parents or not candidate.is_file():
        return None
    if _RUNTIME_DIRS.intersection(candidate.relative_to(root).parts):
        return None
    return candidate


def _inline_preview_html(root: Path, path: Path, chrome_extension: bool) -> str:
    def inline_script(match: re.Match) -> str:
        script = _safe_preview_file(root, path.parent, match.group("file"))
        if script is None or script.suffix.lower() not in {".js", ".mjs", ".cjs"}:
            return match.group(0)
        content = re.sub(r"</script", r"<\\/script", script.read_text(encoding="utf-8"), flags=re.I)
        return f"<script{match.group('attrs')}{match.group('tail')}>\n{content}\n</script>"

    def inline_stylesheet(match: re.Match) -> str:
        if "stylesheet" not in f"{match.group('attrs')} {match.group('tail')}".lower():
            return match.group(0)
        stylesheet = _safe_preview_file(root, path.parent, match.group("file"))
        if stylesheet is None or stylesheet.suffix.lower() != ".css":
            return match.group(0)
        return f"<style>\n{stylesheet.read_text(encoding='utf-8')}\n</style>"

    html = path.read_text(encoding="utf-8")
    html = re.sub(
        r"<script(?P<attrs>[^>]*)\s+src=[\"'](?P<file>[^\"']+)[\"'](?P<tail>[^>]*)>\s*</script>",
        inline_script,
        html,
        flags=re.I,
    )
    html = re.sub(
        r"<link(?P<attrs>[^>]*)\s+href=[\"'](?P<file>[^\"']+)[\"'](?P<tail>[^>]*)>",
        inline_stylesheet,
        html,
        flags=re.I,
    )
    head = (
        "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; "
        "script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; "
        "font-src data:; form-action 'none'; base-uri 'none'\">"
    )
    if chrome_extension:
        head += (
            "<script>window.chrome={storage:{local:{get:(_,cb)=>cb&&cb({}),"
            "set:(_,cb)=>cb&&cb(),remove:(_,cb)=>cb&&cb()}},runtime:{"
            "sendMessage:()=>Promise.resolve(),getURL:(p)=>p},tabs:{query:()=>Promise.resolve([])}};</script>"
        )
    head_tag = re.search(r"<head(?:\s[^>]*)?>", html, flags=re.I)
    if head_tag:
        return html[:head_tag.end()] + head + html[head_tag.end():]
    # Keep the doctype in front of the preview content.
    doctype = re.match(r"\s*<!doctype[^>]*>", html, flags=re.I)
    offset = doctype.end() if doctype else 0
    return html[:offset] + head + html[offset:]


def _generated_product_artifacts(project_root: Path) -> list[dict]:
    implementation_root = project_root / "implementation"
    return [
        {
            "artifact_id": sha1(relative_path.encode("utf-8")).hexdigest()[:12],
            "path": relative_path,
            "kind": "generated_product",
            "created_at": datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(),
            "title": relative_path,
            "description": "Generated project file",
        }
        for path in _product_files(implementation_root)
        for relative_path in [path.relative_to(project_root).as_posix()]
    ]


def _role_to_dict(role) -> dict:
    return {
        "name": role.name,
        "prompt_path": role.prompt_path,
        "tools": role.tools,
        "skills": role.skills,
        "model": role.model,
    }


def _write_runtime_config(workspace_root: str) -> None:
    raw = workspace_root.strip()
    if not raw:
        raise HTTPException(status_code=400, detail="workspace root is required")
    path = Path(raw)
    resolved = path if path.is_absolute() else ROOT / path
    try:
        resolved.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise HTTPException(status_code=400, detail=f"invalid workspace root: {exc}") from None
    stored = str(path) if path.is_absolute() else path.as_posix()
    _write_json(RUNTIME_CONFIG, {"workspace_root": stored})


def _write_models_config(provider: ProviderSettingsUpdate) -> None:
    values = {
        "base_url": provider.base_url.strip(),
        "base_url_env": (provider.base_url_env or "").strip(),
        "api_key_env": provider.api_key_env.strip(),
        "default_model": provider.default_model.strip(),
        "cost_per_million_input": provider.cost_per_million_input,
        "cost_per_million_output": provider.cost_per_million_output,
    }
    missing = [key for key in ["base_url", "api_key_env", "default_model"] if not values[key]]
    if missing:
        raise HTTPException(status_code=400, detail=f"provider setting required: {', '.join(missing)}")
    config = {"providers": {"tritonai": values}}
    _write_json(CONFIGS / "models.json", config)
    try:
        ProviderRoster.from_json(CONFIGS / "models.json")
    except Exception as exc:
        _write_json(CONFIGS / "models.json", DEFAULT_MODELS_CONFIG)
        raise HTTPException(status_code=400, detail=str(exc)) from None


def _write_budgets_config(budget: BudgetSettingsUpdate) -> None:
    if budget.hard_token_ceiling <= 0:
        raise HTTPException(status_code=400, detail="hard token ceiling must be greater than 0")
    existing = _read_json(CONFIGS / "budgets.json") if (CONFIGS / "budgets.json").exists() else DEFAULT_BUDGETS_CONFIG
    config = dict(existing)
    roles = config.get("roles") or DEFAULT_BUDGETS_CONFIG["roles"]
    config["roles"] = roles
    config["global"] = {"hard_token_ceiling": budget.hard_token_ceiling}
    _write_json(CONFIGS / "budgets.json", config)
    try:
        DeliveryManager(root=manager.root)
    except Exception as exc:
        _write_json(CONFIGS / "budgets.json", existing)
        raise HTTPException(status_code=400, detail=str(exc)) from None


def _write_allowlists_config(dashboard_origins: list[str], command_prefixes: list[str]) -> None:
    origins_config = _dedupe_required(dashboard_origins, "dashboard origins")
    commands = [_command_prefix(line) for line in command_prefixes if line.strip()]
    if not commands:
        raise HTTPException(status_code=400, detail="command allowlist must include at least one command")
    config = dict(DEFAULT_ALLOWLISTS_CONFIG)
    config["dashboard_origins"] = origins_config
    config["commands"] = commands
    _write_json(CONFIGS / "allowlists.json", config)
    try:
        load_allowlists()
    except Exception as exc:
        _write_json(CONFIGS / "allowlists.json", DEFAULT_ALLOWLISTS_CONFIG)
        raise HTTPException(status_code=400, detail=str(exc)) from None


def _reload_runtime_settings() -> None:
    global allowlists, manager
    allowlists = load_allowlists()
    _refresh_origins()
    manager = DeliveryManager(root=configured_workspace_root(), require_api_key=False)


def _write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _dedupe_required(values: list[str], label: str) -> list[str]:
    seen: set[str] = set()
    cleaned: list[str] = []
    for value in values:
        item = str(value).strip()
        if not item or item in seen:
            continue
        seen.add(item)
        cleaned.append(item)
    if not cleaned:
        raise HTTPException(status_code=400, detail=f"{label} must include at least one value")
    return cleaned


def _command_prefix(line: str) -> list[str]:
    parts = [part for part in line.split() if part]
    if not parts:
        raise HTTPException(status_code=400, detail="empty command prefix")
    return parts


def _remove_tree(path: Path) -> None:
    try:
        shutil.rmtree(path, onerror=_handle_remove_readonly)
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"failed to delete {path}: {exc}") from exc


def _handle_remove_readonly(function, path: str, exc_info) -> None:
    os.chmod(path, stat.S_IWRITE)
    function(path)


def _delete_company_artifacts(project_id: str, workspace_root: Path | None = None) -> None:
    workspace_root = workspace_root or configured_workspace_root()
    company_root = workspace_root / "company"
    ceo_office = (company_root / "ceo_office" / project_id).resolve()
    ceo_root = (company_root / "ceo_office").resolve()
    if ceo_office.exists():
        if ceo_office == ceo_root or ceo_root not in ceo_office.parents:
            raise HTTPException(status_code=403, detail="user report workspace path escapes workspace")
        _remove_tree(ceo_office)

    meetings_root = (company_root / "meetings").resolve()
    for path in [
        (meetings_root / f"{project_id}.jsonl").resolve(),
        (meetings_root / f"{project_id}_minutes.md").resolve(),
    ]:
        if path.exists():
            if meetings_root not in path.parents:
                raise HTTPException(status_code=403, detail="Meeting Room path escapes workspace")
            try:
                path.unlink()
            except OSError as exc:
                raise HTTPException(status_code=500, detail=f"failed to delete {path}: {exc}") from exc
    _remove_meeting_index_row(meetings_root / "index.json", project_id)


def _remove_meeting_index_row(index_path: Path, project_id: str) -> None:
    if not index_path.exists():
        return
    rows = json.loads(index_path.read_text(encoding="utf-8"))
    next_rows = [row for row in rows if row.get("project_id") != project_id]
    index_path.write_text(json.dumps(next_rows, indent=2) + "\n", encoding="utf-8")
