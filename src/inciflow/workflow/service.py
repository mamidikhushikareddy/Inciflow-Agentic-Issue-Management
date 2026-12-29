"""Versioned recommendation, human review, and guarded comment execution."""
from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session
from fastapi import HTTPException

from inciflow.core.config import settings
from inciflow.integrations.github import GitHubClient
from inciflow.persistence.models import (
    Action, Approval, AuditEvent, EvidenceItem, Issue, Job, Repository,
    ResolutionPlan, TriageResult,
)
from inciflow.workflow.analysis import digest, recommend, snapshot, terms
from inciflow.workflow.config import model_mode, write_enabled

LOG = logging.getLogger(__name__)
DEMO_REPO = "inciflow-demo/sample-issues"


def audit(session: Session, kind: str, actor: str, entity: str, entity_id: object, payload: dict) -> None:
    session.add(AuditEvent(event_type=kind, actor_type="worker" if actor == "n8n-worker" else "reviewer",
                           actor_id=actor, entity_type=entity, entity_id=str(entity_id), event_payload=payload))


def issue_lock(session: Session, issue_id: UUID) -> Issue:
    issue = session.scalar(select(Issue).where(Issue.id == issue_id).with_for_update())
    if issue is None:
        raise HTTPException(404, "Issue not found")
    return issue


def latest_plan(session: Session, issue_id: UUID) -> ResolutionPlan | None:
    return session.scalar(select(ResolutionPlan).where(ResolutionPlan.issue_id == issue_id)
                          .order_by(ResolutionPlan.version.desc()).limit(1))


def configured_repository(repo: Repository) -> bool:
    return bool(settings.github_owner and settings.github_repository and
                repo.full_name.lower() == f"{settings.github_owner}/{settings.github_repository}".lower() and
                repo.owner.lower() == settings.github_owner.lower() and repo.name.lower() == settings.github_repository.lower())


def evidence_for(session: Session, issue: Issue, repo: Repository) -> list[dict]:
    prefix = f"github:{repo.full_name}#{issue.issue_number}"
    primary = f"{issue.title}\n{issue.body or ''}"[:5000]
    evidence = [{"id": "E1", "type": "issue", "ref": prefix, "excerpt": primary}]
    # Bounded lexical retrieval against locally ingested issues, no external vector store required.
    base = terms(primary)
    others = session.scalars(select(Issue).where(Issue.repository_id == repo.id, Issue.id != issue.id)
                             .order_by(Issue.updated_at_github.desc().nullslast()).limit(500)).all()
    ranked = []
    for other in others:
        words = terms((other.title + " " + (other.body or ""))[:3000])
        score = len(base & words) / max(1, len(base | words))
        if score >= 0.06:
            ranked.append((score, other))
    for score, other in sorted(ranked, key=lambda item: item[0], reverse=True)[:3]:
        evidence.append({"id": f"E{len(evidence)+1}", "type": "related_issue",
                         "ref": f"github:{repo.full_name}#{other.issue_number}",
                         "excerpt": (other.title + "\n" + (other.body or ""))[:1500], "score": round(score, 5)})
    if repo.full_name != DEMO_REPO and configured_repository(repo):
        with GitHubClient(token=settings.github_token) as client:
            comments = client.fetch_issue_comments(repo.owner, repo.name, issue.issue_number)
        for comment in comments[-5:]:
            body = comment.get("body")
            if isinstance(body, str) and body.strip():
                evidence.append({"id": f"E{len(evidence)+1}", "type": "comment",
                                 "ref": f"{prefix}/comments/{comment['id']}", "excerpt": body[:1000]})
    return evidence


def store_evidence(session: Session, issue_id: UUID, evidence: list[dict]) -> None:
    for e in evidence:
        row = session.scalar(select(EvidenceItem).where(EvidenceItem.issue_id == issue_id, EvidenceItem.source_ref == e["ref"]))
        if row is None:
            row = EvidenceItem(issue_id=issue_id, source_ref=e["ref"], source_type=e["type"], provenance={})
            session.add(row)
        row.content_excerpt = e["excerpt"]
        row.content_sha256 = digest(e["excerpt"])
        row.relevance_score = e.get("score")
        row.provenance = {"evidence_id": e["id"]}
        row.retrieved_at = datetime.now(UTC)


