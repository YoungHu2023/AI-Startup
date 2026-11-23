from __future__ import annotations

import hashlib
from pathlib import Path


class PromptLoader:
    def __init__(self, root: Path):
        self.root = root

    def load(self, relative_path: str) -> str:
        path = self.root / relative_path
        if not path.exists():
            raise FileNotFoundError(path)
        return path.read_text(encoding="utf-8")

    def metadata(self, relative_path: str) -> dict[str, str]:
        content = self.load(relative_path)
        return {
            "prompt_path": relative_path,
            "prompt_sha": hashlib.sha256(content.encode("utf-8")).hexdigest()[:16],
            "prompt_version": "v1",
        }
