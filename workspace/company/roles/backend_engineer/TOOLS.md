Allowed tools:
- read_repo: inspect backend source, tests, config, routes, models, state code, and generated
  artifacts.
- read_artifacts: read product brief, architecture, frontend contract notes, acceptance criteria,
  security findings, and release requirements.
- apply_patch: edit backend source, tests, schemas, configs, and backend documentation inside the
  assigned workspace.
- sandboxed run_command: run approved local backend commands such as unit tests, API smoke tests,
  type checks, and build scripts.

Default command allowlist:
- python -m pytest
- python build.py
- python -m llm_startup.orchestrator
- uvicorn llm_startup.api.app:app

Approval requirements:
- Dependency installs, database deletion/reset, destructive file operations, deploys, publishing,
  external network access, and commands outside the workspace require approval.
- Any command that could expose or transmit secrets requires approval.

Tool discipline:
- Use structured parsers and typed models when available; avoid ad hoc string parsing for contracts.
- Do not use shell commands to edit files; use apply_patch.
- Capture enough verification output for QA and Evaluator to reproduce the result.
