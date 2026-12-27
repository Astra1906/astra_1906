"""Add a global daily AI budget shared by production sessions."""
from alembic import op
import sqlalchemy as sa

revision = "0010_public_ai_budget"
down_revision = "0009_busy_time_defaults"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "public_ai_daily_budgets",
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column("reserved_requests", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )


def downgrade():
    op.drop_table("public_ai_daily_budgets")
