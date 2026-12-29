# Inciflow operations runbook

## Runtime and failure handling

| Symptom | Action |
|---|---|
| API cannot start | Validate all DATABASE_* values in the local .env. Run the existing migrations with `python -m alembic upgrade head`. Use the readiness endpoint. |
| Dashboard 401 | Use INCIFLOW_REVIEW_TOKEN, not the worker secret. Restart the API after env changes. |
| Workflow 401 | Select Header Auth with X-Inciflow-Sync-Secret on every request node. |
| n8n connection refused | Native n8n: use 127.0.0.1:8000. Compose: use api:8000. |
| GitHub sync fails | Inspect the API logs and sync records. Check repository spelling, permissions, connectivity and the existing checkpoint. Run sync again only after resolving the problem. |
| Triage failed | Check job error type, token/model configuration, provider availability or GitHub comment-read permissions. Retry after backoff (30s, 60s, 120s; maximum three attempts per version/mode). A changed source produces a new job. Failed jobs are retained. |
| Expired plan | Use Edit / resubmit comment to generate a new version and approval. If issue content changed, re-triage instead. |
| Stale source or remote mismatch | Sync the issue. Do not approve a stale plan. A new plan version requires fresh approval. |
| Action uncertain or executing after crash | Do not retry a write. Inspect the exact GitHub issue and comment history to determine whether the recorded action was applied. Leave the state as evidence; use a separate new issue for demonstration. An operator-led reconciliation endpoint is not implemented. |
| Slow analysis | The worker processes one issue per trigger; context is bounded. External retrieval/LLM call occurs while the issue row is locked. Avoid high-concurrency scheduling; move to asynchronous workers and shorter transactional claims before production. |

## Data & governance

- Keep the API and n8n bound to localhost in this demo. Use HTTPS, per-user identities, scoped authorization, network controls and secret storage before multi-user deployment.
- Keep worker and reviewer secrets separate; the worker can sync/triage but cannot approve or execute.
- The reviewer's exact comment is shown, versioned and hash-bound. Approval on a version cannot authorize a changed comment.
- Untrusted issue text is passed as data to the model. Model recommendations are never executed directly; only the fixed comment action is available.
- Live writes are restricted to configured repository identity. A remote issue is fetched immediately before write; this is a freshness check, not an atomic GitHub compare-and-swap guarantee. A concurrent remote change remains possible.
- Credentials live in .env or n8n local credential store; never commit them. Rotate secrets if disclosed. Keep access to persisted evidence and issue text restricted.
- Review older pending approvals and sync failures. Use PostgreSQL backup and restore procedures appropriate for your environment before migrations; avoid deleting the database volume.
- Operational metrics are actual database counts and model-call observations, not claims of business impact. Dashboard KPI totals cover all repos; issue filters affect the queue only.

## Known boundaries

Scheduled polling rather than public webhooks; single reviewer token; no automatic code edits, labels, assignments or closure; no Google Sheets export; bounded related-issue retrieval over most recent 500 same-repository issues; scheduled candidate scan capped at 5,000 open issues; no automatic reconciliation of ambiguous writes. No production service or AI accuracy benchmark is claimed.
