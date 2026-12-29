# Inciflow — Agentic Issue Management

**From issue report to evidence-backed, human-approved action.**

I built Inciflow to cut the repetitive work in GitHub issue triage while keeping a person in charge. It analyzes an issue and drafts a comment. A reviewer approves that exact version, and a separate execution step either simulates it or posts it.

It runs on FastAPI, PostgreSQL and n8n.

![Inciflow architecture](docs/images/inciflow-architecture.png)

## What it does

| Area | Capability |
|---|---|
| Intake | Backfills and syncs GitHub issues, removes duplicates and saves checkpoints |
| Analysis | Finds related issues, then suggests classification, severity, priority and likely causes, each linked to evidence |
| Models | A rule-based mode that works offline, and Groq-hosted LLM recommendations |
| Approval | Versioned plans, hash-bound approvals, 24-hour expiry, rejection, revision and stale-source checks |
| Execution | Simulation by default, with opt-in commenting on a configured repository |
| Monitoring | Audit records, retries, analysis latency, token usage and estimated cost |
| Dashboard | Issue queue with search and filters, evidence view, action history and metrics |
| Automation | n8n workflows for manual or scheduled sync and triage |

## Safety by design

- Nothing is written to GitHub unless writes are switched on and a reviewer explicitly posts an approved plan.
- Before posting, the API checks the repository, source freshness, expiry and plan hash.
- Each approved action can be claimed only once, and writes are never retried automatically.
- n8n can sync and triage, but it cannot approve or post.

## Code assurance

A separate code validation workspace checks LLM code proposals for small, pure Python functions. It applies a syntax-tree (AST) policy, runs independent declarative tests and requires reviewer approval, with every step recorded. See the [code governance guide](docs/CODE_GOVERNANCE.md).

![Code assurance architecture](docs/images/code-governance.png)

## Getting started

You need Python 3.13, PostgreSQL and Node.js.

```powershell
git clone https://github.com/mamidikhushikareddy/Inciflow-Agentic-Issue-Management.git
cd Inciflow-Agentic-Issue-Management
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e .
Copy-Item .env.example .env
```

Add your database settings to `.env`, then these keys. Create each secret with `python -c "import secrets; print(secrets.token_hex(32))"`.

```dotenv
INCIFLOW_SYNC_TRIGGER_SECRET=your_first_secret
INCIFLOW_REVIEW_TOKEN=your_second_secret
INCIFLOW_REVIEWER_ID=local-reviewer
INCIFLOW_AI_MODE=demo
INCIFLOW_ENABLE_GITHUB_WRITES=false
```

Start the app:

```powershell
python -m alembic upgrade head
python -m uvicorn inciflow.main:app --host 127.0.0.1 --port 8000
```

- Dashboard: <http://127.0.0.1:8000/dashboard>
- API docs: <http://127.0.0.1:8000/docs>
- Code validation: <http://127.0.0.1:8000/code-validation>

## Try the demo

1. Enter your reviewer token in the dashboard.
2. Click **Load demo issues** to create six sample records.
3. Pick one and generate a triage plan.
4. Check the evidence and comment, approve, then simulate.

The demo uses keyword rules, so it needs no model or GitHub credentials.

## n8n workflows

```powershell
npm ci
npx n8n
```

1. At <http://localhost:5678>, import `workflows/02_triage_only.json`.
2. Create an HTTP Header Auth credential named `X-Inciflow-Sync-Secret`, using your sync secret, and select it in the HTTP Request node.
3. If n8n runs outside Docker, change `http://api:8000` to `http://127.0.0.1:8000`.

For a real repository, use `workflows/01_sync_and_triage.json`, set the credential in both HTTP Request nodes and, if you like, turn on the 15-minute schedule.

## Connect GitHub and Groq

```dotenv
GITHUB_OWNER=your_owner
GITHUB_REPOSITORY=your_repository
GITHUB_TOKEN=your_fine_grained_token

INCIFLOW_AI_MODE=groq
GROQ_API_KEY=your_groq_key
INCIFLOW_GROQ_MODEL=openai/gpt-oss-20b
```

Restart the app after editing `.env`. Use a token limited to one test repository with read access. To post comments, add Issues write access and set `INCIFLOW_ENABLE_GITHUB_WRITES=true`.

Groq mode sends issue text, related excerpts and comments to the model provider, so use only data you are allowed to share.

## Docker

```powershell
docker compose up -d --build
```

Compose creates its own PostgreSQL database.

## More

[Operations runbook](docs/OPERATIONS.md)

## Author

Mamidi Khushika Reddy · [GitHub](https://github.com/mamidikhushikareddy)
