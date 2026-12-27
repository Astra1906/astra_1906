"""Default new and unconfigured members to busy-time scheduling."""
from alembic import op
import sqlalchemy as sa

from backend.config import FAMILY_TIMEZONE

revision = "0009_busy_time_defaults"
down_revision = "0008_little_promises"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "member_scheduling_preferences",
        sa.Column("availability_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
    )

    # A member with an old, explicitly confirmed free interval stays in legacy mode.
    # Other unconfigured members receive the new default window and can schedule now.
    op.execute(sa.text("""
        UPDATE member_scheduling_preferences p
        SET mode = CASE
                WHEN EXISTS (
                    SELECT 1 FROM availability_slots a
                    WHERE a.member_id = p.member_id AND a.family_id = p.family_id AND a.confirmed = true
                ) THEN 'legacy_explicit'
                ELSE 'busy_time'
            END,
            timezone = COALESCE(NULLIF(p.timezone, ''), :application_timezone),
            preferred_call_start = COALESCE(p.preferred_call_start, '08:00:00'),
            preferred_call_end = COALESCE(p.preferred_call_end, '22:00:00'),
            confirmed_at = CASE
                WHEN EXISTS (
                    SELECT 1 FROM availability_slots a
                    WHERE a.member_id = p.member_id AND a.family_id = p.family_id AND a.confirmed = true
                ) THEN p.confirmed_at
                ELSE COALESCE(p.confirmed_at, CURRENT_TIMESTAMP)
            END
        WHERE p.mode = 'unconfigured'
    """).bindparams(application_timezone=FAMILY_TIMEZONE))

    # Older installations can have members created before the preference table or
    # outside the current API. Keep confirmed explicit slots in legacy mode.
    op.execute(sa.text("""
        INSERT INTO member_scheduling_preferences
            (member_id, family_id, mode, timezone, preferred_call_start, preferred_call_end, availability_enabled, confirmed_at)
        SELECT m.id, m.family_id,
            CASE WHEN EXISTS (
                SELECT 1 FROM availability_slots a
                WHERE a.member_id = m.id AND a.family_id = m.family_id AND a.confirmed = true
            ) THEN 'legacy_explicit' ELSE 'busy_time' END,
            COALESCE(NULLIF(np.timezone, ''), :application_timezone),
            '08:00:00', '22:00:00', true,
            CASE WHEN EXISTS (
                SELECT 1 FROM availability_slots a
                WHERE a.member_id = m.id AND a.family_id = m.family_id AND a.confirmed = true
            ) THEN NULL ELSE CURRENT_TIMESTAMP END
        FROM members m
        LEFT JOIN notification_preferences np ON np.member_id = m.id
        LEFT JOIN member_scheduling_preferences p ON p.member_id = m.id
        WHERE p.member_id IS NULL
    """).bindparams(application_timezone=FAMILY_TIMEZONE))


def downgrade():
    # Keep the backfilled mode and rows; only remove the additive opt-out column.
    op.drop_column("member_scheduling_preferences", "availability_enabled")

