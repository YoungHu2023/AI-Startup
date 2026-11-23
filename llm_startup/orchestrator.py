from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import threading
import uuid
from pathlib import Path

from llm_startup.agents_sdk import AgentsSDKHarness, AgentsSDKRunSummary, GeneratedImplementation
from llm_startup.approval_policy import ApprovalDecision, ApprovalPolicy
from llm_startup.artifacts import ArtifactStore
from llm_startup.budget import BudgetGuard, BudgetLedger
from llm_startup.company_workspaces import CEOOffice, MeetingRoom
from llm_startup.environment import ProductEnvironmentManager
from llm_startup.events import EventLog
from llm_startup.handoff import append_handoff, detect_decision_conflicts
from llm_startup.mcp_tools import MCPToolLayer
from llm_startup.memory import RoleMemoryStore
from llm_startup.models import BudgetUsage, HandoffEnvelope, utc_now
from llm_startup.paths import CONFIGS, ensure_base_dirs, configured_workspace_root
from llm_startup.prompts import PromptLoader
from llm_startup.provider import ProviderRoster
from llm_startup.registry import AgentRegistry
from llm_startup.release import evaluate_release_gate, write_release_gate
from llm_startup.roles import (
    ceo_interface,
    chief_architect,
    cio_operating_review,
    cto_strategy,
    delivery_manager_task_graph,
    evaluator,
    llm_resource_manager_budget_review,
    product_designer,
    qa_verification,
    research_engineer,
    role_coordination_review,
    security_review,
)
from llm_startup.sandbox import WorkspaceSandbox
from llm_startup.state import SQLiteRunState
from llm_startup.workflow import WorkflowEngine, nodes_from_task_graph


class BudgetLimitExceeded(RuntimeError):
    pass


