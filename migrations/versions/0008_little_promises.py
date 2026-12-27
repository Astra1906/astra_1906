"""Add family commitments and persistent proactive request budgets."""
from alembic import op
import sqlalchemy as sa

revision = "0008_little_promises"
down_revision = "0007_busy_schedule"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "family_commitments",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("family_id", sa.Uuid(), sa.ForeignKey("family_circles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("members.id", ondelete="CASCADE"), nullable=False),
        sa.Column("target_id", sa.Uuid(), sa.ForeignKey("members.id", ondelete="SET NULL")),
        sa.Column("description", sa.String(500), nullable=False),
        sa.Column("dedupe_key", sa.String(64), nullable=False),
        sa.Column("source_context", sa.String(200)),
        sa.Column("source_update_id", sa.Uuid(), sa.ForeignKey("family_updates.id", ondelete="SET NULL")),
        sa.Column("source_event_id", sa.Uuid(), sa.ForeignKey("family_events.id", ondelete="SET NULL")),
        sa.Column("due_at", sa.DateTime(timezone=True)),
        sa.Column("event_offset_minutes", sa.Integer()),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("status IN ('pending', 'fulfilled', 'dismissed')", name="commitmentstatus"),
        sa.CheckConstraint("event_offset_minutes IS NULL OR source_event_id IS NOT NULL", name="ck_commitment_event_offset_requires_event"),
    )
    op.create_index("ix_commitments_family_status_due", "family_commitments", ["family_id", "status", "due_at"])
    op.create_index("ix_commitments_owner_status", "family_commitments", ["owner_id", "status"])
    op.create_index("uq_pending_commitment_dedupe", "family_commitments", ["family_id", "owner_id", "dedupe_key"], unique=True, postgresql_where=sa.text("status = 'pending'"), sqlite_where=sa.text("status = 'pending'"))

    op.add_column("proactive_suggestions", sa.Column("source_commitment_id", sa.Uuid(), nullable=True))
    op.create_foreign_key("fk_suggestions_commitment", "proactive_suggestions", "family_commitments", ["source_commitment_id"], ["id"], ondelete="SET NULL")
    op.create_index("ix_suggestions_commitment", "proactive_suggestions", ["source_commitment_id"])
    op.drop_constraint("suggestiontrigger", "proactive_suggestions", type_="check")
    op.create_check_constraint(
        "suggestiontrigger", "proactive_suggestions",
        "trigger IN ('upcoming_event', 'recent_event', 'family_update', 'pending_call', 'shared_availability', 'commitment_due')",
    )

    op.create_table(
        "daily_scheduler_budgets",
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column("reserved_requests", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "member_daily_suggestion_budgets",
        sa.Column("member_id", sa.Uuid(), sa.ForeignKey("members.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column("reserved_suggestions", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index("ix_member_suggestion_budget_day", "member_daily_suggestion_budgets", ["day"])


def downgrade():
    op.drop_index("ix_member_suggestion_budget_day", table_name="member_daily_suggestion_budgets")
    op.drop_table("member_daily_suggestion_budgets")
    op.drop_table("daily_scheduler_budgets")
    op.drop_constraint("suggestiontrigger", "proactive_suggestions", type_="check")
    op.create_check_constraint("suggestiontrigger", "proactive_suggestions", "trigger IN ('upcoming_event', 'recent_event', 'family_update', 'pending_call', 'shared_availability')")
    op.drop_index("ix_suggestions_commitment", table_name="proactive_suggestions")
    op.drop_constraint("fk_suggestions_commitment", "proactive_suggestions", type_="foreignkey")
    op.drop_column("proactive_suggestions", "source_commitment_id")
    op.drop_index("ix_commitments_owner_status", table_name="family_commitments")
    op.drop_index("uq_pending_commitment_dedupe", table_name="family_commitments")
    op.drop_index("ix_commitments_family_status_due", table_name="family_commitments")
    op.drop_table("family_commitments")
