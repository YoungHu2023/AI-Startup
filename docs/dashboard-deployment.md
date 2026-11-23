# Dashboard Deployment

The dashboard is the project build control plane. The local Python backend remains the
execution plane because it owns filesystem access, project workspaces, local command
execution, model credentials, and run state.

## Local Development

1. Start the backend:

   ```powershell
   python -m llm_startup.api.dev
   ```

   The dev entrypoint keeps reload scoped to source/config directories. Running plain
   `uvicorn --reload` from the repository root watches generated workspaces under `workspace/`, so
   every generated artifact can restart the backend.

2. Start the dashboard:

   ```powershell
   cd dashboard
   npm ci
   npm run dev -- --hostname 127.0.0.1
   ```

3. Configure:

   ```text
   NEXT_PUBLIC_BACKEND_URL=http://127.0.0.1:8000
   NEXT_PUBLIC_PAIRING_TOKEN=dev-pairing-token
   ```

## Vercel Simple Mode

The Vercel deployment must not store model API keys, TritonAI credentials, arbitrary local paths, or
sandbox secrets. It may store public dashboard settings only.

For hosted dashboard to local backend connectivity, use an opt-in HTTPS tunnel such as Cloudflare
Tunnel or ngrok. The local backend must still require the pairing token and narrow CORS allowlist.

## Smoke Test

Verify backend health:

```powershell
curl http://127.0.0.1:8000/health
```

Verify authenticated run list:

```powershell
curl -H "X-Pairing-Token: dev-pairing-token" http://127.0.0.1:8000/runs
```

Verify authenticated agent registry:

```powershell
curl -H "X-Pairing-Token: dev-pairing-token" http://127.0.0.1:8000/agents
```

Verify events stream after a run:

```powershell
curl -N -H "X-Pairing-Token: dev-pairing-token" http://127.0.0.1:8000/runs/<run_id>/events
```

Verify approval decisions after a run with pending approval:

```powershell
curl -X POST -H "X-Pairing-Token: dev-pairing-token" -H "Content-Type: application/json" -d "{\"approved\":true}" http://127.0.0.1:8000/runs/<run_id>/approvals/<approval_id>
```
