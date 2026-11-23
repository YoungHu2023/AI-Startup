from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from typing import Any

from llm_startup.artifacts import ArtifactStore
from llm_startup.prompts import PromptLoader
from llm_startup.provider import ModelProvider
from llm_startup.registry import AgentRegistry, RoleSpec


class AgentsSDKUnavailable(RuntimeError):
    """Raised when the required OpenAI Agents SDK runtime cannot be imported."""


@dataclass(frozen=True)
class AgentsSDKRunSummary:
    artifact_refs: list[str]
    final_output: str
    usage: dict[str, int]
    raw_response_count: int


@dataclass(frozen=True)
class GeneratedImplementation:
    artifact_refs: list[str]
    summary: str
    files: list[dict[str, str]]
    test_commands: list[list[str]]
    usage: dict[str, int]
    raw_response_count: int


class AgentsSDKHarness:
    """OpenAI Agents SDK orchestration lane for model-backed role coordination.

    The deterministic harness still owns filesystem writes, approvals, tests, and release gating.
    This class runs the required SDK agent loop, role prompts, specialist agents-as-tools, provider
    config, and trace artifacts without giving model agents direct shell or filesystem authority.
    """

    specialist_roles = (
        "ceo_interface",
        "cto",
        "research_engineer",
        "chief_architect",
        "product_designer",
        "ui_designer",
        "frontend_engineer",
        "backend_engineer",
        "cio",
    )

    def __init__(
        self,
        registry: AgentRegistry,
        provider: ModelProvider,
        prompt_loader: PromptLoader | None = None,
    ) -> None:
        self.registry = registry
        self.provider = provider
        self.prompt_loader = prompt_loader or PromptLoader(Path("."))

    def run_delivery_manager(
        self,
        project_id: str,
        request: str,
        artifacts: ArtifactStore,
        memory_context: dict[str, Any] | None = None,
    ) -> AgentsSDKRunSummary:
        return asyncio.run(self._run_delivery_manager(project_id, request, artifacts, memory_context))

    async def _run_delivery_manager(
        self,
        project_id: str,
        request: str,
        artifacts: ArtifactStore,
        memory_context: dict[str, Any] | None = None,
    ) -> AgentsSDKRunSummary:
        sdk = self._sdk()
        model = self._model(sdk, self.registry.get("delivery_manager").model)
        specialist_tools = [
            self._agent_for_role(role_name, sdk).as_tool(
                tool_name=f"consult_{role_name}",
                tool_description=f"Consult the {role_name.replace('_', ' ')} role for bounded planning input.",
                custom_output_extractor=_extract_final_output,
                max_turns=2,
            )
            for role_name in self.specialist_roles
        ]
        delivery_role = self.registry.get("delivery_manager")
        manager = sdk.Agent(
            name="Delivery Manager",
            instructions=self._instructions(
                delivery_role,
                extra=(
                    "You are coordinating this project through specialist agents exposed as tools. "
                    "Keep ownership of the final answer. Return concise Markdown with sections for "
                    "specialist input used, decisions, task order, blockers, and deterministic "
                    "artifacts the harness should still produce. Do not claim you wrote files."
                ),
            ),
            model=model,
            model_settings=sdk.ModelSettings(temperature=0.2, max_tokens=900),
            tools=specialist_tools,
        )
        result = await sdk.Runner.run(
            manager,
            (
                f"Project ID: {project_id}\n"
                f"User request: {request}\n\n"
                f"Role memory context:\n{_memory_text(memory_context)}\n\n"
                "Create the first model-backed orchestration note for this run. "
                "Use the available specialist tools only where they improve the plan."
            ),
            max_turns=6,
            run_config=sdk.RunConfig(
                workflow_name="AI Startup project planning",
                tracing_disabled=True,
                trace_include_sensitive_data=False,
                trace_metadata={
                    "project_id": project_id,
                    "provider": self.provider.name,
                    "model": self.provider.default_model,
                },
            ),
        )
        final_output = str(result.final_output)
        usage = self._usage(result.raw_responses)
        refs = [
            artifacts.write_text(
                "delivery/agents_sdk_orchestration.md",
                "# Agents SDK Orchestration\n\n" + final_output.strip() + "\n",
                kind="agents_sdk_output",
            ).path,
            artifacts.write_json(
                "traces/agents_sdk_run.json",
                {
                    "enabled": True,
                    "provider": self.provider.name,
                    "base_url": self.provider.base_url,
                    "model": self.provider.default_model,
                    "litellm_model": self.provider.litellm_model(self.provider.default_model),
                    "workflow": "AI Startup project planning",
                    "external_trace_export": "disabled",
                    "specialist_roles": list(self.specialist_roles),
                    "raw_response_count": len(result.raw_responses),
                    "usage": usage,
                    "interruption_count": len(getattr(result, "interruptions", [])),
                },
                kind="agents_sdk_trace",
            ).path,
        ]
        return AgentsSDKRunSummary(refs, final_output, usage, len(result.raw_responses))

    def run_implementation_generator(
        self,
        project_id: str,
        request: str,
        artifacts: ArtifactStore,
        memory_context: dict[str, Any] | None = None,
    ) -> GeneratedImplementation:
        return asyncio.run(self._run_implementation_generator(project_id, request, artifacts, memory_context))

    def run_implementation_repair(
        self,
        project_id: str,
        request: str,
        artifacts: ArtifactStore,
        current_files: list[dict[str, str]],
        qa_checks: list[dict[str, str]],
        qa_output: str,
        round_index: int,
        memory_context: dict[str, Any] | None = None,
    ) -> GeneratedImplementation:
        return asyncio.run(
            self._run_implementation_repair(
                project_id,
                request,
                artifacts,
                current_files,
                qa_checks,
                qa_output,
                round_index,
                memory_context,
            )
        )

    async def _run_implementation_generator(
        self,
        project_id: str,
        request: str,
        artifacts: ArtifactStore,
        memory_context: dict[str, Any] | None = None,
    ) -> GeneratedImplementation:
        sdk = self._sdk()
        role = self.registry.get("backend_engineer")
        generator = sdk.Agent(
            name="Implementation Generator",
            instructions=self._instructions(
                role,
                extra=(
                    "Generate a working software project in the requested language, framework, and "
                    "product format. When the request leaves the stack open, choose the simplest "
                    "stack that meets it. Return only valid JSON with keys: summary, files, test_commands. "
                    "files must be a list of objects with relative path and content strings. "
                    "Include a README with setup, launch, and verification commands. Declare any "
                    "required Python packages in requirements.txt and Node packages in package.json. "
                    "Keep permissions and dependencies minimal. test_commands must be a list of argv "
                    "arrays. Use locally supported commands when applicable, including python -m "
                    "unittest, python -m pytest, npm test, npm run build, and node --test. Document "
                    "extra toolchain requirements in the README."
                ),
            ),
            model=self._model(sdk, role.model),
            model_settings=sdk.ModelSettings(temperature=0.25, max_tokens=3500),
        )
        attempts: list[dict[str, Any]] = []
        result = None
        payload: dict[str, Any] | None = None
        files: list[dict[str, str]] = []
        test_commands: list[list[str]] = []
        final_error: RuntimeError | None = None
        for attempt in range(1, 4):
            result = await sdk.Runner.run(
                generator,
                self._implementation_prompt(project_id, request, memory_context, attempt, final_error),
                max_turns=4,
                run_config=sdk.RunConfig(
                    workflow_name="AI Startup project generation",
                    tracing_disabled=True,
                    trace_include_sensitive_data=False,
                    trace_metadata={
                        "project_id": project_id,
                        "provider": self.provider.name,
                        "model": self.provider.default_model,
                        "attempt": attempt,
                    },
                ),
            )
            final_output = str(result.final_output)
            try:
                payload = _parse_json_object(final_output)
                files = _validated_files(payload.get("files"))
                test_commands = _validated_test_commands(payload.get("test_commands", []))
            except RuntimeError as exc:
                final_error = exc
                attempts.append(
                    {
                        "attempt": attempt,
                        "status": "failed",
                        "error": str(exc),
                        "output_preview": final_output[:1000],
                    }
                )
                continue
            attempts.append({"attempt": attempt, "status": "passed"})
            break
        if result is None or payload is None or not files:
            error = str(final_error) if final_error else "unknown implementation generator error"
            raise RuntimeError(f"implementation generator failed after 3 attempts: {error}")
        summary = str(payload.get("summary") or "Generated implementation bundle.").strip()
        usage = self._usage(result.raw_responses)
        refs = [
            artifacts.write_text(
                "delivery/implementation_generation.md",
                "# Implementation Generation\n\n"
                f"{summary}\n\n"
                "The implementation files were produced by the model-backed generation lane and "
                "written by the local sandbox after path validation.\n",
                kind="agents_sdk_output",
            ).path,
            artifacts.write_json(
                "traces/implementation_generation.json",
                {
                    "enabled": True,
                    "provider": self.provider.name,
                    "base_url": self.provider.base_url,
                    "model": self.provider.default_model,
                    "raw_response_count": len(result.raw_responses),
                    "usage": usage,
                    "file_count": len(files),
                    "test_commands": test_commands,
                    "retry_attempts": len(attempts),
                    "attempts": attempts,
                },
                kind="agents_sdk_trace",
            ).path,
        ]
        return GeneratedImplementation(
            refs,
            summary,
            files,
            test_commands,
            usage,
            len(result.raw_responses),
        )

    def _implementation_prompt(
        self,
        project_id: str,
        request: str,
        memory_context: dict[str, Any] | None,
        attempt: int,
        previous_error: RuntimeError | None,
    ) -> str:
        retry_note = ""
        if attempt > 1 and previous_error is not None:
            retry_note = (
                "\n\nPrevious attempt failed local validation with this error:\n"
                f"{previous_error}\n"
                "Retry by returning only a valid JSON object with keys summary, files, and "
                "test_commands. Do not include markdown fences, commentary, or trailing text."
            )
        return (
            f"Project ID: {project_id}\n"
            f"User request: {request}\n\n"
            f"Role memory context:\n{_memory_text(memory_context)}\n\n"
            "Create a complete implementation of the requested software now. For a revision, "
            "use the supplied project files as source context and preserve unrelated behavior."
            f"{retry_note}"
        )

    async def _run_implementation_repair(
        self,
        project_id: str,
        request: str,
        artifacts: ArtifactStore,
        current_files: list[dict[str, str]],
        qa_checks: list[dict[str, str]],
        qa_output: str,
        round_index: int,
        memory_context: dict[str, Any] | None = None,
    ) -> GeneratedImplementation:
        sdk = self._sdk()
        role = self.registry.get("backend_engineer")
        generator = sdk.Agent(
            name="Implementation Repair Generator",
            instructions=self._instructions(
                role,
                extra=(
                    "You produced a software project and QA found failures. "
                    "Use the QA evidence to fix the issue. Return only valid JSON with keys: "
                    "summary, files, test_commands. Return a complete replacement bundle, not a "
                    "patch. Keep paths relative to the project root, dependencies minimal, and "
                    "permissions narrow."
                ),
            ),
            model=self._model(sdk, role.model),
            model_settings=sdk.ModelSettings(temperature=0.2, max_tokens=3500),
        )
        result = await sdk.Runner.run(
            generator,
            (
                f"Project ID: {project_id}\n"
                f"User request: {request}\n"
                f"Repair round: {round_index}\n\n"
                f"Role memory context:\n{_memory_text(memory_context)}\n\n"
                "Current generated files:\n"
                f"{json.dumps(_file_summaries(current_files), indent=2)}\n\n"
                "Failed QA checks and environment/test evidence:\n"
                f"{json.dumps(qa_checks, indent=2)}\n\n"
                "Captured QA output:\n"
                f"{qa_output[-4000:]}\n\n"
                "Return a complete corrected project bundle as JSON."
            ),
            max_turns=4,
            run_config=sdk.RunConfig(
                workflow_name="AI Startup project repair",
                tracing_disabled=True,
                trace_include_sensitive_data=False,
                trace_metadata={
                    "project_id": project_id,
                    "provider": self.provider.name,
                    "model": self.provider.default_model,
                    "repair_round": round_index,
                },
            ),
        )
        final_output = str(result.final_output)
        payload = _parse_json_object(final_output)
        files = _validated_files(payload.get("files"))
        test_commands = _validated_test_commands(payload.get("test_commands", []))
        summary = str(payload.get("summary") or "Repaired implementation bundle.").strip()
        usage = self._usage(result.raw_responses)
        refs = [
            artifacts.write_text(
                f"delivery/implementation_repair_round_{round_index}.md",
                "# Implementation Repair\n\n"
                f"Round: {round_index}\n\n"
                f"{summary}\n\n"
                "The backend engineer agent received QA failure evidence and returned a complete "
                "replacement bundle for another QA pass.\n",
                kind="agents_sdk_output",
            ).path,
            artifacts.write_json(
                f"traces/implementation_repair_round_{round_index}.json",
                {
                    "enabled": True,
                    "provider": self.provider.name,
                    "base_url": self.provider.base_url,
                    "model": self.provider.default_model,
                    "raw_response_count": len(result.raw_responses),
                    "usage": usage,
                    "file_count": len(files),
                    "test_commands": test_commands,
                    "qa_checks_seen": qa_checks,
                },
                kind="agents_sdk_trace",
            ).path,
        ]
        return GeneratedImplementation(
            refs,
            summary,
            files,
            test_commands,
            usage,
            len(result.raw_responses),
        )

    def _agent_for_role(self, role_name: str, sdk: Any) -> Any:
        role = self.registry.get(role_name)
        return sdk.Agent(
            name=role.name.replace("_", " ").title(),
            instructions=self._instructions(
                role,
                extra=(
                    "Return bounded planning input only. Include concrete decisions, assumptions, "
                    "open questions, and next recommended tasks. Do not request direct filesystem, "
                    "network, or shell access."
                ),
            ),
            model=self._model(sdk, role.model),
            model_settings=sdk.ModelSettings(temperature=0.2, max_tokens=600),
        )

    def _model(self, sdk: Any, model_name: str) -> Any:
        from agents.extensions.models.litellm_model import LitellmModel

        return LitellmModel(
            model=self.provider.litellm_model(model_name),
            api_key=self.provider.api_key,
            base_url=self.provider.base_url,
        )

    def _instructions(self, role: RoleSpec, extra: str) -> str:
        base = self.prompt_loader.load(role.prompt_path)
        return (
            base.strip()
            + "\n\nHarness constraints:\n"
            + "- The local deterministic harness owns artifact writes, command execution, tests, and approvals.\n"
            + "- Model agents provide planning, critique, and structured coordination notes.\n"
            + f"- {extra}\n"
        )

    @staticmethod
    def _sdk() -> Any:
        try:
            import agents
        except ImportError as exc:  # pragma: no cover - exercised only when dependency is absent
            raise AgentsSDKUnavailable(
                "OpenAI Agents SDK is not installed. Install the `openai-agents` package."
            ) from exc
        return agents

    @staticmethod
    def _usage(raw_responses: list[Any]) -> dict[str, int]:
        totals = {"requests": 0, "input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
        for response in raw_responses:
            usage = getattr(response, "usage", None)
            if usage is None:
                raise RuntimeError("Agents SDK response did not include usage metadata")
            totals["requests"] += int(getattr(usage, "requests", 1) or 1)
            totals["input_tokens"] += int(getattr(usage, "input_tokens", 0) or 0)
            totals["output_tokens"] += int(getattr(usage, "output_tokens", 0) or 0)
            totals["total_tokens"] += int(getattr(usage, "total_tokens", 0) or 0)
        return totals


async def _extract_final_output(result: Any) -> str:
    return str(result.final_output)


def _parse_json_object(text: str) -> dict[str, Any]:
    stripped = text.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        stripped = "\n".join(lines).strip()
    try:
        payload = json.loads(stripped)
    except json.JSONDecodeError as exc:
        raise RuntimeError("implementation generator did not return valid JSON") from exc
    if not isinstance(payload, dict):
        raise RuntimeError("implementation generator JSON must be an object")
    return payload


def _validated_files(raw_files: Any) -> list[dict[str, str]]:
    if not isinstance(raw_files, list) or not raw_files:
        raise RuntimeError("implementation generator must return at least one file")
    files: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in raw_files:
        if not isinstance(item, dict):
            raise RuntimeError("implementation file entries must be objects")
        path = str(item.get("path") or "").strip().replace("\\", "/")
        content = item.get("content")
        parts = Path(path).parts
        if (
            not parts
            or Path(path).is_absolute()
            or PureWindowsPath(path).drive
            or any(part in {"..", ".git", ".venv", ".tmp"} for part in map(str.casefold, parts))
            or any(part.startswith(".env") and part != ".env.example" for part in map(str.casefold, parts))
            or any(":" in part or part.endswith((".", " ")) for part in parts)
            or path == "generation_manifest.json"
        ):
            raise RuntimeError(f"invalid generated file path: {path}")
        path = Path(*parts).as_posix()
        comparison = path.casefold()
        if comparison in seen:
            raise RuntimeError(f"duplicate generated file path: {path}")
        if not isinstance(content, str):
            raise RuntimeError(f"generated file content must be a string: {path}")
        seen.add(comparison)
        files.append({"path": path, "content": content})
    return files


def _validated_test_commands(raw_commands: Any) -> list[list[str]]:
    if raw_commands in (None, ""):
        return []
    if not isinstance(raw_commands, list):
        raise RuntimeError("test_commands must be a list")
    commands: list[list[str]] = []
    for command in raw_commands:
        if not isinstance(command, list) or not command:
            raise RuntimeError("each test command must be a non-empty argv list")
        if any(not isinstance(part, str) or not part.strip() for part in command):
            raise RuntimeError("test command arguments must be non-empty strings")
        commands.append(command)
    return commands


def _file_summaries(files: list[dict[str, str]]) -> list[dict[str, str | int]]:
    summaries: list[dict[str, str | int]] = []
    for file in files:
        content = str(file.get("content") or "")
        summaries.append(
            {
                "path": str(file.get("path") or ""),
                "size": len(content),
                "preview": content[:1000],
            }
        )
    return summaries


def _memory_text(memory_context: dict[str, Any] | None) -> str:
    if not memory_context:
        return "No prior role memory entries were available."
    static_notes = str(memory_context.get("static_notes") or "").strip()
    recent = memory_context.get("recent_entries") or []
    lines = []
    if static_notes:
        lines.append("Static notes:")
        lines.append(static_notes[:1200])
    if recent:
        lines.append("Recent run memory:")
        for item in recent[-5:]:
            lines.append(f"- {item.get('project_id')}: {item.get('summary')}")
    return "\n".join(lines) if lines else "No prior role memory entries were available."
