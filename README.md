# Inciflow — Agentic Issue Management

**Turn issue reports into evidence-backed, human-reviewed engineering actions.**

Inciflow combines a FastAPI service, PostgreSQL persistence and n8n orchestration to reduce repetitive GitHub triage. Its central control is simple: automated analysis proposes a bounded comment; an authenticated reviewer approves the exact plan version; a separate, explicit execution request decides whether to simulate or post it.

![Inciflow architecture](docs/images/inciflow-architecture.png)

## Implemented capabilities

| Layer | Capability |
|---|---|
| Intake | GitHub REST backfill and incremental synchronization, normalized issue snapshots, deduplication and transactional checkpoints (existing implementation) |
| Analysis | Bounded issue context and lexical related-issue retrieval, up to five retrieved comments, validated classification/severity/priority and hypotheses with evidence IDs |
| Model | Offline rule baseline for demos; optional real Groq JSON recommendations through configured model and key |
| Governance | Versioned plans, hash-bound approvals, authenticated reviewer, 24-hour expiry, rejection, revision with reapproval, stale-source checks |
| Execution | Simulation by default; explicit opted-in live comment on the configured GitHub repository only, durable action claims, no automatic write retry |
| Operations | PostgreSQL audit and job records, bounded analysis retries, real per-analysis latency, provider token usage, optional estimated cost, approval expiry and sync monitoring |
| Interface | Interactive issue queue, search, repository/state/stage filters, evidence and review detail, action history, operational metrics |
| Workflow | Importable n8n manual / scheduled sync and triage, and standalone demo triage |

Scope: issue comments are the only implemented external write action. Automatic assignment, labels, code changes, a public signed GitHub webhook receiver, SSO/RBAC, enterprise alerting and Google Sheets export are not implemented. Polling is used instead of requiring a public webhook. This is a local portfolio implementation, not a production deployment.

## Quick start (existing Windows installation)

Use your existing project root and PostgreSQL database. Do NOT replace your real `.env` or recreate the database if already configured.

Requirements: Python 3.13, PostgreSQL, and Node/n8n for workflow import. The package preserves existing dependencies and migration history.

In VS Code PowerShell:

```powershell
# Activate your existing virtual environment, or create it if absent.
if (-not (Test-Path .venv)) { py -3.13 -m venv .venv }
.\.venv\Scripts\Activate.ps1
python -m pip install -e .
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Ensure `.env` contains the correct existing database settings. Add the following keys if missing. Generate unique secrets twice using `python -c "import secrets; print(secrets.token_hex(32))"`.

```dotenv
INCIFLOW_SYNC_TRIGGER_SECRET=replace_with_first_generated_secret
INCIFLOW_REVIEW_TOKEN=replace_with_second_generated_secret
INCIFLOW_REVIEWER_ID=local-reviewer
INCIFLOW_AI_MODE=demo
INCIFLOW_ENABLE_GITHUB_WRITES=false
```

Start the app:
```powershell
python -m alembic upgrade head
python -m uvicorn inciflow.main:app --host 127.0.0.1 --port 8000
```

- Review dashboard: <http://127.0.0.1:8000/dashboard>
- API docs: <http://127.0.0.1:8000/docs>
- Database readiness: <http://127.0.0.1:8000/api/v1/health/ready>

Enter the reviewer token in the dashboard. Click **Load demo issues** to create six clearly synthetic records; choose one, generate a triage plan, inspect evidence and the exact comment, approve then simulate. No GitHub write takes place. Refresh metrics and inspect execution history.

The demo uses a deterministic keyword baseline rather than pretending to call an LLM. It needs no model or GitHub credentials.

## n8n workflow

If you already have n8n running, use it. Otherwise, in a second terminal:
```powershell
npm ci
npx n8n
```

1. Open <http://localhost:5678> and import `workflows/02_triage_only.json` for the demo.
2. Create an HTTP Header Auth credential with name `X-Inciflow-Sync-Secret` and the value of your own `INCIFLOW_SYNC_TRIGGER_SECRET`. Select it in the HTTP Request node.
3. For **native Windows** n8n, change the URL from `http://api:8000` to `http://127.0.0.1:8000` (the Docker hostname is prefilled for Compose). Execute the manual workflow and refresh the dashboard.
4. For a real repository, import `workflows/01_sync_and_triage.json`. Select that same header credential in **both** HTTP Request nodes, update both URLs if native, run manually, then activate the 15-minute schedule if desired. Each run processes at most one new/changed issue; manual dashboard triage is also available.