class DeliveryManager:
    MAX_QA_ROUNDS = 3

    def __init__(self, root: Path | None = None, *, require_api_key: bool = True):
        self.root = root or configured_workspace_root()
        self.projects_root = self.root / "projects"
        ensure_base_dirs(self.root)
        self.state = SQLiteRunState(self.root / "company" / "runs.db")
        self.budget = BudgetGuard.from_json(CONFIGS / "budgets.json")
        self.providers = ProviderRoster.from_json(CONFIGS / "models.json", require_api_key=require_api_key)
        self.registry = AgentRegistry.load(Path("agents/registry.yaml"))
        self.approvals = ApprovalPolicy()
        self.memory = RoleMemoryStore(self.root)

    def start(self, request: str, parent_run_id: str | None = None) -> dict:
        request = request.strip()
        if not request:
            raise ValueError("user request is required")
        self.providers.default().api_key
        run_id, project_id, _ = self._new_run_ids(request)
        self._initialize_run(run_id, project_id, request, parent_run_id)
        thread = threading.Thread(
            target=self._run_background,
            args=(request, parent_run_id, run_id, project_id),
            daemon=True,
        )
        thread.start()
        run = self.state.get_run(run_id)
        if run is None:
            raise RuntimeError("run was not initialized")
        return run

    def run(
        self,
        request: str,
        parent_run_id: str | None = None,
        run_id: str | None = None,
        project_id: str | None = None,
        initialized: bool = False,
    ) -> dict:
        request = request.strip()
        if not request:
            raise ValueError("user request is required")
        if run_id is None or project_id is None:
            run_id, project_id, project_slug = self._new_run_ids(request)
        else:
            project_slug = self._slug(request)
        if not initialized:
            self._initialize_run(run_id, project_id, request, parent_run_id)
        return self._execute_run(request, parent_run_id, run_id, project_id, project_slug)

    def _run_background(
        self,
        request: str,
        parent_run_id: str | None,
        run_id: str,
        project_id: str,
    ) -> None:
        try:
            self.run(
                request,
                parent_run_id=parent_run_id,
                run_id=run_id,
                project_id=project_id,
                initialized=True,
            )
        except BudgetLimitExceeded as exc:
            self.state.add_event(run_id, "run_blocked", {"error": f"{type(exc).__name__}: {exc}"})
            self.state.add_conversation_message(
                run_id,
                "llm_resource_manager",
                "LLM Resource Manager",
                f"Token usage reached the configured hard ceiling. Approval is required before more model work: {exc}",
                {"kind": "budget_limit", "stage": "blocked"},
            )
            self.state.update_status(
                run_id,
                "blocked",
                {"stage": "blocked", "stage_label": "blocked", "error": f"{type(exc).__name__}: {exc}"},
            )
        except Exception as exc:
            self.state.add_event(run_id, "run_failed", {"error": f"{type(exc).__name__}: {exc}"})
            self.state.add_conversation_message(
                run_id,
                "delivery_manager",
                "Delivery Manager",
                f"The build failed during {type(exc).__name__}: {exc}",
                {"kind": "failure", "stage": "failed"},
            )
            self.state.update_status(
                run_id,
                "failed",
                {"stage": "failed", "stage_label": "failed", "error": f"{type(exc).__name__}: {exc}"},
            )

    def _initialize_run(
        self,
        run_id: str,
        project_id: str,
        request: str,
        parent_run_id: str | None,
    ) -> None:
        project_root = self.projects_root / project_id
        project_root.mkdir(parents=True, exist_ok=True)
        initial_metadata = {"started_at": utc_now(), "stage": "planning", "stage_label": "planning"}
        if parent_run_id:
            initial_metadata["parent_run_id"] = parent_run_id
        self.state.create_run(run_id, project_id, request, initial_metadata)
        self.state.add_conversation_message(
            run_id,
            "user",
            "User",
            request,
            {"kind": "initial_request", "parent_run_id": parent_run_id},
        )
        self.state.add_conversation_message(
            run_id,
            "delivery_manager",
            "Delivery Manager",
            "I opened the group chat and started coordinating the project build.",
            {"kind": "status"},
        )

    def _execute_run(
        self,
        request: str,
        parent_run_id: str | None,
        run_id: str,
        project_id: str,
        project_slug: str,
    ) -> dict:
        project_root = self.projects_root / project_id
        project_root.mkdir(parents=True, exist_ok=True)
        artifacts = ArtifactStore(project_root)
        events = EventLog(project_root / "traces" / "events.jsonl")
        budget_ledger = BudgetLedger(self.budget)
        tool_layer = MCPToolLayer(artifacts=artifacts, budget=self.budget, project_root=project_root)
        meeting_room = MeetingRoom(self.root / "company", project_id, request, project_root)
        ceo_office = CEOOffice(self.root / "company", project_id, request, project_root)
        handoffs_path = project_root / "handoffs.jsonl"
        envelopes: list[HandoffEnvelope] = []

        self._set_stage(run_id, "planning")
        meeting_room.open(run_id)
        ceo_office.open(run_id)
        events.append("run_started", {"run_id": run_id, "project_id": project_id, "request": request})
        self.state.add_event(run_id, "run_started", {"project_id": project_id})
        approval_records = self._record_approval_gate(run_id, request)
        ceo_office.record_approval_requests(approval_records)
        prompt_refs = self._write_prompt_metadata(project_id, artifacts)
        mcp_ref = self._write_mcp_tool_manifest(project_id, artifacts, tool_layer)
        memory_contexts = self._memory_contexts()
        memory_refs = self._write_memory_context(project_id, artifacts, memory_contexts)
        agents_sdk_summary = self._run_agents_sdk(
            project_id,
            request,
            artifacts,
            events,
            run_id,
            budget_ledger,
            approval_records,
            memory_contexts["delivery_manager"],
        )
        agents_sdk_refs = agents_sdk_summary.artifact_refs
        usage_summary = self._usage_summary(agents_sdk_summary.usage, agents_sdk_summary.raw_response_count)
        self.state.update_status(run_id, "running", {"project_id": project_id, "usage": usage_summary})

        for result in [
            ceo_interface(project_id, request, artifacts),
            cto_strategy(project_id, request, artifacts),
            research_engineer(project_id, artifacts),
            chief_architect(project_id, request, artifacts),
            product_designer(project_id, artifacts),
            delivery_manager_task_graph(project_id, artifacts),
        ]:
            append_handoff(handoffs_path, result.envelope)
            envelopes.append(result.envelope)
            meeting_room.record_handoff(result.envelope)
            events.append("handoff", result.envelope.to_dict())

        workflow_ref, workflow_result = self._write_workflow_execution(project_id, artifacts)
        if workflow_result.status != "complete":
            raise RuntimeError(f"workflow graph did not complete: {workflow_result.blocking_issues}")

        self._set_stage(run_id, "building")
        implementation = self._generate_implementation(
            project_id,
            request,
            artifacts,
            events,
            run_id,
            budget_ledger,
            approval_records,
            memory_contexts["backend_engineer"],
        )
        agents_sdk_refs.extend(implementation.artifact_refs)
        total_usage = self._merge_usage(agents_sdk_summary.usage, implementation.usage)
        raw_response_count = agents_sdk_summary.raw_response_count + implementation.raw_response_count
        usage_summary = self._usage_summary(total_usage, raw_response_count)
        self.state.update_status(run_id, "running", {"project_id": project_id, "usage": usage_summary})
        implementation_root = project_root / "implementation" / f"generated_{project_slug}"
        sandbox = WorkspaceSandbox(implementation_root)
        sandbox.init_git()
        self._write_generated_files(sandbox, implementation)
        self.state.add_conversation_message(
            run_id,
            "backend_engineer",
            "Implementation Engineer",
            f"Generated the project files. {implementation.summary}",
            {"kind": "implementation_summary", "file_count": len(implementation.files)},
        )
        events.append(
            "implementation_complete",
            {
                "path": str(implementation_root.relative_to(project_root)),
                "file_count": len(implementation.files),
            },
        )

        self._set_stage(run_id, "testing")
        qa_result = None
        passed = False
        for round_index in range(1, self.MAX_QA_ROUNDS + 1):
            environment_manager = ProductEnvironmentManager(implementation_root)
            dependency_plan = environment_manager.dependency_plan()
            approval_records.extend(
                self._record_policy_decisions(
                    run_id,
                    self.approvals.evaluate_dependency_install(
                        implementation_root,
                        list(dependency_plan.get("python_requirements", [])),
                        str(dependency_plan.get("node_install", "not_applicable")),
                    ),
                )
            )
            environment = self._prepare_product_environment(
                project_id,
                artifacts,
                implementation_root,
                round_index,
            )
            agents_sdk_refs.append(f"delivery/product_environment_round_{round_index}.json")
            qa_result = qa_verification(
                project_id,
                artifacts,
                implementation_root,
                [file["path"] for file in implementation.files],
                implementation.test_commands,
                environment_checks=[check.__dict__ for check in environment.checks],
                round_index=round_index,
                python_executable=environment.python_executable if environment.python_requirements else None,
            )
            passed = qa_result.passed
            append_handoff(handoffs_path, qa_result.envelope)
            envelopes.append(qa_result.envelope)
            meeting_room.record_handoff(qa_result.envelope)
            events.append(
                "qa_completed",
                {
                    "round": round_index,
                    "passed": passed,
                    "checks": qa_result.checks,
                    "output": qa_result.test_output[-2000:],
                },
            )
            self.state.add_event(
                run_id,
                "qa_completed",
                {"round": round_index, "passed": passed, "check_count": len(qa_result.checks)},
            )
            events.append(
                "tests_completed",
                {"round": round_index, "passed": passed, "output": qa_result.test_output[-2000:]},
            )
            if passed:
                break
            if round_index == self.MAX_QA_ROUNDS:
                break

            feedback_ref = self._write_qa_feedback(
                project_id,
                artifacts,
                round_index,
                implementation,
                qa_result,
            )
            agents_sdk_refs.append(feedback_ref)
            self.state.add_conversation_message(
                run_id,
                "qa_verification",
                "QA Engineer",
                (
                    f"QA round {round_index} failed. I sent the failing checks and test output "
                    "back to the Implementation Engineer for repair."
                ),
                {
                    "kind": "qa_feedback",
                    "round": round_index,
                    "artifact": feedback_ref,
                },
            )
            events.append(
                "qa_feedback_sent",
                {"round": round_index, "artifact": feedback_ref, "recipient": "backend_engineer"},
            )
            repair = self._repair_implementation(
                project_id,
                request,
                artifacts,
                events,
                run_id,
                implementation,
                qa_result,
                round_index + 1,
                budget_ledger,
                approval_records,
                memory_contexts["backend_engineer"],
            )
            agents_sdk_refs.extend(repair.artifact_refs)
            total_usage = self._merge_usage(total_usage, repair.usage)
            raw_response_count += repair.raw_response_count
            usage_summary = self._usage_summary(total_usage, raw_response_count)
            self.state.update_status(
                run_id,
                "running",
                {"project_id": project_id, "usage": usage_summary},
            )
            implementation = repair
            self._reset_generated_workspace(implementation_root)
            sandbox = WorkspaceSandbox(implementation_root)
            self._write_generated_files(sandbox, implementation)
            self.state.add_conversation_message(
                run_id,
                "backend_engineer",
                "Implementation Engineer",
                f"Repaired the project for QA round {round_index + 1}. {implementation.summary}",
                {"kind": "implementation_repair", "round": round_index + 1},
            )
            events.append(
                "implementation_repaired",
                {
                    "round": round_index + 1,
                    "path": str(implementation_root.relative_to(project_root)),
                    "file_count": len(implementation.files),
                },
            )

        if qa_result is None:
            raise RuntimeError("QA loop did not run")

        for result in [
            security_review(project_id, artifacts, approval_records),
            evaluator(project_id, artifacts, passed),
        ]:
            append_handoff(handoffs_path, result.envelope)
            envelopes.append(result.envelope)
            meeting_room.record_handoff(result.envelope)
            events.append("handoff", result.envelope.to_dict())

        cio_result = cio_operating_review(project_id, artifacts, passed)
        append_handoff(handoffs_path, cio_result.envelope)
        envelopes.append(cio_result.envelope)
        meeting_room.record_handoff(cio_result.envelope)
        events.append("handoff", cio_result.envelope.to_dict())

        budget_refs = self._write_budget(project_id, artifacts, budget_ledger)
        llm_budget_result = llm_resource_manager_budget_review(project_id, artifacts)
        append_handoff(handoffs_path, llm_budget_result.envelope)
        envelopes.append(llm_budget_result.envelope)
        meeting_room.record_handoff(llm_budget_result.envelope)
        events.append("handoff", llm_budget_result.envelope.to_dict())

        coordination_result = role_coordination_review(
            project_id,
            artifacts,
            sorted(self.registry.roles.keys()),
            envelopes,
        )
        append_handoff(handoffs_path, coordination_result.envelope)
        envelopes.append(coordination_result.envelope)
        meeting_room.record_handoff(coordination_result.envelope)
        events.append("handoff", coordination_result.envelope.to_dict())

        conflict_refs = self._resolve_conflicts(project_id, artifacts, envelopes)
        memory_refs.extend(
            self._append_run_memory(
                project_id,
                implementation.summary,
                "pending_release",
                passed,
                artifacts,
            )
        )
        release_gate = evaluate_release_gate(artifacts)
        release_gate_ref = write_release_gate(artifacts, release_gate)
        meeting_refs = meeting_room.close(artifacts, release_gate.status, release_gate.findings)
        report_ref = self._write_ceo_report(
            artifacts,
            project_id,
            request,
            release_gate.status,
            conflict_refs
            + budget_refs
            + prompt_refs
            + [mcp_ref, workflow_ref]
            + memory_refs
            + agents_sdk_refs
            + meeting_refs
            + [release_gate_ref],
            release_gate.findings,
        )
        self._write_prompt_changelog(project_id)
        report = (project_root / report_ref).read_text(encoding="utf-8")
        approvals_path = project_root / "approvals" / "approval_requests.json"
        approvals = json.loads(approvals_path.read_text(encoding="utf-8"))
        ceo_refs = ceo_office.publish_final_report(
            report,
            project_root / report_ref,
            release_gate.status,
            release_gate.findings,
            approvals,
        )
        artifacts.write_json(
            "release/ceo_office_manifest.json",
            {
                "project_id": project_id,
                "office_files": ceo_refs,
                "status": release_gate.status,
            },
            kind="ceo_office",
        )
        product_summary = self._product_summary(
            project_id,
            request,
            implementation.summary,
            implementation.files,
            release_gate.status,
            passed,
            release_gate.findings,
        )
        self.state.add_conversation_message(
            run_id,
            "ceo_interface",
            "User Intake",
            product_summary,
            {"kind": "product_summary", "release_status": release_gate.status},
        )
        self.state.add_conversation_message(
            run_id,
            "delivery_manager",
            "Delivery Manager",
            "Open the Product tab to review or download the build. Send a follow-up here to start a revision.",
            {"kind": "handoff_to_user"},
        )
        self._commit_generated_workspace(implementation_root)

        self.state.add_event(
            run_id,
            "run_completed",
            {"status": release_gate.status, "final_report": report_ref},
        )
        events.append("run_completed", {"status": release_gate.status, "final_report": report_ref})
        self.state.update_status(
            run_id,
            release_gate.status,
            {
                "project_id": project_id,
                "final_report": report_ref,
                "tests_passed": passed,
                "release_findings": release_gate.findings,
                "usage": usage_summary,
                "stage": release_gate.status,
                "stage_label": release_gate.status,
            },
        )
        return {
            "run_id": run_id,
            "project_id": project_id,
            "status": release_gate.status,
            "project_root": str(project_root),
            "final_report": str(project_root / report_ref),
            "tests_passed": passed,
            "release_findings": release_gate.findings,
            "usage": usage_summary,
        }

    def _set_stage(self, run_id: str, stage: str) -> None:
        self.state.update_status(run_id, "running", {"stage": stage, "stage_label": stage})
        self.state.add_event(run_id, "stage_changed", {"stage": stage})

    def _budget_preflight(
        self,
        run_id: str,
        role: str,
        input_tokens: int,
        output_tokens: int,
        budget_ledger: BudgetLedger,
        approval_records: list[dict],
    ) -> dict:
        provider = self.providers.default()
        estimated_cost = self.providers.estimate_cost(provider.default_model, input_tokens, output_tokens)
        check = budget_ledger.preflight(role, input_tokens, output_tokens, estimated_cost)
        self.state.add_event(run_id, "budget_preflight", {"role": role, "check": check})
        decision = self.approvals.evaluate_budget(role, check)
        if decision:
            records = self._record_policy_decisions(run_id, [decision])
            approval_records.extend(records)
            if decision.requires_user:
                raise BudgetLimitExceeded(f"BudgetGuard blocked {role}: {decision.reason}")
        ceiling_check = budget_ledger.record_token_ceiling(input_tokens + output_tokens, "preflight")
        self.state.add_event(run_id, "budget_preflight", {"role": "global", "check": ceiling_check})
        ceiling_decision = self.approvals.evaluate_budget("global", ceiling_check)
        if ceiling_decision:
            records = self._record_policy_decisions(run_id, [ceiling_decision])
            approval_records.extend(records)
            if ceiling_decision.requires_user:
                raise BudgetLimitExceeded(f"BudgetGuard blocked run: {ceiling_decision.reason}")
        return check

    def _record_actual_budget(
        self,
        run_id: str,
        role: str,
        usage: dict[str, int],
        budget_ledger: BudgetLedger,
        approval_records: list[dict],
    ) -> dict:
        provider = self.providers.default()
        input_tokens = int(usage.get("input_tokens", 0))
        output_tokens = int(usage.get("output_tokens", 0))
        estimated_cost = self.providers.estimate_cost(provider.default_model, input_tokens, output_tokens)
        check = budget_ledger.record_actual(role, BudgetUsage(role, input_tokens, output_tokens, estimated_cost))
        self.state.add_event(run_id, "budget_actual", {"role": role, "check": check})
        decision = self.approvals.evaluate_budget(role, check)
        if decision:
            approval_records.extend(self._record_policy_decisions(run_id, [decision]))
        ceiling_check = budget_ledger.record_token_ceiling(0, "actual")
        self.state.add_event(run_id, "budget_actual", {"role": "global", "check": ceiling_check})
        ceiling_decision = self.approvals.evaluate_budget("global", ceiling_check)
        if ceiling_decision:
            approval_records.extend(self._record_policy_decisions(run_id, [ceiling_decision]))
            if ceiling_decision.requires_user:
                raise BudgetLimitExceeded(f"BudgetGuard blocked run: {ceiling_decision.reason}")
        return check

    def _record_policy_decisions(
        self,
        run_id: str,
        decisions: list[ApprovalDecision],
    ) -> list[dict]:
        records = []
        for decision in decisions:
            approval = self.state.create_approval(
                approval_id=f"approval_{uuid.uuid4().hex[:8]}",
                run_id=run_id,
                reason=decision.reason,
                requested_by=decision.requested_by,
                status=decision.status,
            )
            approval["action"] = decision.action
            approval["requires_user"] = decision.requires_user
            records.append(approval)
            self.state.add_event(
                run_id,
                "approval_requested" if decision.requires_user else "approval_auto_recorded",
                {
                    "approval_id": approval["approval_id"],
                    "action": decision.action,
                    "status": decision.status,
                },
            )
        return records

    def _write_mcp_tool_manifest(
        self,
        project_id: str,
        artifacts: ArtifactStore,
        tool_layer: MCPToolLayer,
    ) -> str:
        role_tools = {role.name: role.tools for role in self.registry.roles.values()}
        manifest = {"project_id": project_id, **tool_layer.manifest(role_tools)}
        return artifacts.write_json("delivery/mcp_tool_layer.json", manifest, kind="mcp_tools").path

    def _memory_contexts(self) -> dict[str, dict]:
        active_roles = [
            "ceo_interface",
            "cto",
            "research_engineer",
            "chief_architect",
            "product_designer",
            "delivery_manager",
            "backend_engineer",
            "qa_verification",
            "security_safety",
            "evaluator",
            "llm_resource_manager",
            "cio",
        ]
        return {role: self.memory.context(role) for role in active_roles}

    def _write_memory_context(
        self,
        project_id: str,
        artifacts: ArtifactStore,
        memory_contexts: dict[str, dict],
    ) -> list[str]:
        contexts = list(memory_contexts.values())
        return [
            artifacts.write_json(
                "traces/memory_context.json",
                {"project_id": project_id, "roles": contexts},
                kind="memory_context",
            ).path
        ]

    def _append_run_memory(
        self,
        project_id: str,
        implementation_summary: str,
        release_status: str,
        tests_passed: bool,
        artifacts: ArtifactStore,
    ) -> list[str]:
        entries = [
            self.memory.append(
                "delivery_manager",
                project_id,
                f"Run ended with status {release_status}; QA passed={tests_passed}.",
                ["release/release_gate.json"],
            ),
            self.memory.append(
                "backend_engineer",
                project_id,
                f"Generated project: {implementation_summary}",
                ["delivery/implementation_generation.md"],
            ),
            self.memory.append(
                "qa_verification",
                project_id,
                f"QA {'passed' if tests_passed else 'failed'} after bounded repair loop.",
                ["tests/qa_checks.json", "tests/test_report.md"],
            ),
        ]
        proposals = [
            self.memory.compaction_proposal("delivery_manager"),
            self.memory.compaction_proposal("backend_engineer"),
            self.memory.compaction_proposal("qa_verification"),
        ]
        return [
            artifacts.write_json(
                "traces/memory_updates.json",
                {
                    "project_id": project_id,
                    "entries": [entry.to_dict() for entry in entries],
                    "compaction": proposals,
                },
                kind="memory_updates",
            ).path
        ]

    def _write_workflow_execution(self, project_id: str, artifacts: ArtifactStore):
        task_graph = json.loads(artifacts.read_text("delivery/task_graph.json"))
        result = WorkflowEngine().run(nodes_from_task_graph(task_graph))
        ref = artifacts.write_json(
            "delivery/workflow_execution.json",
            {"project_id": project_id, **result.to_dict()},
            kind="workflow_execution",
        ).path
        return ref, result

    @staticmethod
    def _product_summary(
        project_id: str,
        request: str,
        implementation_summary: str,
        files: list[dict[str, str]],
        release_status: str,
        tests_passed: bool,
        findings: list[str],
    ) -> str:
        manifest_file = next((file for file in files if file["path"] == "manifest.json"), None)
        manifest_note = ""
        if manifest_file:
            try:
                manifest = json.loads(manifest_file["content"])
                if isinstance(manifest, dict) and manifest.get("manifest_version") in (2, 3):
                    manifest_note = (
                        f"\nManifest: {manifest.get('name', project_id)} "
                        f"v{manifest.get('version', '0.0.0')} "
                        f"(MV{manifest['manifest_version']})."
                    )
            except json.JSONDecodeError:
                manifest_note = "\nManifest: generated but not valid JSON."
        file_list = ", ".join(file["path"] for file in files[:8])
        if len(files) > 8:
            file_list += f", and {len(files) - 8} more"
        finding_text = "None" if not findings else "; ".join(findings)
        return (
            "Product summary:\n"
            f"- Request: {request}\n"
            f"- Build: {implementation_summary}{manifest_note}\n"
            f"- Files: {file_list}\n"
            f"- Verification: {'passed' if tests_passed else 'failed'}; release status `{release_status}`.\n"
            f"- Release findings: {finding_text}"
        )

    def _usage_summary(self, usage: dict[str, int], raw_response_count: int) -> dict[str, float | int | str]:
        provider = self.providers.default()
        input_tokens = int(usage.get("input_tokens", 0))
        output_tokens = int(usage.get("output_tokens", 0))
        estimated_cost = self.providers.estimate_cost(
            provider.default_model,
            input_tokens,
            output_tokens,
        )
        return {
            "provider": provider.name,
            "model": provider.default_model,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": int(usage.get("total_tokens", input_tokens + output_tokens)),
            "requests": int(usage.get("requests", 0)),
            "raw_response_count": raw_response_count,
            "estimated_cost_usd": round(estimated_cost, 6),
        }

    @staticmethod
    def _merge_usage(*usages: dict[str, int]) -> dict[str, int]:
        totals = {"requests": 0, "input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
        for usage in usages:
            for key in totals:
                totals[key] += int(usage.get(key, 0))
        if totals["total_tokens"] == 0:
            totals["total_tokens"] = totals["input_tokens"] + totals["output_tokens"]
        return totals

    def _run_agents_sdk(
        self,
        project_id: str,
        request: str,
        artifacts: ArtifactStore,
        events: EventLog,
        run_id: str,
        budget_ledger: BudgetLedger,
        approval_records: list[dict],
        memory_context: dict,
    ) -> AgentsSDKRunSummary:
        events.append("agents_sdk_started", {"project_id": project_id})
        self.state.add_event(run_id, "agents_sdk_started", {"project_id": project_id})
        provider = self.providers.default()
        self._budget_preflight(
            run_id,
            "delivery_manager",
            2200,
            1200,
            budget_ledger,
            approval_records,
        )
        harness = AgentsSDKHarness(self.registry, provider)
        try:
            summary = harness.run_delivery_manager(project_id, request, artifacts, memory_context)
        except Exception as exc:
            ref = artifacts.write_json(
                "traces/agents_sdk_run.json",
                {
                    "enabled": True,
                    "status": "failed",
                    "provider": provider.name,
                    "base_url": provider.base_url,
                    "model": provider.default_model,
                    "error": f"{type(exc).__name__}: {exc}",
                },
                kind="agents_sdk_trace",
            ).path
            events.append("agents_sdk_failed", {"error": f"{type(exc).__name__}: {exc}"})
            self.state.add_event(run_id, "agents_sdk_failed", {"artifact": ref})
            self.state.update_status(
                run_id,
                "failed",
                {"project_id": project_id, "agents_sdk_trace": ref},
            )
            raise
        events.append(
            "agents_sdk_completed",
            {
                "raw_response_count": summary.raw_response_count,
                "usage": summary.usage,
                "artifacts": summary.artifact_refs,
            },
        )
        self.state.add_event(
            run_id,
            "agents_sdk_completed",
            {"artifacts": summary.artifact_refs, "usage": summary.usage},
        )
        self._record_actual_budget(run_id, "delivery_manager", summary.usage, budget_ledger, approval_records)
        return summary

    def _generate_implementation(
        self,
        project_id: str,
        request: str,
        artifacts: ArtifactStore,
        events: EventLog,
        run_id: str,
        budget_ledger: BudgetLedger,
        approval_records: list[dict],
        memory_context: dict,
    ) -> GeneratedImplementation:
        events.append("implementation_generation_started", {"project_id": project_id})
        self.state.add_event(run_id, "implementation_generation_started", {"project_id": project_id})
        provider = self.providers.default()
        self._budget_preflight(
            run_id,
            "backend_engineer",
            4500,
            3500,
            budget_ledger,
            approval_records,
        )
        harness = AgentsSDKHarness(self.registry, provider)
        try:
            implementation = harness.run_implementation_generator(
                project_id,
                request,
                artifacts,
                memory_context,
            )
        except Exception as exc:
            ref = artifacts.write_json(
                "traces/implementation_generation.json",
                {
                    "enabled": True,
                    "status": "failed",
                    "provider": provider.name,
                    "base_url": provider.base_url,
                    "model": provider.default_model,
                    "error": f"{type(exc).__name__}: {exc}",
                },
                kind="agents_sdk_trace",
            ).path
            events.append("implementation_generation_failed", {"error": f"{type(exc).__name__}: {exc}"})
            self.state.add_event(run_id, "implementation_generation_failed", {"artifact": ref})
            self.state.update_status(
                run_id,
                "running",
                {"project_id": project_id, "implementation_generation_trace": ref},
            )
            raise
        events.append(
            "implementation_generation_completed",
            {
                "file_count": len(implementation.files),
                "test_commands": implementation.test_commands,
                "usage": implementation.usage,
                "artifacts": implementation.artifact_refs,
            },
        )
        self.state.add_event(
            run_id,
            "implementation_generation_completed",
            {
                "file_count": len(implementation.files),
                "artifacts": implementation.artifact_refs,
                "usage": implementation.usage,
            },
        )
        self._record_actual_budget(run_id, "backend_engineer", implementation.usage, budget_ledger, approval_records)
        return implementation

    def _repair_implementation(
        self,
        project_id: str,
        request: str,
        artifacts: ArtifactStore,
        events: EventLog,
        run_id: str,
        implementation: GeneratedImplementation,
        qa_result,
        round_index: int,
        budget_ledger: BudgetLedger,
        approval_records: list[dict],
        memory_context: dict,
    ) -> GeneratedImplementation:
        events.append("implementation_repair_started", {"project_id": project_id, "round": round_index})
        self.state.add_event(
            run_id,
            "implementation_repair_started",
            {"project_id": project_id, "round": round_index},
        )
        provider = self.providers.default()
        self._budget_preflight(
            run_id,
            "backend_engineer",
            4500,
            3500,
            budget_ledger,
            approval_records,
        )
        harness = AgentsSDKHarness(self.registry, provider)
        try:
            repair = harness.run_implementation_repair(
                project_id,
                request,
                artifacts,
                implementation.files,
                qa_result.checks,
                qa_result.test_output,
                round_index,
                memory_context,
            )
        except Exception as exc:
            ref = artifacts.write_json(
                f"traces/implementation_repair_round_{round_index}.json",
                {
                    "enabled": True,
                    "status": "failed",
                    "provider": provider.name,
                    "base_url": provider.base_url,
                    "model": provider.default_model,
                    "round": round_index,
                    "error": f"{type(exc).__name__}: {exc}",
                },
                kind="agents_sdk_trace",
            ).path
            events.append(
                "implementation_repair_failed",
                {"round": round_index, "error": f"{type(exc).__name__}: {exc}"},
            )
            self.state.add_event(run_id, "implementation_repair_failed", {"round": round_index, "artifact": ref})
            raise
        events.append(
            "implementation_repair_completed",
            {
                "round": round_index,
                "file_count": len(repair.files),
                "test_commands": repair.test_commands,
                "usage": repair.usage,
                "artifacts": repair.artifact_refs,
            },
        )
        self.state.add_event(
            run_id,
            "implementation_repair_completed",
            {
                "round": round_index,
                "file_count": len(repair.files),
                "artifacts": repair.artifact_refs,
                "usage": repair.usage,
            },
        )
        self._record_actual_budget(run_id, "backend_engineer", repair.usage, budget_ledger, approval_records)
        return repair

    def _prepare_product_environment(
        self,
        project_id: str,
        artifacts: ArtifactStore,
        implementation_root: Path,
        round_index: int,
    ):
        environment = ProductEnvironmentManager(implementation_root).prepare()
        artifacts.write_json(
            f"delivery/product_environment_round_{round_index}.json",
            {
                "project_id": project_id,
                "round": round_index,
                **environment.to_dict(),
            },
            kind="product_environment",
        )
        artifacts.write_json(
            "delivery/product_environment.json",
            {
                "project_id": project_id,
                "round": round_index,
                **environment.to_dict(),
            },
            kind="product_environment",
        )
        return environment

    def _write_qa_feedback(
        self,
        project_id: str,
        artifacts: ArtifactStore,
        round_index: int,
        implementation: GeneratedImplementation,
        qa_result,
    ) -> str:
        return artifacts.write_json(
            f"tests/qa_feedback_round_{round_index}.json",
            {
                "project_id": project_id,
                "round": round_index,
                "recipient": "backend_engineer",
                "summary": "QA verification failed; fix the generated bundle and rerun QA.",
                "implementation_summary": implementation.summary,
                "failed_checks": [
                    check for check in qa_result.checks if check.get("status") not in {"passed", "skipped"}
                ],
                "test_output": qa_result.test_output[-4000:],
            },
            kind="qa_feedback",
        ).path

    @staticmethod
    def _reset_generated_workspace(implementation_root: Path) -> None:
        implementation_root.mkdir(parents=True, exist_ok=True)
        for path in implementation_root.iterdir():
            if path.name == ".git":
                continue
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink()

    @staticmethod
    def _write_generated_files(
        sandbox: WorkspaceSandbox,
        implementation: GeneratedImplementation,
    ) -> None:
        for file in implementation.files:
            sandbox.write_text(file["path"], file["content"])
        sandbox.write_json(
            "generation_manifest.json",
            {
                "summary": implementation.summary,
                "files": [file["path"] for file in implementation.files],
                "test_commands": implementation.test_commands,
            },
        )

    def _commit_generated_workspace(self, implementation_root: Path) -> None:
        self._run_required_command(["git", "-c", "core.longpaths=true", "add", "."], implementation_root)
        self._run_required_command(
            [
                "git", "-c", "core.longpaths=true", "-c", "user.name=AI Startup",
                "-c", "user.email=ai-startup@localhost",
                "commit", "-m", "Create generated implementation",
            ],
            implementation_root,
        )

    @staticmethod
    def _run_required_command(command: list[str], cwd: Path) -> None:
        completed = subprocess.run(
            command,
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if completed.returncode != 0:
            output = (completed.stderr or completed.stdout).strip()
            raise RuntimeError(f"required command failed: {' '.join(command)}\n{output}")

    def _record_approval_gate(self, run_id: str, request: str) -> list[dict]:
        return self._record_policy_decisions(run_id, self.approvals.evaluate_request(request))

    def _resolve_conflicts(
        self, project_id: str, artifacts: ArtifactStore, envelopes: list[HandoffEnvelope]
    ) -> list[str]:
        conflicts = detect_decision_conflicts(envelopes)
        if not conflicts:
            return [
                artifacts.write_json(
                    "delivery/conflict_review.json",
                    {"project_id": project_id, "conflicts": [], "status": "none"},
                    kind="conflict_review",
                ).path
            ]
        return [
            artifacts.write_json(
                "delivery/conflict_review.json",
                {"project_id": project_id, "conflicts": conflicts, "status": "resolved_by_architect"},
                kind="conflict_review",
            ).path
        ]

    def _write_budget(
        self,
        project_id: str,
        artifacts: ArtifactStore,
        budget_ledger: BudgetLedger,
    ) -> list[str]:
        provider = self.providers.default()
        roles = sorted(self.registry.roles.keys())
        checks = []
        for role in roles:
            estimated_cost = self.providers.estimate_cost(provider.default_model, 1200, 800)
            checks.append(self.budget.check(BudgetUsage(role, 1200, 800, estimated_cost)))
        ledger_checks = [
            entry
            for entry in budget_ledger.entries
            if entry.get("phase") == "actual" or entry.get("status") in {"soft_exceeded", "hard_exceeded"}
        ]
        return [
            artifacts.write_json(
                "traces/budget_status.json",
                {
                    "project_id": project_id,
                    "provider": provider.name,
                    "model": provider.default_model,
                    "checks": ledger_checks or checks,
                    "baseline_checks": checks,
                    "ledger": budget_ledger.entries,
                    "totals_by_role": budget_ledger.by_role(),
                    "hard_token_ceiling": self.budget.hard_token_ceiling,
                    "api_key_env": provider.api_key_env,
                },
                kind="budget",
            ).path,
            artifacts.write_json(
                "release/model_roster.json",
                {
                    "default_provider": provider.name,
                    "base_url": provider.base_url,
                    "default_model": provider.default_model,
                    "api_key_env": provider.api_key_env,
                },
            ).path,
        ]

    def _write_ceo_report(
        self,
        artifacts: ArtifactStore,
        project_id: str,
        request: str,
        release_status: str,
        refs: list[str],
        findings: list[str],
    ) -> str:
        finding_text = "\n".join(f"- {finding}" for finding in findings) or "- None"
        report = (
            "# Status Report\n\n"
            f"Project: `{project_id}`\n\n"
            f"Request: {request}\n\n"
            "Built: model-generated implementation files written into the project `implementation/` "
            "workspace after sandbox path validation.\n\n"
            f"Release status: `{release_status}`.\n\n"
            f"Release gate findings:\n{finding_text}\n\n"
            "Known limitations: the local harness still owns sandbox writes, QA commands, approvals, "
            "and release gating. Model agents produce the implementation bundle, but they do not "
            "receive direct filesystem or shell authority.\n\n"
            "Trace references: `traces/events.jsonl`, `handoffs.jsonl`, `traces/budget_status.json`.\n\n"
            "Additional artifacts:\n"
            + "\n".join(f"- `{ref}`" for ref in refs)
            + "\n"
        )
        return artifacts.write_text("release/ceo_status.md", report, kind="report").path

    def _write_prompt_metadata(self, project_id: str, artifacts: ArtifactStore) -> list[str]:
        loader = PromptLoader(Path("."))
        roles_payload = []
        for role in self.registry.roles.values():
            entry = {
                "role": role.name,
                "prompt_path": role.prompt_path,
                "skills": role.skills,
                "model": role.model,
            }
            entry.update(loader.metadata(role.prompt_path))
            entry["status"] = "ok"
            roles_payload.append(entry)
        payload = {
            "project_id": project_id,
            "git_commit": self._git_commit(),
            "roles": roles_payload,
        }
        return [
            artifacts.write_json("traces/prompt_metadata.json", payload, kind="prompt_metadata").path
        ]

    def _write_prompt_changelog(self, project_id: str) -> None:
        path = self.root / "company" / "prompt_changelog.md"
        prior = path.read_text(encoding="utf-8") if path.exists() else "# Prompt Changelog\n\n"
        path.write_text(
            prior + f"- {utc_now()} `{project_id}`: no production prompt changes; proposals only.\n",
            encoding="utf-8",
        )

    @staticmethod
    def _new_run_ids(request: str) -> tuple[str, str, str]:
        project_slug = DeliveryManager._slug(request)
        project_id = f"proj_{uuid.uuid4().hex[:8]}_{project_slug}"
        run_id = f"run_{uuid.uuid4().hex[:8]}"
        return run_id, project_id, project_slug

    @staticmethod
    def _slug(request: str) -> str:
        words = "".join(char.lower() if char.isalnum() else " " for char in request).split()
        return "_".join(words[:4])[:40].rstrip("_") or "project"

    @staticmethod
    def _git_commit() -> str:
        try:
            result = subprocess.run(
                ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True, timeout=5
            )
        except (OSError, subprocess.SubprocessError):
            return "unversioned"
        return result.stdout.strip()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("request", nargs="+")
    args = parser.parse_args()
    result = DeliveryManager().run(" ".join(args.request))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
