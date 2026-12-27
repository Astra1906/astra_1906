"""Accounts, family invitations and isolated judge demo sessions."""

from alembic import op
import sqlalchemy as sa

revision = "0005_auth_demo"
down_revision = "0004_language_verifications"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.String(length=254), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_users_email", "users", ["email"], unique=True)

    op.add_column("members", sa.Column("user_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_members_user_id_users",
        "members",
        "users",
        ["user_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_members_user_id", "members", ["user_id"], unique=True)

    op.create_table(
        "family_invitations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("family_id", sa.Uuid(), nullable=False),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("created_by_member_id", sa.Uuid(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("max_uses", sa.Integer(), nullable=False),
        sa.Column("uses", sa.Integer(), nullable=False),
        sa.Column("revoked", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["created_by_member_id"], ["members.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["family_id"], ["family_circles.id"], ondelete="CASCADE"
        ),
        sa.CheckConstraint(
            "max_uses >= 1 AND max_uses <= 20 AND uses >= 0 AND uses <= max_uses",
            name="ck_invitation_uses",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code_hash"),
    )
    op.create_index(
        "ix_family_invitations_family",
        "family_invitations",
        ["family_id", "expires_at"],
    )

    op.create_table(
        "demo_sessions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("family_id", sa.Uuid(), nullable=False),
        sa.Column("current_member_id", sa.Uuid(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["current_member_id"], ["members.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["family_id"], ["family_circles.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
    )
    op.create_index("ix_demo_sessions_expiry", "demo_sessions", ["expires_at"])


def downgrade():
    op.drop_index("ix_demo_sessions_expiry", table_name="demo_sessions")
    op.drop_table("demo_sessions")
    op.drop_index("ix_family_invitations_family", table_name="family_invitations")
    op.drop_table("family_invitations")
    op.drop_index("ix_members_user_id", table_name="members")
    op.drop_constraint("fk_members_user_id_users", "members", type_="foreignkey")
    op.drop_column("members", "user_id")
    op.drop_index("ix_users_email", table_name="users")
    op.drop_table("users")
