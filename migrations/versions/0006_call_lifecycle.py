"""Add proposal lineage and terminal call invitation states."""

from alembic import op
import sqlalchemy as sa


revision = "0006_call_lifecycle"
down_revision = "0005_auth_demo"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("call_proposals", sa.Column("reschedule_of_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_call_proposals_reschedule_of_id",
        "call_proposals",
        "call_proposals",
        ["reschedule_of_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_call_proposals_reschedule_of_id", "call_proposals", ["reschedule_of_id"])

    op.add_column("pending_agent_actions", sa.Column("reschedule_of_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_pending_agent_actions_reschedule_of_id",
        "pending_agent_actions",
        "call_proposals",
        ["reschedule_of_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index("ix_pending_agent_actions_reschedule_of_id", "pending_agent_actions", ["reschedule_of_id"])

    op.drop_constraint("proposalstatus", "call_proposals", type_="check")
    op.create_check_constraint(
        "proposalstatus",
        "call_proposals",
        "status IN ('proposed', 'confirmed', 'declined', 'reschedule_requested', 'superseded', 'cancelled')",
    )


def downgrade():
    bind = op.get_bind()
    newer_statuses = bind.execute(sa.text(
        "SELECT count(*) FROM call_proposals WHERE status IN ('superseded', 'cancelled')"
    )).scalar_one()
    if newer_statuses:
        raise RuntimeError("Resolve superseded/cancelled call proposals before downgrading 0006_call_lifecycle")
    op.drop_constraint("proposalstatus", "call_proposals", type_="check")
    op.create_check_constraint(
        "proposalstatus",
        "call_proposals",
        "status IN ('proposed', 'confirmed', 'declined', 'reschedule_requested')",
    )
    op.drop_index("ix_pending_agent_actions_reschedule_of_id", table_name="pending_agent_actions")
    op.drop_constraint("fk_pending_agent_actions_reschedule_of_id", "pending_agent_actions", type_="foreignkey")
    op.drop_column("pending_agent_actions", "reschedule_of_id")
    op.drop_index("ix_call_proposals_reschedule_of_id", table_name="call_proposals")
    op.drop_constraint("fk_call_proposals_reschedule_of_id", "call_proposals", type_="foreignkey")
    op.drop_column("call_proposals", "reschedule_of_id")
