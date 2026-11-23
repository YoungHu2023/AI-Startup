from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from llm_startup.allowlists import load_allowlists


@dataclass
class CommandResult:
    command: list[str]
    returncode: int
    stdout: str
    stderr: str


class WorkspaceSandbox:
    def __init__(self, root: Path):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        self.allowlists = load_allowlists()

    def assert_inside(self, path: Path) -> Path:
        resolved_root = self.root.resolve()
        resolved = path.resolve()
        if resolved != resolved_root and resolved_root not in resolved.parents:
            raise ValueError(f"path escapes sandbox: {path}")
        return resolved

    def write_text(self, relative_path: str, content: str) -> Path:
        path = self.assert_inside(self.root / relative_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def write_json(self, relative_path: str, payload: object) -> Path:
        return self.write_text(relative_path, json.dumps(payload, indent=2) + "\n")

    def run(
        self, command: list[str], timeout: int = 30, *, python_executable: Path | None = None
    ) -> CommandResult:
        if not any(
            tuple(command[: len(prefix)]) == prefix for prefix in self.allowlists.command_prefixes
        ):
            raise PermissionError(f"command requires approval or is not allowlisted: {' '.join(command)}")
        self.assert_command_paths_inside(command)
        if command[0] == "python" and python_executable is not None:
            execution_command = [str(python_executable), *command[1:]]
        else:
            execution_command = _resolve_command_executable(command)
        completed = subprocess.run(
            execution_command,
            cwd=self.root,
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            timeout=timeout,
            check=False,
        )
        return CommandResult(command, completed.returncode, completed.stdout, completed.stderr)

    def assert_command_paths_inside(self, command: list[str]) -> None:
        for arg in command[1:]:
            for value in _path_values(arg):
                self.assert_inside(self.root / value)

    def init_git(self) -> CommandResult:
        result = self.run(["git", "init"])
        if result.returncode != 0:
            output = (result.stderr or result.stdout).strip()
            raise RuntimeError(f"required command failed: git init\n{output}")
        return result


def _path_values(arg: str) -> list[str]:
    value = arg.strip()
    if not value or value.startswith("-") and "=" not in value:
        return []
    if "=" in value and value.startswith("-"):
        value = value.split("=", 1)[1].strip()
    value = value.strip("\"'")
    if not _looks_like_path(value):
        return []
    return [value]


def _looks_like_path(value: str) -> bool:
    return (
        value in {".", ".."}
        or value.startswith(("./", "../", ".\\", "..\\"))
        or "/" in value
        or "\\" in value
        or re.match(r"^[A-Za-z]:", value) is not None
    )


def _resolve_command_executable(command: list[str]) -> list[str]:
    if os.name != "nt" or not command:
        return command
    executable = command[0]
    if Path(executable).suffix:
        return command
    resolved = shutil.which(executable)
    if not resolved:
        return command
    return [resolved, *command[1:]]
