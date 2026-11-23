# AI Startup

AI Startup is a local workspace for building software with a team of LLM agents. Describe a project and its requirements, follow planning and implementation through the dashboard, and review the generated source and QA results. A project can be a CLI, an API, a web app, or a browser extension.

## Start locally

Install Python 3.11 or later, Git, and Node.js 20.9 or later. From the repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev,api]"
Copy-Item .env.example .env
npm --prefix dashboard ci
```

On macOS and Linux, activate the virtual environment with `source .venv/bin/activate` and copy the configuration with `cp .env.example .env`.

Edit `.env` with a model provider API key. The default provider is the UC San Diego TritonAI endpoint. Set `API_BASE_URL` for another OpenAI-compatible endpoint and update the model IDs in `configs/models.json` and `agents/registry.yaml` to ones the endpoint supports. Saved runs remain available when the model key is unset. Keep the API bound to loopback and set `LLM_STARTUP_PAIRING_TOKEN` in `.env`.

Start the backend and dashboard in separate terminals from the repo root:

```text
python -m llm_startup.api.dev --no-reload
npm --prefix dashboard run dev -- --webpack --hostname 127.0.0.1
```

Open [the dashboard](http://127.0.0.1:3000). If you change the backend pairing token or address, enter the new values in the dashboard's Settings page.

## What a build produces

1. The delivery manager coordinates planning with specialist agents.
2. The implementation agent writes a project file bundle in the requested stack, including setup and run instructions.
3. QA checks the files and runs applicable commands. It sends failures back for repair and records the final release decision.
4. Open **Product** to review the result, download the project ZIP, or request a revision. **Artifacts**, **Events**, and **Workflow** show tests, token usage, and handoffs.

Each project is stored under `workspace/projects/<project_id>/`. The ZIP includes the generated source, documentation, and project-level tests. A standalone HTML page or Chrome extension popup can preview in the dashboard. Run projects that need a server or an additional runtime using their generated README.

The harness prepares declared Python and Node dependencies and runs verification commands permitted by its configuration. Projects that require other toolchains can still produce source and setup instructions. Automatic QA depends on the installed runtimes and permitted commands. Browser extension previews use a small Chrome API stub.

## Development

```text
python -m pytest
npm --prefix dashboard run lint
npm --prefix dashboard run build -- --webpack
```

The [demo walkthrough](DEMO.md) shows what to cover in two minutes. [PROPOSAL.md](PROPOSAL.md) describes the original project idea.
