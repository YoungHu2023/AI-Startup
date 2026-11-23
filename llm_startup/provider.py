from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ModelProvider:
    name: str
    base_url_default: str
    base_url_env: str | None
    api_key_env: str
    default_model: str
    cost_per_million_input: float
    cost_per_million_output: float

    @property
    def base_url(self) -> str:
        if self.base_url_env:
            configured = configured_env_value(self.base_url_env)
            if configured:
                return configured
        return self.base_url_default

    @property
    def api_key(self) -> str:
        key = configured_env_value(self.api_key_env)
        if not key:
            raise RuntimeError(
                f"missing API configuration: set {self.api_key_env} for provider {self.name}"
            )
        return key

    def litellm_model(self, model_name: str) -> str:
        if "/" in model_name:
            return model_name
        return f"openai/{model_name}"


class ProviderRoster:
    def __init__(self, providers: dict[str, ModelProvider]):
        self.providers = providers

    @classmethod
    def from_json(cls, path: Path, *, require_api_key: bool = True) -> "ProviderRoster":
        raw = json.loads(path.read_text(encoding="utf-8"))
        providers = {}
        for name, values in raw["providers"].items():
            providers[name] = ModelProvider(
                name=name,
                base_url_default=str(values["base_url"]),
                base_url_env=str(values.get("base_url_env", "")).strip() or None,
                api_key_env=str(values["api_key_env"]),
                default_model=str(values["default_model"]),
                cost_per_million_input=float(values.get("cost_per_million_input", 0)),
                cost_per_million_output=float(values.get("cost_per_million_output", 0)),
            )
        roster = cls(providers)
        default = roster.default()
        if require_api_key:
            default.api_key
        return roster

    def default(self) -> ModelProvider:
        try:
            return self.providers["tritonai"]
        except KeyError as exc:
            raise RuntimeError("models config must define the default provider: tritonai") from exc

    def estimate_cost(self, model: str, input_tokens: int, output_tokens: int) -> float:
        for provider in self.providers.values():
            if model == provider.default_model:
                return (
                    input_tokens * provider.cost_per_million_input
                    + output_tokens * provider.cost_per_million_output
                ) / 1_000_000
        raise RuntimeError(f"no provider cost configuration found for model: {model}")


def configured_env_value(name: str) -> str:
    value = os.getenv(name, "").strip()
    if value:
        return value
    dotenv = Path(".env")
    if not dotenv.exists():
        return ""
    for line in dotenv.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, raw_value = stripped.split("=", 1)
        if key.strip() == name:
            return raw_value.strip().strip("'\"")
    return ""
