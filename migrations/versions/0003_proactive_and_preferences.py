"""Proactive suggestions and per-member notification preferences."""
from alembic import op
import sqlalchemy as sa

revision = "0003_proactive_and_preferences"
down_revision = "0002_agent_actions"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("notification_preferences",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("family_id", sa.Uuid(), sa.ForeignKey("family_circles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("member_id", sa.Uuid(), sa.ForeignKey("members.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("proactive_enabled", sa.Boolean(), nullable=False),
        sa.Column("quiet_start", sa.Time(), nullable=False), sa.Column("quiet_end", sa.Time(), nullable=False),
        sa.Column("cooldown_hours", sa.Integer(), nullable=False), sa.Column("timezone", sa.String(64), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("cooldown_hours >= 0 AND cooldown_hours <= 720", name="ck_preference_cooldown"))
    op.create_table("proactive_suggestions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("family_id", sa.Uuid(), sa.ForeignKey("family_circles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("member_id", sa.Uuid(), sa.ForeignKey("members.id", ondelete="CASCADE"), nullable=False),
        sa.Column("target_id", sa.Uuid(), sa.ForeignKey("members.id", ondelete="SET NULL")),
        sa.Column("trigger", sa.String(24), nullable=False), sa.Column("dedupe_key", sa.String(64), nullable=False),
        sa.Column("title", sa.String(160), nullable=False), sa.Column("message", sa.String(600), nullable=False),
        sa.Column("source_update_id", sa.Uuid(), sa.ForeignKey("family_updates.id", ondelete="SET NULL")),
        sa.Column("source_event_id", sa.Uuid(), sa.ForeignKey("family_events.id", ondelete="SET NULL")),
        sa.Column("source_call_proposal_id", sa.Uuid(), sa.ForeignKey("call_proposals.id", ondelete="SET NULL")),
        sa.Column("proposed_at", sa.DateTime(timezone=True)), sa.Column("status", sa.String(9), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("family_id", "member_id", "dedupe_key", name="uq_suggestion_dedupe"),
        sa.CheckConstraint("trigger IN ('upcoming_event', 'recent_event', 'family_update', 'pending_call', 'shared_availability')", name="suggestiontrigger"),
        sa.CheckConstraint("status IN ('pending', 'dismissed', 'actioned', 'expired')", name="suggestionstatus"))
    op.create_index("ix_suggestions_member_status", "proactive_suggestions", ["member_id", "status"])
    op.create_index("ix_suggestions_family_created", "proactive_suggestions", ["family_id", "created_at"])


def downgrade():
    op.drop_index("ix_suggestions_family_created", table_name="proactive_suggestions")
    op.drop_index("ix_suggestions_member_status", table_name="proactive_suggestions")
    op.drop_table("proactive_suggestions")
    op.drop_table("notification_preferences")
