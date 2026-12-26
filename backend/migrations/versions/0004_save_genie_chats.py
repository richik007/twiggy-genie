"""Save Genie's chats: genie_chats.

Revision ID: 0004
Revises: 0003
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "genie_chats",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("chat_id", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=80), nullable=False),
        sa.Column("messages", sa.JSON(), nullable=False),
        sa.Column("open_bill", sa.JSON(), nullable=True),
        sa.Column("answering_since", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_genie_chats_user_id_users"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_genie_chats")),
        sa.UniqueConstraint("user_id", "chat_id", name="one_row_per_chat_of_a_user"),
    )
    op.create_index(op.f("ix_genie_chats_user_id"), "genie_chats", ["user_id"], unique=False)

    # Same reason as in 0001: keep Supabase's public Data API out of people's conversations.
    if op.get_bind().dialect.name == "postgresql":
        op.execute('ALTER TABLE "genie_chats" ENABLE ROW LEVEL SECURITY')


def downgrade() -> None:
    op.drop_index(op.f("ix_genie_chats_user_id"), table_name="genie_chats")
    op.drop_table("genie_chats")
