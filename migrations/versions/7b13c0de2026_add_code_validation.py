"""Add code-validation evidence without changing existing issue tables."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "7b13c0de2026"
down_revision = "fdc9e8cfe6b6"
branch_labels = None
depends_on = None

def upgrade():
    op.create_table("code_validation_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("issue_id", sa.Uuid(), nullable=True),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("origin", sa.String(32), nullable=False),
        sa.Column("function_name", sa.String(100), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("cases", postgresql.JSONB(), nullable=False),
        sa.Column("report", postgresql.JSONB(), nullable=False),
        sa.Column("artifact_sha256", sa.String(64), nullable=False),
        sa.Column("validation_status", sa.String(32), nullable=False),
        sa.Column("review_status", sa.String(32), nullable=False),
        sa.Column("review_actor", sa.String(255), nullable=True),
        sa.Column("review_comment", sa.Text(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_code_validation_runs")),
        sa.ForeignKeyConstraint(["issue_id"], ["issues.id"], ondelete="RESTRICT", name=op.f("fk_code_validation_runs_issue_id_issues")),
        sa.CheckConstraint("validation_status IN ('blocked','failed','passed')", name=op.f("ck_code_validation_runs_validation_status_allowed")),
        sa.CheckConstraint("review_status IN ('blocked','pending_review','approved','rejected')", name=op.f("ck_code_validation_runs_review_status_allowed")))
    op.create_index("ix_code_validation_runs_issue_id", "code_validation_runs", ["issue_id"])
    op.create_index("ix_code_validation_runs_review_status", "code_validation_runs", ["review_status"])

def downgrade():
    op.drop_index("ix_code_validation_runs_review_status", table_name="code_validation_runs")
    op.drop_index("ix_code_validation_runs_issue_id", table_name="code_validation_runs")
    op.drop_table("code_validation_runs")
