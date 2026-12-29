"""Configuration for the decision and execution layer."""
import os
import hmac
from fastapi import Header, HTTPException
from inciflow.core.config import settings

def _secret(value: str | None, expected: str | None) -> bool:
    return bool(value and expected and hmac.compare_digest(value.encode(), expected.encode()))

def reviewer(authorization: str | None = Header(default=None)) -> str:
    token = authorization[7:] if authorization and authorization.startswith("Bearer ") else None
    if not _secret(token, os.getenv("INCIFLOW_REVIEW_TOKEN")):
        raise HTTPException(401, "Valid reviewer token required")
    return os.getenv("INCIFLOW_REVIEWER_ID", "local-reviewer")

def worker(x_inciflow_sync_secret: str | None = Header(default=None)) -> str:
    if not _secret(x_inciflow_sync_secret, settings.inciflow_sync_trigger_secret):
        raise HTTPException(401, "Valid worker secret required")
    return "n8n-worker"

def write_enabled() -> bool:
    return os.getenv("INCIFLOW_ENABLE_GITHUB_WRITES", "false").lower() == "true"

def model_mode() -> str:
    mode = os.getenv("INCIFLOW_AI_MODE", "demo").lower()
    if mode not in ("demo", "groq"):
        raise ValueError("INCIFLOW_AI_MODE must be demo or groq")
    return mode
