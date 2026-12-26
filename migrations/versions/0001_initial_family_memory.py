"""Initial family memory schema."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0001_initial_family_memory"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    uuid_type = sa.Uuid()
    time_type = sa.DateTime(timezone=True)
    op.create_table("family_circles",
        sa.Column("id", uuid_type, primary_key=True), sa.Column("name", sa.String(120), nullable=False),
        sa.Column("created_at", time_type, server_default=sa.func.now(), nullable=False))
    op.create_table("members",
        sa.Column("id", uuid_type, primary_key=True), sa.Column("family_id", uuid_type, sa.ForeignKey("family_circles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("display_name", sa.String(120), nullable=False), sa.Column("role", sa.String(20), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False), sa.Column("created_at", time_type, server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("family_id", "display_name"), sa.CheckConstraint("role IN ('admin', 'member')", name="memberrole"))
    op.create_index("ix_members_family_id", "members", ["family_id"])
    op.create_table("family_updates",
        sa.Column("id", uuid_type, primary_key=True), sa.Column("family_id", uuid_type, sa.ForeignKey("family_circles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("author_id", uuid_type, sa.ForeignKey("members.id", ondelete="RESTRICT"), nullable=False), sa.Column("content", sa.Text(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False), sa.Column("created_at", time_type, server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("status IN ('proposed', 'approved')", name="updatestatus"))
    op.create_index("ix_updates_family_created", "family_updates", ["family_id", "created_at"])
    op.create_table("family_events",
        sa.Column("id", uuid_type, primary_key=True), sa.Column("family_id", uuid_type, sa.ForeignKey("family_circles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_update_id", uuid_type, sa.ForeignKey("family_updates.id", ondelete="SET NULL")), sa.Column("title", sa.String(200), nullable=False),
        sa.Column("starts_at", time_type, nullable=False), sa.Column("ends_at", time_type), sa.Column("created_at", time_type, server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("ends_at IS NULL OR ends_at >= starts_at", name="ck_event_time_order"))
    op.create_index("ix_events_family_starts", "family_events", ["family_id", "starts_at"])
    op.create_table("availability_slots",
        sa.Column("id", uuid_type, primary_key=True), sa.Column("family_id", uuid_type, sa.ForeignKey("family_circles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("member_id", uuid_type, sa.ForeignKey("members.id", ondelete="CASCADE"), nullable=False), sa.Column("starts_at", time_type, nullable=False),
        sa.Column("ends_at", time_type, nullable=False), sa.Column("confirmed", sa.Boolean(), nullable=False), sa.Column("created_at", time_type, server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("ends_at > starts_at", name="ck_availability_time_order"))
    op.create_index("ix_availability_family_time", "availability_slots", ["family_id", "starts_at", "ends_at"])
    op.create_table("call_proposals",
        sa.Column("id", uuid_type, primary_key=True), sa.Column("family_id", uuid_type, sa.ForeignKey("family_circles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("requester_id", uuid_type, sa.ForeignKey("members.id", ondelete="CASCADE"), nullable=False), sa.Column("target_id", uuid_type, sa.ForeignKey("members.id", ondelete="CASCADE"), nullable=False),
        sa.Column("proposed_at", time_type), sa.Column("status", sa.String(20), nullable=False), sa.Column("created_at", time_type, server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("status IN ('proposed', 'confirmed', 'declined')", name="proposalstatus"))
    op.create_index("ix_call_proposals_family_status", "call_proposals", ["family_id", "status"])
    op.create_table("reminders",
        sa.Column("id", uuid_type, primary_key=True), sa.Column("family_id", uuid_type, sa.ForeignKey("family_circles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("member_id", uuid_type, sa.ForeignKey("members.id", ondelete="CASCADE"), nullable=False), sa.Column("content", sa.String(500), nullable=False),
        sa.Column("due_at", time_type, nullable=False), sa.Column("status", sa.String(20), nullable=False), sa.Column("created_at", time_type, server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("status IN ('pending', 'dismissed', 'completed')", name="reminderstatus"))
    op.create_index("ix_reminders_family_due", "reminders", ["family_id", "due_at"])
    op.create_table("notifications",
        sa.Column("id", uuid_type, primary_key=True), sa.Column("family_id", uuid_type, sa.ForeignKey("family_circles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("member_id", uuid_type, sa.ForeignKey("members.id", ondelete="CASCADE"), nullable=False), sa.Column("content", sa.String(500), nullable=False),
        sa.Column("status", sa.String(20), nullable=False), sa.Column("created_at", time_type, server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("status IN ('pending', 'sent', 'read', 'failed')", name="notificationstatus"))
    op.create_index("ix_notifications_family_created", "notifications", ["family_id", "created_at"])


def downgrade():
    for table in ("notifications", "reminders", "call_proposals", "availability_slots", "family_events", "family_updates", "members", "family_circles"):
        op.drop_table(table)
