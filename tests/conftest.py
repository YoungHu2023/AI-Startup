from __future__ import annotations

import os
import gc
import shutil
import stat
import sys
import time
from pathlib import Path
from uuid import uuid4

import pytest


REPO_ROOT = Path(__file__).resolve().parents[1]
TESTS_RUNTIME = REPO_ROOT / "tests_runtime"
TEST_WORK_ROOT = REPO_ROOT / ".t"
PYCACHE_ROOTS = [REPO_ROOT / "llm_startup", REPO_ROOT / "tests"]


sys.dont_write_bytecode = True


def _remove_path_inside(path: Path, root: Path) -> None:
    resolved_root = root.resolve()
    resolved = path.resolve()
    if resolved != resolved_root and resolved_root not in resolved.parents:
        raise RuntimeError(f"refusing to remove path outside test runtime: {path}")
    for attempt in range(8):
        try:
            if path.is_dir():
                shutil.rmtree(path, onerror=_handle_remove_readonly)
            elif path.exists():
                path.unlink()
            return
        except PermissionError:
            if attempt == 7:
                raise
            gc.collect()
            time.sleep(0.25)


def _handle_remove_readonly(function, path: str, exc_info) -> None:
    os.chmod(path, stat.S_IWRITE)
    function(path)


@pytest.fixture(autouse=True)
def clean_new_tests_runtime_entries():
    before = set(TESTS_RUNTIME.iterdir()) if TESTS_RUNTIME.exists() else set()
    yield
    if not TESTS_RUNTIME.exists():
        return
    after = set(TESTS_RUNTIME.iterdir())
    for path in after - before:
        _remove_path_inside(path, TESTS_RUNTIME)
    if not before and TESTS_RUNTIME.exists() and not any(TESTS_RUNTIME.iterdir()):
        TESTS_RUNTIME.rmdir()


@pytest.fixture(scope="session", autouse=True)
def clean_pycache_dirs():
    yield
    pycache_dirs = {
        path
        for root in PYCACHE_ROOTS
        if root.exists()
        for path in root.rglob("__pycache__")
    }
    for path in sorted(pycache_dirs, reverse=True):
        _remove_path_inside(path, REPO_ROOT)


@pytest.fixture
def isolated_workspace(monkeypatch: pytest.MonkeyPatch) -> Path:
    workspace = TEST_WORK_ROOT / f"w_{uuid4().hex[:8]}"
    workspace.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("LLM_STARTUP_WORKSPACE_ROOT", str(workspace))
    yield workspace
    if workspace.exists():
        _remove_path_inside(workspace, TEST_WORK_ROOT)
    if TEST_WORK_ROOT.exists() and not any(TEST_WORK_ROOT.iterdir()):
        TEST_WORK_ROOT.rmdir()
