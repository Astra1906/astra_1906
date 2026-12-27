"""Add opt-in busy-time scheduling while preserving legacy free slots."""
from alembic import op
import sqlalchemy as sa

revision = "0007_busy_schedule"
down_revision = "0006_call_lifecycle"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "member_scheduling_preferences",
        sa.Column("member_id", sa.Uuid(), sa.ForeignKey("members.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("family_id", sa.Uuid(), sa.ForeignKey("family_circles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("mode", sa.String(32), nullable=False, server_default="unconfigured"),
        sa.Column("timezone", sa.String(64), nullable=False, server_default="Asia/Kolkata"),
        sa.Column("preferred_call_start", sa.Time(), nullable=False, server_default="08:00:00"),
        sa.Column("preferred_call_end", sa.Time(), nullable=False, server_default="22:00:00"),
        sa.Column("confirmed_at", sa.DateTime(timezone=True)),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("mode IN ('unconfigured', 'legacy_explicit', 'busy_time')", name="ck_scheduling_mode"),
    )
    op.create_index("ix_scheduling_preferences_family", "member_scheduling_preferences", ["family_id"])
    op.create_table(
        "busy_intervals",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("family_id", sa.Uuid(), sa.ForeignKey("family_circles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("member_id", sa.Uuid(), sa.ForeignKey("members.id", ondelete="CASCADE"), nullable=False),
        sa.Column("timezone", sa.String(64), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("recurrence_weekdays", sa.JSON()),
        sa.Column("recurrence_until", sa.Date()),
        sa.Column("all_day", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("ends_at > starts_at", name="ck_busy_interval_time_order"),
    )
    op.create_index("ix_busy_intervals_member_time", "busy_intervals", ["family_id", "member_id", "starts_at", "ends_at"])
    # Existing users retain explicitly confirmed free windows. Only those users start in
    # legacy mode; new members remain unconfigured until they confirm preferences.
    op.execute(sa.text("""
        INSERT INTO member_scheduling_preferences (member_id, family_id, mode, timezone, preferred_call_start, preferred_call_end)
        SELECT m.id, m.family_id, 'legacy_explicit', COALESCE(np.timezone, 'Asia/Kolkata'), '08:00:00', '22:00:00'
        FROM members m LEFT JOIN notification_preferences np ON np.member_id = m.id
    """))


def downgrade():
    op.drop_index("ix_busy_intervals_member_time", table_name="busy_intervals")
    op.drop_table("busy_intervals")
    op.drop_index("ix_scheduling_preferences_family", table_name="member_scheduling_preferences")
    op.drop_table("member_scheduling_preferences")
