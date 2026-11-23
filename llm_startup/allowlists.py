from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from llm_startup.paths import CONFIGS


@dataclass(frozen=True)
class AllowLists:
    command_prefixes: list[tuple[str, ...]]
    dashboard_origins: list[str]


def load_allowlists(path: Path | None = None) -> AllowLists:
    config_path = path or (CONFIGS / "allowlists.json")
    if not config_path.exists():
        raise FileNotFoundError(f"allowlist config is required: {config_path}")
    payload = json.loads(config_path.read_text(encoding="utf-8"))
    commands = _parse_prefixes(payload.get("commands", []))
    origins = _dedupe_strs(payload.get("dashboard_origins", []))
    if not commands:
        raise ValueError(f"allowlist config must define at least one command prefix: {config_path}")
    if not origins:
        raise ValueError(f"allowlist config must define at least one dashboard origin: {config_path}")
    return AllowLists(commands, origins)


def _parse_prefixes(values: Iterable[Iterable[str]]) -> list[tuple[str, ...]]:
    prefixes: list[tuple[str, ...]] = []
    for item in values:
        if not item:
            continue
        prefix = tuple(str(part) for part in item if str(part))
        if prefix:
            prefixes.append(prefix)
    return prefixes


def _dedupe_strs(values: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for raw in values:
        item = str(raw).strip()
        if not item or item in seen:
            continue
        seen.add(item)
        ordered.append(item)
    return ordered
