from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any


def build_uvicorn_kwargs(host: str, port: int, reload: bool = True) -> dict[str, Any]:
    repo_root = Path(__file__).resolve().parents[2]
    workspace = repo_root / "workspace"
    reload_dirs = [
        str(path)
        for path in (
            repo_root / "llm_startup",
            repo_root / "agents",
            repo_root / "configs",
        )
        if path.exists()
    ]
    return {
        "host": host,
        "port": port,
        "reload": reload,
        "reload_dirs": reload_dirs,
        "reload_excludes": [str(workspace), str(workspace / "**"), "workspace/**"],
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Run the local AI Startup API dev server.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--no-reload", action="store_true")
    args = parser.parse_args(argv)

    import uvicorn

    uvicorn.run(
        "llm_startup.api.app:app",
        **build_uvicorn_kwargs(args.host, args.port, reload=not args.no_reload),
    )


if __name__ == "__main__":
    main()
