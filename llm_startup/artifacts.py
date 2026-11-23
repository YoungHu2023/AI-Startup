from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from llm_startup.models import ArtifactRef


class ArtifactStore:
    def __init__(self, project_root: Path):
        self.project_root = project_root
        self.project_root.mkdir(parents=True, exist_ok=True)
        self.index_path = self.project_root / "artifact_index.json"

    def write_text(self, relative_path: str, content: str, kind: str = "text") -> ArtifactRef:
        path = self._resolve(relative_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        artifact_id = hashlib.sha1(relative_path.encode("utf-8")).hexdigest()[:12]
        ref = ArtifactRef(artifact_id=artifact_id, path=relative_path, kind=kind)
        self._upsert(ref)
        return ref

    def write_json(self, relative_path: str, payload: Any, kind: str = "json") -> ArtifactRef:
        return self.write_text(relative_path, json.dumps(payload, indent=2) + "\n", kind=kind)

    def read_text(self, relative_path: str) -> str:
        return self._resolve(relative_path).read_text(encoding="utf-8")

    def list_refs(self) -> list[dict[str, str]]:
        if not self.index_path.exists():
            return []
        return json.loads(self.index_path.read_text(encoding="utf-8"))

    def _upsert(self, ref: ArtifactRef) -> None:
        refs = self.list_refs()
        next_refs = [item for item in refs if item["artifact_id"] != ref.artifact_id]
        next_refs.append(ref.to_dict())
        pending = self.index_path.with_suffix(".json.tmp")
        pending.write_text(json.dumps(next_refs, indent=2) + "\n", encoding="utf-8")
        pending.replace(self.index_path)

    def _resolve(self, relative_path: str) -> Path:
        if Path(relative_path).is_absolute():
            raise ValueError(f"artifact path must be relative: {relative_path}")
        root = self.project_root.resolve()
        path = (self.project_root / relative_path).resolve()
        if path != root and root not in path.parents:
            raise ValueError(f"artifact path escapes project root: {relative_path}")
        return path
