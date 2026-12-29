"""Authenticated decision APIs and operational dashboard data."""
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, func, text
from sqlalchemy.orm import Session

from inciflow.ingestion.schemas import IssueIngest, RepositoryIngest
from inciflow.ingestion.service import ingest_repository_snapshot
from inciflow.persistence.database import get_db_session
from inciflow.persistence.models import Action, Approval, AuditEvent, IntegrationSync, Issue, Job, Repository, ResolutionPlan
from inciflow.workflow.analysis import digest, snapshot
from inciflow.workflow.config import reviewer, worker, write_enabled, model_mode
from inciflow.workflow.service import DEMO_REPO, execute_plan, generate_plan, review_plan, revise_plan

router = APIRouter(prefix="/api/v1", tags=["decision workflow"])


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    decision: Literal["approve", "reject"]
    comment: str | None = Field(default=None, max_length=1000)


class Revision(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    body: str = Field(min_length=1, max_length=4500)


class Execute(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    simulate: bool = True


@router.get("/health/ready", tags=["health"])
def ready(session: Session = Depends(get_db_session)):
    try:
        session.execute(text("SELECT 1"))
    except Exception as exc:
        raise HTTPException(503, "Database unavailable") from exc
    return {"status": "ready"}


@router.post("/issues/{issue_id}/triage")
def triage(issue_id: UUID, actor: str = Depends(reviewer), session: Session = Depends(get_db_session)):
    return generate_plan(session, issue_id, actor)


@router.post("/workflow/triage-next")
def next_triage(actor: str = Depends(worker), session: Session = Depends(get_db_session)):
    # Priority to most recently updated open issues; ignore already reviewed fingerprints.
    latest = (select(ResolutionPlan.issue_id, ResolutionPlan.plan_payload, ResolutionPlan.status)
              .distinct(ResolutionPlan.issue_id).order_by(ResolutionPlan.issue_id, ResolutionPlan.version.desc()).subquery())
    rows = session.execute(select(Issue, latest.c.plan_payload, latest.c.status)
                           .outerjoin(latest, latest.c.issue_id == Issue.id)
                           .join(Repository, Issue.repository_id == Repository.id)
                           .where(Issue.state == "open", Repository.is_active.is_(True))
                           .order_by(Issue.updated_at_github.desc().nullslast(), Issue.id).limit(5000)).all()
    mode = model_mode()
    deferred = set(session.scalars(select(Job.idempotency_key).where(Job.job_type == "triage", Job.status == "failed",
                               (Job.attempts >= Job.max_attempts) | (Job.available_at > datetime.now(UTC)))).all())
    selected = next((issue.id for issue, payload, status in rows
                     if status not in ("executing", "failed") and
                     (payload is None or payload.get("source_sha256") != digest(snapshot(issue))) and
                     f"triage:{issue.id}:{digest(snapshot(issue))}:{mode}" not in deferred), None)
    session.rollback()  # generate_plan owns its transaction
    if selected is None:
        return {"status": "idle", "scan_limit": 5000}
    return generate_plan(session, selected, actor)


@router.post("/plans/{plan_id}/review")
def review(plan_id: UUID, payload: Review, actor: str = Depends(reviewer), session: Session = Depends(get_db_session)):
    return review_plan(session, plan_id, payload.sha256, payload.decision, payload.comment, actor)


@router.post("/plans/{plan_id}/revise")
def revise(plan_id: UUID, payload: Revision, actor: str = Depends(reviewer), session: Session = Depends(get_db_session)):
    return revise_plan(session, plan_id, payload.sha256, payload.body, actor)


@router.post("/plans/{plan_id}/execute")
def execute(plan_id: UUID, payload: Execute, actor: str = Depends(reviewer), session: Session = Depends(get_db_session)):
    return execute_plan(session, plan_id, payload.sha256, actor, payload.simulate)


@router.post("/demo/seed")
def seed(actor: str = Depends(reviewer), session: Session = Depends(get_db_session)):
    # Synthetic issues may be used with either the offline or Groq provider.
    now = datetime(2026, 10, 24, 10, tzinfo=UTC)
    examples = [
        ("Checkout fails with 500 error", "Checkout fails after applying a discount. Expected: order created. Actual: 500 error. Reproduce with discount and saved cart.", ["bug"]),
        ("Slow order history", "Order history latency rises when filtering large accounts; compare pagination and database query plans.", ["performance"]),
        ("Document environment setup", "README lacks environment configuration and database migration steps.", ["documentation"]),
        ("Add export feature", "Feature request: export filtered issue summaries to CSV.", ["enhancement"]),
        ("Checkout error after discount", "Related simulated report: order creation fails with error after a discount is applied.", ["bug"]),
        ("Potential unauthorized access", "Security report: access-control behaviour may be incorrect. No exploit or exposed secrets supplied.", ["security"]),
    ]
    # Explicit synthetic fixture, never written to GitHub.
    result = ingest_repository_snapshot(session, repository_data=RepositoryIngest(
        github_repo_id=9_000_000_000_000_001, owner="inciflow-demo", name="sample-issues",
        full_name=DEMO_REPO, default_branch="master"),
        issues=[IssueIngest(github_issue_id=9_000_000_000_000_100+i, issue_number=i,
                    title=title, body=body, state="open", labels=labels,
                    created_at_github=now-timedelta(days=i), updated_at_github=now)
                for i, (title, body, labels) in enumerate(examples, start=1)])
    return {"status": "seeded", "issue_count": result.issue_count, "mode": "synthetic demo"}


def serialize_plan(plan: ResolutionPlan | None, approval: Approval | None = None):
    if not plan:
        return None
    return {"id": str(plan.id), "version": plan.version, "status": plan.status, "sha256": plan.plan_sha256,
            "created_at": plan.created_at, "payload": plan.plan_payload,
            "approval": {"status": approval.status, "reviewer": approval.reviewer_id,
                         "expires_at": approval.expires_at, "comment": approval.reviewer_comment} if approval else None}


@router.get("/issues/{issue_id}")
def issue_detail(issue_id: UUID, actor: str = Depends(reviewer), session: Session = Depends(get_db_session)):
    issue = session.get(Issue, issue_id)
    if issue is None:
        raise HTTPException(404, "Issue not found")
    repo = session.get(Repository, issue.repository_id)
    plan = session.scalar(select(ResolutionPlan).where(ResolutionPlan.issue_id == issue_id)
                          .order_by(ResolutionPlan.version.desc()).limit(1))
    approval = session.scalar(select(Approval).where(Approval.resolution_plan_id == plan.id)
                              .order_by(Approval.created_at.desc()).limit(1)) if plan else None
    actions = session.scalars(select(Action).where(Action.issue_id == issue_id).order_by(Action.created_at.desc()).limit(10)).all()
    jobs = session.scalars(select(Job).where(Job.issue_id == issue_id, Job.job_type == "triage").order_by(Job.created_at.desc()).limit(5)).all()
    return {"id": str(issue_id), "repository": repo.full_name, **snapshot(issue), "plan": serialize_plan(plan, approval),
            "source_current": bool(plan and plan.plan_payload.get("source_sha256") == digest(snapshot(issue))),
            "actions": [{"status": a.status, "type": a.action_type, "result": a.result_payload, "error": a.error_message, "created_at": a.created_at} for a in actions],
            "jobs": [{"status": j.status, "attempts": j.attempts, "max_attempts": j.max_attempts, "error": j.last_error} for j in jobs]}


@router.get("/dashboard")
def dashboard(actor: str = Depends(reviewer), session: Session = Depends(get_db_session),
              search: str = Query(default="", max_length=100), state: Literal["all","open","closed"] = "all",
              stage: Literal["all","untriaged","pending_review","approved","rejected","completed","failed","stale","executing"] = "all",
              repository: str = Query(default="", max_length=511), offset: int = Query(default=0, ge=0),
              limit: int = Query(default=50, ge=1, le=100)):
    latest = (select(ResolutionPlan.issue_id, ResolutionPlan.id, ResolutionPlan.version, ResolutionPlan.status,
                     ResolutionPlan.plan_payload, ResolutionPlan.created_at)
              .distinct(ResolutionPlan.issue_id).order_by(ResolutionPlan.issue_id, ResolutionPlan.version.desc()).subquery())
    stage_col = func.coalesce(latest.c.status, "untriaged")
    base = (select(Issue, Repository.full_name, latest.c.id, stage_col.label("stage"), latest.c.plan_payload, latest.c.created_at)
            .join(Repository, Repository.id == Issue.repository_id).outerjoin(latest, latest.c.issue_id == Issue.id))
    conditions = []
    if search:
        safe = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        conditions.append(Issue.title.ilike(f"%{safe}%", escape="\\"))
    if state != "all":
        conditions.append(Issue.state == state)
    if stage != "all":
        conditions.append(stage_col == stage)
    if repository:
        conditions.append(Repository.full_name == repository)
    filtered = base.where(*conditions)
    total = session.scalar(select(func.count()).select_from(filtered.subquery()))
    rows = session.execute(filtered.order_by(Issue.updated_at_github.desc().nullslast(), Issue.id).offset(offset).limit(limit)).all()
    stats = dict(session.execute(select(stage_col, func.count()).select_from(Issue)
                                 .outerjoin(latest, latest.c.issue_id == Issue.id).group_by(stage_col)).all())
    issue_counts = dict(session.execute(select(Issue.state, func.count()).group_by(Issue.state)).all())
    action_counts = dict(session.execute(select(Action.status, func.count()).group_by(Action.status)).all())
    expired_reviews = session.scalar(select(func.count(Approval.id)).join(ResolutionPlan, ResolutionPlan.id == Approval.resolution_plan_id)
        .where(Approval.status == "pending", ResolutionPlan.status == "pending_review", Approval.expires_at <= datetime.now(UTC)))
    # Operational totals over historical completed plans; latency is measured wall time, not dashboard render time.
    usage = session.execute(select(
        func.count(ResolutionPlan.id).filter(ResolutionPlan.generated_by != "reviewer-edit"),
        func.avg(ResolutionPlan.plan_payload["metrics"]["latency_ms"].as_float()),
        func.sum(ResolutionPlan.plan_payload["metrics"]["input_tokens"].as_integer()),
        func.sum(ResolutionPlan.plan_payload["metrics"]["output_tokens"].as_integer()),
        func.sum(ResolutionPlan.plan_payload["metrics"]["estimated_cost_usd"].as_float()),
    )).one()
    syncs = session.scalars(select(IntegrationSync).order_by(IntegrationSync.updated_at.desc()).limit(10)).all()
    events = session.scalars(select(AuditEvent).order_by(AuditEvent.created_at.desc()).limit(15)).all()
    repos = session.scalars(select(Repository.full_name).order_by(Repository.full_name)).all()
    return {"reviewer": actor, "ai_mode": model_mode(), "writes_enabled": write_enabled(),
            "repositories": list(repos), "total": total,
            "metrics": {"issues": sum(issue_counts.values()), "open": issue_counts.get("open", 0), "stages": stats,
                        "actions": action_counts, "expired_reviews": expired_reviews, "plans_generated": usage[0], "avg_analysis_ms": usage[1],
                        "input_tokens": usage[2], "output_tokens": usage[3], "estimated_cost_usd": usage[4]},
            "issues": [{"id": str(issue.id), "number": issue.issue_number, "title": issue.title, "repository": name,
                        "state": issue.state, "stage": status, "category": (payload or {}).get("recommendation", {}).get("category"),
                        "priority": (payload or {}).get("recommendation", {}).get("priority"),
                        "severity": (payload or {}).get("recommendation", {}).get("severity"),
                        "current": bool(payload and payload.get("source_sha256") == digest(snapshot(issue)))}
                       for issue, name, plan_id, status, payload, created_at in rows],
            "syncs": [{"status": s.status, "entity": s.entity_id, "last_synced": s.last_synced_at, "error": s.last_error} for s in syncs],
            "events": [{"type": e.event_type, "actor": e.actor_id, "entity": e.entity_type, "created_at": e.created_at} for e in events]}
