from __future__ import annotations

import json
import os
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
CONFIGS = ROOT / "configs"
WORKSPACE = ROOT / "workspace"
COMPANY = WORKSPACE / "company"
PROJECTS = WORKSPACE / "projects"
AGENTS = ROOT / "agents"
DOCS = ROOT / "docs"
EVALS = ROOT / "evals"
RUNTIME_CONFIG = CONFIGS / "runtime.json"


def configured_workspace_root() -> Path:
    env_root = os.getenv("LLM_STARTUP_WORKSPACE_ROOT", "").strip()
    if env_root:
        return Path(env_root)
    if RUNTIME_CONFIG.exists():
        payload = json.loads(RUNTIME_CONFIG.read_text(encoding="utf-8"))
        configured = str(payload.get("workspace_root", "")).strip()
        if configured:
            path = Path(configured)
            return path if path.is_absolute() else ROOT / path
    return WORKSPACE


def ensure_base_dirs(workspace: Path | None = None) -> None:
    workspace_root = workspace or WORKSPACE
    company_root = workspace_root / "company"
    projects_root = workspace_root / "projects"
    for path in [
        CONFIGS,
        workspace_root,
        company_root,
        projects_root,
        AGENTS,
        DOCS,
        EVALS,
        company_root / "meetings",
        company_root / "pair_programming",
        company_root / "study_room",
        company_root / "ceo_office",
        company_root / "roles",
        company_root / "skills",
        company_root / "prompts",
        company_root / "spawn_templates",
        company_root / "tools",
    ]:
        path.mkdir(parents=True, exist_ok=True)
