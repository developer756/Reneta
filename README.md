# Reneta

Reneta is a biomedical AI workspace for structured chat, MCP tool discovery, file-assisted analysis, and cloud deployment. This repository contains the current standalone Reneta codebase after branding cleanup and platform-specific web integration work.

## Repository Layout

- `reneta_web/backend`: FastAPI backend, session management, uploads, MCP registry, streaming responses, and run artifacts.
- `reneta_web/frontend`: React/Vite frontend for chat, structured reasoning, and the MCP catalog workspace.
- `reneta_web/backend/data`: generated MCP servers, help metadata, uploads, reports, and per-session artifacts.
- `reneta_runtime`: the scientific runtime layer used by the backend agent.

## Core Product Flow

Reneta currently supports:

- chat-driven biomedical analysis
- optional user-supplied API keys with fallback to server-side defaults
- model selection between `gpt-5.5`, `gpt-5.4`, `deepseek-v4-flash`, and `deepseek-v4-pro`
- MCP discovery, filtering, and per-run server selection
- file uploads attached to a chat session
- structured reasoning output alongside the final answer

## Local Development

Primary local environment:

```bash
conda activate reneta_e1
```

Backend:

```bash
cd /Volumes/T7/Strata/strara_bio_platform/reneta_web/backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

Frontend:

```bash
cd /Volumes/T7/Strata/strara_bio_platform/reneta_web/frontend
npm install
VITE_API_BASE_URL=http://127.0.0.1:8000 npm run dev
```

Local URLs:

```text
Frontend: http://localhost:3000
Backend:  http://localhost:8000
```

## Runtime Configuration

Server-side defaults are read from:

```text
reneta_web/env.yaml
```

Keep that file out of version control. If the user leaves the API key field blank in chat, Reneta falls back to the internal server key for the selected provider.

## MCP Catalog Data

The MCP catalog is built from:

```text
reneta_web/backend/data/mcp_generated
```

Tool descriptions and help text are enriched from:

```text
reneta_web/backend/data/merged_prefer_help_txt
```

Selected MCP servers are written into a session-specific config and registered before each run.

## Deployment Notes

This repository has previously been deployed to Google Cloud Run in `us-central1`. If you redeploy under the Reneta name, make sure you also rename the Cloud Run services, Artifact Registry repository, and any project-level deployment docs together rather than changing only the UI strings.

Typical deployment flow:

```bash
export PATH=/opt/homebrew/bin:/opt/homebrew/share/google-cloud-sdk/bin:$PATH
gcloud auth login
gcloud config set project YOUR_PROJECT_ID
```

Then build backend and frontend from:

```text
reneta_web/backend/cloudbuild.backend.yaml
reneta_web/frontend/cloudbuild.frontend.yaml
```

## GitHub Publishing Checklist

If you want to publish Reneta to a new GitHub account:

1. Create and verify the GitHub account for `developer@stratabiolab.com`
2. Run `gh auth login`
3. Create a new repository
4. Push the local codebase
5. Upload the demo asset and update the repository homepage/about section

I can prepare everything up to the point where GitHub requires email verification or an interactive login.

## Demo Asset

A lightweight repository demo package can be stored under:

```text
docs/demo/
```

Use it for:

- a short walkthrough video or GIF
- release screenshots
- a one-minute narration script

## Operational Notes

- Cloud Run local disk is not durable. Move uploads and generated artifacts to persistent storage before production use.
- Do not commit `env.yaml`, API keys, secret-bearing logs, or user-uploaded biomedical data.
- If MCP files change under `backend/data/mcp_generated`, rebuild and redeploy the backend image.