n8n does not approve or execute write actions. Credentials are configured locally and not included in exported JSON.

## Connect a real GitHub repository

In `.env` configure:
```dotenv
GITHUB_OWNER=your_owner
GITHUB_REPOSITORY=your_issue_repository
GITHUB_TOKEN=your_local_fine_grained_token
```

Use a test repository you control and a least-privilege token restricted to it. For read-only use, give only required repository metadata/issue read access. Restart FastAPI after changing environment. Run the imported sync workflow, or use your existing backfill/sync commands:

```powershell
python -m inciflow.cli.backfill_github --help
python -m inciflow.cli.sync_github --help
```

The dashboard records real ingested issues alongside synthetic demo rows; filter by repository.

## Enable real AI recommendations (optional but recommended for the final portfolio demonstration)

Add to `.env`; select an available Groq-hosted model that supports Chat Completions JSON mode:
```dotenv
INCIFLOW_AI_MODE=groq
GROQ_API_KEY=your_local_groq_key
INCIFLOW_GROQ_MODEL=openai/gpt-oss-20b
```
The model ID is hosted by Groq: no OpenAI account, API key or SDK is required. The default model may be changed to another supported Groq text model. Restart the API. Generate a plan for an untriaged real or synthetic issue, or re-triage an issue analyzed in the other mode. The service sends bounded issue text, related issue excerpts and comments to the configured model provider; use only data you are authorized to send. It validates returned fields and evidence IDs. Provider failure is recorded and does not silently switch to the demo baseline.

To calculate estimated model cost, optionally set `INCIFLOW_INPUT_USD_PER_MILLION` and `INCIFLOW_OUTPUT_USD_PER_MILLION` to the actual applicable rates. Without rates, cost is unavailable; token usage is recorded when returned. No fabricated savings or accuracy numbers.

## Docker alternative (optional)

Use this only if you prefer an isolated installation. Set the same `.env` keys, including database name/user/password. Compose provisions its own PostgreSQL volume; it does not use your existing PostgreSQL data.

```powershell
docker compose up -d --build
docker compose logs -f api
```

Dashboard: <http://127.0.0.1:8000/dashboard>. n8n: <http://127.0.0.1:5678>. Import workflow JSON with URLs unchanged (`http://api:8000`) and set Header Auth credentials. Stop with `docker compose down` (do not use `-v` unless you intend to remove persisted data).

## Real external action (explicit opt-in)

Keep writes disabled for ordinary demos. If you choose to post a real comment, use a test issue in the exact configured repository and a narrowly scoped token with Issues write access. Set `INCIFLOW_ENABLE_GITHUB_WRITES=true`, restart API, sync the issue, generate a fresh plan, approve it, then explicitly click **Post approved comment to GitHub** and confirm its destination. The API independently checks repository identity, source freshness, expiry, plan hash and single-action claim. A simulation is terminal for that plan version; use another fresh issue/version to demonstrate live execution.

Review notes and edits are persisted locally. Revision always creates a new plan and requires approval again. The reviewer identity is configured for a single trusted local operator, not multi-user enterprise IAM.

## Maintenance

See [operations runbook](docs/OPERATIONS.md). Never commit `.env`, tokens, n8n state, database volumes, runtime data or private issue contents.

## Validation status

Python/JavaScript syntax, workflow/config formatting and the isolated deterministic recommendation/hash logic were checked for the extension. Full PostgreSQL integration, n8n import/execution, live LLM calls, GitHub posting and Docker startup require local verification with the actual services. The original migrations and ingestion tests are retained. No measured production reliability or performance claims are made.

## Code assurance extension

The [code validation workspace](http://127.0.0.1:8000/code-validation) adds optional Groq code proposals, a bounded Python AST policy, independent declarative tests, persistent hash-bound reviewer approval, issue links and audit records. It intentionally supports a small pure-function subset rather than executing arbitrary generated Python. Use [the code governance guide](docs/CODE_GOVERNANCE.md) for the migration, example, limitations and repository CI quality gate.

![Code assurance architecture](docs/images/code-governance.png)
