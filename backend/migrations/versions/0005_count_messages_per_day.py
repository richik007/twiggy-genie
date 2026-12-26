"""Count the messages sent to Genie each day: messages_sent_today.

Revision ID: 0005
Revises: 0004
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "messages_sent_today",
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("who", sa.String(length=40), nullable=False),
        sa.Column("messages", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("day", "who", name=op.f("pk_messages_sent_today")),
    )
    # Same reason as in 0001: Supabase's public Data API must not reach any table.
    if op.get_bind().dialect.name == "postgresql":
        op.execute('ALTER TABLE "messages_sent_today" ENABLE ROW LEVEL SECURITY')


def downgrade() -> None:
    op.drop_table("messages_sent_today")