def generate_plan(session: Session, issue_id: UUID, actor: str) -> dict:
    """Serialize on the issue row; duplicate versions are never generated for the same source."""
    now = datetime.now(UTC)
    with session.begin():
        issue = issue_lock(session, issue_id)
        if issue.state != "open":
            raise HTTPException(409, "Only open issues can be triaged")
        repo = session.get(Repository, issue.repository_id)
        if not repo or not repo.is_active:
            raise HTTPException(409, "Repository is inactive")
        source = snapshot(issue)
        fingerprint = digest(source)
        old = latest_plan(session, issue.id)
        mode = model_mode()
        desired_provider = "groq" if mode == "groq" else "offline-rule-baseline"
        if old and old.plan_payload.get("source_sha256") == fingerprint and old.plan_payload.get("metrics", {}).get("provider") == desired_provider:
            return {"status": "existing", "plan_id": str(old.id)}
        if old and old.status in ("executing", "failed"):
            # Failed/uncertain external executions require operator reconciliation.
            raise HTTPException(409, "Previous execution requires reconciliation")
        idempotency_key = f"triage:{issue.id}:{fingerprint}:{mode}"
        job = session.scalar(select(Job).where(Job.idempotency_key == idempotency_key))
        if job is None:
            job = Job(job_type="triage", issue_id=issue.id, idempotency_key=idempotency_key,
                      status="queued", attempts=0, max_attempts=3, payload={"source_sha256": fingerprint})
            session.add(job)
            session.flush()
        if job.attempts >= job.max_attempts or (job.status == "failed" and job.available_at > now):
            return {"status": "retry_deferred", "job_id": str(job.id), "attempts": job.attempts}
        job.status, job.attempts, job.locked_at = "running", job.attempts + 1, now
        try:
            evidence = evidence_for(session, issue, repo)
            result, metrics = recommend(evidence)
        except Exception as exc:
            # No provider outputs, credentials or issue body in server logs/errors.
            LOG.warning("Triage failed (%s) for issue %s", type(exc).__name__, issue.id)
            job.status = "failed"
            job.last_error = type(exc).__name__
            job.available_at = now + timedelta(seconds=min(300, 30 * 2 ** (job.attempts - 1)))
            audit(session, "triage.failed", actor, "job", job.id, {"error_type": type(exc).__name__, "attempts": job.attempts})
            return {"status": "failed", "job_id": str(job.id), "error": type(exc).__name__}
        store_evidence(session, issue.id, evidence)
        triage = TriageResult(issue_id=issue.id, job_id=job.id, category=result.category,
                             severity=result.severity, confidence=result.confidence, rationale=result.rationale,
                             model_provider=metrics["provider"], model_name=metrics["model"],
                             result_payload={"recommendation": result.model_dump(), "metrics": metrics})
        session.add(triage)
        session.flush()
        version = (old.version if old else 0) + 1
        # Model output is never a command or target. Only a single bounded comment is proposed.
        body = ("Inciflow reviewed triage proposal\n\n"
                f"Category: {result.category} | Severity: {result.severity} | Priority: {result.priority}\n\n"
                "Recommended investigation:\n" + "\n".join(f"- {step}" for step in result.steps)
                + "\n\nHypotheses, not confirmed findings. Human review required.\n"
                f"<!-- inciflow:{issue.id}:v{version} -->")
        payload = {"source_sha256": fingerprint, "repository": repo.full_name,
                   "issue_number": issue.issue_number, "recommendation": result.model_dump(),
                   "evidence": evidence, "metrics": metrics,
                   "action": {"type": "add_comment", "body": body}}
        plan_hash = digest(payload)
        plan = ResolutionPlan(issue_id=issue.id, triage_result_id=triage.id, version=version,
                              status="pending_review", plan_payload=payload, plan_sha256=plan_hash,
                              generated_by=metrics["provider"], rationale=result.rationale)
        if old and old.status in ("pending_review", "approved", "draft"):
            old.status = "stale"
            for previous in session.scalars(select(Approval).where(Approval.resolution_plan_id == old.id,
                                                                      Approval.status.in_(["pending", "approved"]))):
                previous.status = "revoked"
        session.add(plan)
        session.flush()
        session.add(Approval(resolution_plan_id=plan.id, status="pending", plan_sha256=plan_hash,
                             expires_at=now + timedelta(hours=24)))
        job.status, job.completed_at, job.last_error = "succeeded", datetime.now(UTC), None
        audit(session, "plan.generated", actor, "plan", plan.id, {"version": version, "sha256": plan_hash, "metrics": metrics})
        return {"status": "pending_review", "plan_id": str(plan.id), "metrics": metrics}


