from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent


def run(command: list[str], cwd: Path = ROOT) -> None:
    print(f"$ {' '.join(command)}", flush=True)
    completed = subprocess.run(command, cwd=cwd, text=True, check=False)
    if completed.returncode != 0:
        raise SystemExit(completed.returncode)


def main() -> None:
    run([sys.executable, "-m", "pytest"])

    dashboard = ROOT / "dashboard"
    if dashboard.exists():
        npm = shutil.which("npm")
        if npm is None:
            raise SystemExit("npm is required to build the dashboard")
        run([npm, "run", "build"], cwd=dashboard)


if __name__ == "__main__":
    main()
