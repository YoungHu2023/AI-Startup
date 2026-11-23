from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class RoleSpec:
    name: str
    prompt_path: str
    tools: list[str]
    skills: list[str]
    model: str


class AgentRegistry:
    REQUIRED_ROLES = {
        "ceo_interface",
        "cto",
        "research_engineer",
        "chief_architect",
        "product_designer",
        "delivery_manager",
        "qa_verification",
        "security_safety",
        "evaluator",
        "cio",
    }

    def __init__(self, roles: dict[str, RoleSpec]):
        self.roles = roles

    @classmethod
    def load(cls, path: Path) -> "AgentRegistry":
        roles: dict[str, RoleSpec] = {}
        current: dict[str, str | list[str]] | None = None
        current_name = ""
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.rstrip()
            if not line or line.strip().startswith("#"):
                continue
            if not line.startswith(" ") and line.endswith(":"):
                current_name = line[:-1]
                current = {}
                roles[current_name] = RoleSpec(current_name, "", [], [], "")
                continue
            if current is None or ":" not in line:
                continue
            key, value = [part.strip() for part in line.split(":", 1)]
            parsed: str | list[str]
            if value.startswith("[") and value.endswith("]"):
                parsed = [item.strip().strip("'\"") for item in value[1:-1].split(",") if item.strip()]
            else:
                parsed = value.strip("'\"")
            current[key] = parsed
            roles[current_name] = RoleSpec(
                name=current_name,
                prompt_path=str(current.get("prompt_path", "")),
                tools=list(current.get("tools", [])),
                skills=list(current.get("skills", [])),
                model=str(current.get("model", "")),
            )
        cls._validate(path, roles)
        return cls(roles)

    def get(self, role: str) -> RoleSpec:
        return self.roles[role]

    def with_role_tools(self, role_name: str, tools: list[str]) -> "AgentRegistry":
        if role_name not in self.roles:
            raise KeyError(role_name)
        cleaned = _dedupe_nonempty(tools)
        if not cleaned:
            raise ValueError("agent tools must include at least one tool")
        roles = dict(self.roles)
        current = roles[role_name]
        roles[role_name] = RoleSpec(
            name=current.name,
            prompt_path=current.prompt_path,
            tools=cleaned,
            skills=list(current.skills),
            model=current.model,
        )
        self._validate(Path("agents/registry.yaml"), roles)
        return AgentRegistry(roles)

    def save(self, path: Path) -> None:
        lines: list[str] = []
        for role in self.roles.values():
            lines.extend(
                [
                    f"{role.name}:",
                    f"  prompt_path: {role.prompt_path}",
                    f"  tools: {_format_inline_list(role.tools)}",
                    f"  skills: {_format_inline_list(role.skills)}",
                    f"  model: {role.model}",
                ]
            )
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    @classmethod
    def _validate(cls, path: Path, roles: dict[str, RoleSpec]) -> None:
        if len(roles) < 2:
            raise ValueError(f"agent registry must define multiple roles: {path}")
        missing_roles = sorted(cls.REQUIRED_ROLES - roles.keys())
        if missing_roles:
            raise ValueError(f"agent registry missing required roles: {', '.join(missing_roles)}")
        invalid: list[str] = []
        for role in roles.values():
            missing_fields = []
            if not role.prompt_path:
                missing_fields.append("prompt_path")
            if not role.tools:
                missing_fields.append("tools")
            if not role.skills:
                missing_fields.append("skills")
            if not role.model:
                missing_fields.append("model")
            if missing_fields:
                invalid.append(f"{role.name} ({', '.join(missing_fields)})")
        if invalid:
            raise ValueError(f"agent registry has incomplete role definitions: {', '.join(invalid)}")


def _dedupe_nonempty(values: list[str]) -> list[str]:
    seen: set[str] = set()
    cleaned: list[str] = []
    for value in values:
        item = str(value).strip()
        if not item or item in seen:
            continue
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", item):
            raise ValueError(f"invalid tool name: {item}")
        seen.add(item)
        cleaned.append(item)
    return cleaned


def _format_inline_list(values: list[str]) -> str:
    return "[" + ", ".join(values) + "]"