def plan_lock(session: Session, plan_id: UUID) -> tuple[Issue, ResolutionPlan, Approval]:
    initial = session.get(ResolutionPlan, plan_id)
    if initial is None:
        raise HTTPException(404, "Plan not found")
    # Same lock ordering as generation, even when two reviewers race.
    issue = issue_lock(session, initial.issue_id)
    plan = session.scalar(select(ResolutionPlan).where(ResolutionPlan.id == plan_id).with_for_update()
                          .execution_options(populate_existing=True))
    approval = session.scalar(select(Approval).where(Approval.resolution_plan_id == plan.id)
                              .order_by(Approval.created_at.desc()).limit(1).with_for_update())
    if approval is None:
        raise HTTPException(409, "Plan has no approval record")
    return issue, plan, approval


def validate_version(session: Session, issue: Issue, plan: ResolutionPlan, approval: Approval, expected_hash: str):
    newest = latest_plan(session, issue.id)
    if newest.id != plan.id or approval.plan_sha256 != plan.plan_sha256 or expected_hash != plan.plan_sha256:
        raise HTTPException(409, "Plan version/hash mismatch; refresh review")
    if digest(plan.plan_payload) != plan.plan_sha256 or digest(snapshot(issue)) != plan.plan_payload["source_sha256"] or issue.state != "open":
        raise HTTPException(409, "Issue or plan changed; re-triage before approval/execution")
    if approval.expires_at <= datetime.now(UTC):
        raise HTTPException(409, "Approval expired")


def review_plan(session: Session, plan_id: UUID, expected_hash: str, decision: str, comment: str | None, actor: str) -> dict:
    with session.begin():
        issue, plan, approval = plan_lock(session, plan_id)
        validate_version(session, issue, plan, approval, expected_hash)
        if plan.status != "pending_review" or approval.status != "pending":
            raise HTTPException(409, "Plan is not pending review")
        plan.status = approval.status = "approved" if decision == "approve" else "rejected"
        approval.reviewer_id, approval.reviewer_comment, approval.reviewed_at = actor, comment, datetime.now(UTC)
        audit(session, f"plan.{plan.status}", actor, "plan", plan.id, {"sha256": plan.plan_sha256, "comment": comment})
        return {"status": plan.status, "plan_id": str(plan.id)}


