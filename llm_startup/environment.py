from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class EnvironmentCheck:
    id: str
    status: str
    evidence: str


@dataclass(frozen=True)
class ProductEnvironment:
    implementation_root: Path
    python_venv: Path | None
    python_executable: Path | None
    checks: list[EnvironmentCheck]
    python_requirements: list[str]
    node_install: str

    @property
    def passed(self) -> bool:
        return all(check.status in {"passed", "skipped"} for check in self.checks)

    def to_dict(self) -> dict[str, Any]:
        return {
            "implementation_root": str(self.implementation_root),
            "python_venv": str(self.python_venv) if self.python_venv else None,
            "python_executable": str(self.python_executable) if self.python_executable else None,
            "python_requirements": self.python_requirements,
            "node_install": self.node_install,
            "passed": self.passed,
            "checks": [check.__dict__ for check in self.checks],
        }


class ProductEnvironmentManager:
    """Creates per-generated-product runtime environments.

    Python package dependencies are isolated in `.venv` under the generated product root. Node
    dependencies, when declared by `package.json`, are installed into that product's `node_modules`.
    Both locations are ignored by product git commits and product downloads.
    """

    def __init__(self, implementation_root: Path) -> None:
        self.implementation_root = implementation_root

    def prepare(self) -> ProductEnvironment:
        root = self._assert_inside(self.implementation_root)
        root.mkdir(parents=True, exist_ok=True)
        self._ensure_gitignore(root)

        checks: list[EnvironmentCheck] = []
        python_requirements = self._python_requirement_files(root)
        venv_path = None
        python_executable = None
        pip_passed = False
        if python_requirements or (root / "pyproject.toml").is_file() or any(root.rglob("*.py")):
            venv_path = root / ".venv"
            python_executable = self._venv_python(venv_path)
            venv_output, venv_passed = self._run(
                [sys.executable, "-m", "venv", "--without-pip", str(venv_path)],
                root,
                env_overrides=self._workspace_temp_env(root),
            )
            checks.append(
                EnvironmentCheck(
                    "environment:python_venv",
                    "passed" if venv_passed else "failed",
                    venv_output[-2000:] if not venv_passed else str(venv_path),
                )
            )
            if venv_passed and python_requirements:
                pip_output, pip_passed = self._install_bundled_pip(root, python_executable)
                checks.append(
                    EnvironmentCheck("environment:pip", "passed" if pip_passed else "failed", pip_output[-2000:])
                )
        else:
            checks.append(EnvironmentCheck("environment:python_venv", "skipped", "No Python files or dependencies."))

        for requirement in python_requirements:
            if not python_executable or not pip_passed:
                checks.append(
                    EnvironmentCheck(
                        f"environment:pip_install:{requirement}",
                        "failed",
                        f"missing install-capable virtualenv python: {python_executable}",
                    )
                )
                continue
            output, passed = self._run(
                [str(python_executable), "-m", "pip", "install", "-r", requirement],
                root,
                env_overrides=self._workspace_temp_env(root),
            )
            checks.append(
                EnvironmentCheck(
                    f"environment:pip_install:{requirement}",
                    "passed" if passed else "failed",
                    output[-2000:],
                )
            )

        node_install = self._node_install_status(root)
        if node_install == "required":
            npm = shutil.which("npm") or "npm"
            output, passed = self._run([npm, "install", "--ignore-scripts", "--no-audit", "--no-fund"], root)
            checks.append(
                EnvironmentCheck(
                    "environment:npm_install",
                    "passed" if passed else "failed",
                    output[-2000:],
                )
            )
            node_install = "passed" if passed else "failed"
        elif node_install == "invalid_package_json":
            checks.append(EnvironmentCheck("environment:npm_install", "failed", "Invalid package.json object."))
        else:
            checks.append(
                EnvironmentCheck(
                    "environment:npm_install",
                    "skipped",
                    "package.json does not declare installable dependencies.",
                )
            )

        return ProductEnvironment(
            implementation_root=root,
            python_venv=venv_path,
            python_executable=python_executable,
            checks=checks,
            python_requirements=python_requirements,
            node_install=node_install,
        )

    def dependency_plan(self) -> dict[str, object]:
        root = self._assert_inside(self.implementation_root)
        return {
            "python_requirements": self._python_requirement_files(root),
            "node_install": self._node_install_status(root),
        }

    def _assert_inside(self, path: Path) -> Path:
        root = self.implementation_root.resolve()
        resolved = path.resolve()
        if resolved != root and root not in resolved.parents:
            raise ValueError(f"path escapes product environment: {path}")
        return resolved

    def _ensure_gitignore(self, root: Path) -> None:
        path = root / ".gitignore"
        existing = path.read_text(encoding="utf-8") if path.exists() else ""
        lines = existing.splitlines()
        for entry in [".venv/", ".tmp/", "node_modules/"]:
            if entry not in lines:
                lines.append(entry)
        path.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")

    @staticmethod
    def _venv_python(venv_path: Path) -> Path:
        if os.name == "nt":
            return venv_path / "Scripts" / "python.exe"
        return venv_path / "bin" / "python"

    @staticmethod
    def _python_requirement_files(root: Path) -> list[str]:
        candidates = ["requirements.txt", "requirements-dev.txt"]
        return [name for name in candidates if (root / name).is_file()]

    @staticmethod
    def _node_install_status(root: Path) -> str:
        package_path = root / "package.json"
        if not package_path.exists():
            return "not_applicable"
        try:
            package = json.loads(package_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return "invalid_package_json"
        if not isinstance(package, dict):
            return "invalid_package_json"
        dependency_keys = ["dependencies", "devDependencies", "optionalDependencies"]
        has_dependencies = any(isinstance(package.get(key), dict) and package[key] for key in dependency_keys)
        return "required" if has_dependencies else "not_required"

    def _install_bundled_pip(self, root: Path, python_executable: Path) -> tuple[str, bool]:
        if not python_executable.exists():
            return f"missing virtualenv python: {python_executable}", False
        site_output, site_passed = self._run(
            [
                str(python_executable),
                "-c",
                "import sysconfig; print(sysconfig.get_paths()['purelib'])",
            ],
            root,
        )
        if not site_passed:
            return site_output, False
        site_lines = [
            line.strip()
            for line in site_output.splitlines()
            if line.strip() and not line.startswith("$ ")
        ]
        if not site_lines:
            return "could not resolve virtualenv site-packages", False
        site_packages = Path(site_lines[0])
        pip_wheel = self._bundled_pip_wheel()
        try:
            site_packages.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(pip_wheel) as archive:
                archive.extractall(site_packages)
        except OSError as exc:
            return f"failed to install bundled pip wheel: {type(exc).__name__}: {exc}", False
        version_output, version_passed = self._run(
            [str(python_executable), "-m", "pip", "--version"],
            root,
            env_overrides=self._workspace_temp_env(root),
        )
        return version_output, version_passed

    @staticmethod
    def _bundled_pip_wheel() -> Path:
        import ensurepip

        bundled_root = Path(ensurepip.__file__).resolve().parent / "_bundled"
        wheels = sorted(bundled_root.glob("pip-*.whl"))
        if not wheels:
            raise RuntimeError(f"bundled pip wheel is missing: {bundled_root}")
        return wheels[-1]

    @staticmethod
    def _workspace_temp_env(root: Path) -> dict[str, str]:
        temp_root = root / ".tmp"
        temp_root.mkdir(parents=True, exist_ok=True)
        return {
            "TMP": str(temp_root),
            "TEMP": str(temp_root),
            "TMPDIR": str(temp_root),
        }

    @staticmethod
    def _run(
        command: list[str],
        cwd: Path,
        env_overrides: dict[str, str] | None = None,
    ) -> tuple[str, bool]:
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        if env_overrides:
            env.update(env_overrides)
        try:
            completed = subprocess.run(
                command,
                cwd=cwd,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=120,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return f"$ {' '.join(command)}\n{type(exc).__name__}: {exc}", False
        output = f"$ {' '.join(command)}\n{completed.stdout}\n{completed.stderr}"
        return output, completed.returncode == 0
