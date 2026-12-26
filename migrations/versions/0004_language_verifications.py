"""Record language components verified by explicit live smoke tests."""
from alembic import op
import sqlalchemy as sa

revision = "0004_language_verifications"
down_revision = "0003_proactive_and_preferences"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("language_verifications",
        sa.Column("language_code", sa.String(16), primary_key=True),
        sa.Column("llm_tested_at", sa.DateTime(timezone=True)),
        sa.Column("stt_tested_at", sa.DateTime(timezone=True)),
        sa.Column("tts_tested_at", sa.DateTime(timezone=True)))


def downgrade():
    op.drop_table("language_verifications")