def execute_plan(session: Session, plan_id: UUID, expected_hash: str, actor: str, simulate: bool) -> dict:
    """Persist an execution claim before I/O; ambiguous writes never get retried."""
    with session.begin():
        issue, plan, approval = plan_lock(session, plan_id)
        validate_version(session, issue, plan, approval, expected_hash)
        if plan.status != "approved" or approval.status != "approved":
            raise HTTPException(409, "An approved, unexecuted plan is required")
        repo = session.get(Repository, issue.repository_id)
        if not simulate and (not write_enabled() or not configured_repository(repo) or repo.full_name == DEMO_REPO or not settings.github_token):
            raise HTTPException(403, "Live writes disabled or repository not allowlisted")
        action_spec = plan.plan_payload.get("action")
        if not isinstance(action_spec, dict) or action_spec.get("type") != "add_comment" or not isinstance(action_spec.get("body"), str):
            raise HTTPException(409, "Unsupported action")
        body = action_spec["body"]
        if len(body) > 5000:
            raise HTTPException(409, "Comment exceeds safe limit")
        action = Action(issue_id=issue.id, resolution_plan_id=plan.id, approval_id=approval.id,
                        action_type="add_comment", status="executing", plan_sha256=plan.plan_sha256,
                        idempotency_key=f"comment:{plan.id}:{plan.plan_sha256}", action_payload={"body": body, "simulate": simulate},
                        started_at=datetime.now(UTC))
        session.add(action)
        session.flush()
        plan.status = "executing"
        action_id, saved_source = action.id, snapshot(issue)
        owner, repository, number = repo.owner, repo.name, issue.issue_number
        repo_id = repo.github_repo_id
        audit(session, "action.claimed", actor, "action", action_id, {"simulate": simulate})
    outcome, details, external, error = "succeeded", {"mode": "simulation", "posted": False}, None, None
    if not simulate:
        sent = False
        try:
            with GitHubClient(token=settings.github_token) as client:
                remote_repo = client.fetch_repository(owner, repository)
                remote = client.fetch_issue(owner, repository, number)
                # Normalize remote values through the same snapshot contract.
                remote_source = snapshot(remote)
                if remote_repo.github_repo_id != repo_id or remote_repo.full_name.lower() != f"{owner}/{repository}".lower() or digest(remote_source) != digest(saved_source):
                    raise ValueError("Remote issue changed; do not post")
                sent = True
                data = client.post_issue_comment(owner, repository, number, body)
            details = {"mode": "live", "posted": True, "github_comment_id": data["id"]}
            external = str(data["id"])
        except Exception as exc:
            outcome = "uncertain" if sent else "failed"
            error = type(exc).__name__
            details = {"mode": "live", "posted": None if sent else False, "reconcile_manually": True}
            LOG.warning("Controlled comment failed (%s) for action %s", error, action_id)
    with session.begin():
        # No automatic retry of an already-claimed action, including process failure.
        current = session.get(Action, action_id)
        current.status, current.result_payload, current.external_reference, current.error_message = outcome, details, external, error
        current.completed_at = datetime.now(UTC)
        current_plan = session.get(ResolutionPlan, plan_id)
        current_plan.status = "completed" if outcome == "succeeded" else "failed"
        audit(session, f"action.{outcome}", actor, "action", action_id, details)
    return {"status": outcome, "action_id": str(action_id), **details}

def revise_plan(session: Session, plan_id: UUID, expected_hash: str, body: str, actor: str) -> dict:
    """Manual edit/re-submit creates a new immutable version and fresh approval."""
    with session.begin():
        issue, old, approval = plan_lock(session, plan_id)
        newest = latest_plan(session, issue.id)
        if newest.id != old.id or old.plan_sha256 != expected_hash or digest(old.plan_payload) != old.plan_sha256:
            raise HTTPException(409, "Plan changed; refresh")
        if old.status not in ("pending_review", "approved", "rejected") or issue.state != "open":
            raise HTTPException(409, "Plan cannot be revised in its current state")
        if old.plan_payload.get("source_sha256") != digest(snapshot(issue)):
            raise HTTPException(409, "Issue changed; re-triage instead")
        payload = dict(old.plan_payload)
        version = old.version + 1
        body = body.strip()
        if not body or len(body) > 4500:
            raise HTTPException(422, "Comment must contain 1–4500 characters")
        payload["action"] = {"type": "add_comment", "body": body}
        payload["review_revision"] = {"previous_sha256": old.plan_sha256, "editor": actor}
        # Do not count repeated model usage on a reviewer-only version.
        payload["metrics"] = {**payload["metrics"], "latency_ms": None, "input_tokens": None,
                              "output_tokens": None, "estimated_cost_usd": None}
        plan = ResolutionPlan(issue_id=issue.id, triage_result_id=old.triage_result_id, version=version,
                              status="pending_review", plan_payload=payload, plan_sha256=digest(payload),
                              generated_by="reviewer-edit", rationale=old.rationale)
        old.status = "stale"
        if approval.status in ("pending", "approved"):
            approval.status = "revoked"
        session.add(plan)
        session.flush()
        session.add(Approval(resolution_plan_id=plan.id, status="pending", plan_sha256=plan.plan_sha256,
                             expires_at=datetime.now(UTC)+timedelta(hours=24)))
        audit(session, "plan.revised", actor, "plan", plan.id, {"previous_plan_id": str(old.id), "sha256": plan.plan_sha256})
        return {"status": "pending_review", "plan_id": str(plan.id)}
