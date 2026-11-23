Allowed tools:
- read_repo: inspect frontend source, package metadata, tests, and generated artifacts.
- read_artifacts: read product brief, UX/UI spec, API contracts, acceptance criteria, and prior
  reports.
- apply_patch: edit frontend source, styles, frontend tests, and frontend documentation inside the
  assigned workspace.
- sandboxed run_command: run approved local frontend commands such as type checks, builds, tests,
  format checks, and dev-server smoke checks.
- browser_preview: inspect local pages, DOM snapshots, screenshots, console logs, and responsive
  behavior for localhost/file previews.

Default command allowlist:
- npm run build
- npm run type-check
- npm test
- npm run test
- npm run lint
- python build.py

Approval requirements:
- Dependency installs, package-manager lockfile churn outside the task scope, tunnel setup, deploys,
  publishing, destructive commands, and broad network access require approval.
- Browser preview can view local pages without approval; submitting external forms or transmitting
  sensitive data requires approval.

Tool discipline:
- Prefer reading exact files over broad scans once the target surface is known.
- Do not use shell commands to edit files; use apply_patch.
- Capture enough verification output for QA to reproduce failures.
