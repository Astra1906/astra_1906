"""Durable approval actions and recipient call responses."""
from alembic import op
import sqlalchemy as sa

revision = "0002_agent_actions"
down_revision = "0001_initial_family_memory"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("call_proposals") as batch:
        batch.drop_constraint("proposalstatus", type_="check")
        batch.create_check_constraint("proposalstatus", "status IN ('proposed', 'confirmed', 'declined', 'reschedule_requested')")
    op.create_index(
        "uq_active_call_proposal_slot", "call_proposals",
        ["family_id", "requester_id", "target_id", "proposed_at"], unique=True,
        postgresql_where=sa.text("status IN ('proposed', 'confirmed', 'reschedule_requested')"),
        sqlite_where=sa.text("status IN ('proposed', 'confirmed', 'reschedule_requested')"),
    )
    op.create_table("pending_agent_actions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("family_id", sa.Uuid(), sa.ForeignKey("family_circles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("requester_id", sa.Uuid(), sa.ForeignKey("members.id", ondelete="CASCADE"), nullable=False),
        sa.Column("target_id", sa.Uuid(), sa.ForeignKey("members.id", ondelete="CASCADE"), nullable=False),
        sa.Column("proposed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duration_minutes", sa.Integer(), nullable=False),
        sa.Column("conversation_starter", sa.String(500)),
        sa.Column("arguments_hash", sa.String(64), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("duration_minutes > 0", name="ck_agent_action_duration"),
        sa.CheckConstraint("status IN ('pending', 'approved', 'rejected', 'expired')", name="agentactionstatus"))
    op.create_index("ix_agent_actions_family_status", "pending_agent_actions", ["family_id", "status"])


def downgrade():
    op.drop_index("ix_agent_actions_family_status", table_name="pending_agent_actions")
    op.drop_table("pending_agent_actions")
    op.drop_index("uq_active_call_proposal_slot", table_name="call_proposals")
    with op.batch_alter_table("call_proposals") as batch:
        batch.drop_constraint("proposalstatus", type_="check")
        batch.create_check_constraint("proposalstatus", "status IN ('proposed', 'confirmed', 'declined')")
