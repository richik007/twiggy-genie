"""Safer carts and orders: cart version, allergies from chat, one order per confirmation, food safety record.

Revision ID: 0003
Revises: 0002

Existing carts and orders are kept: carts start at version 1 with no extra allergies, and orders placed before
this migration simply have no confirmation_id (a unique column may hold many empty values).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # server_default fills the rows that already exist
    op.add_column("carts", sa.Column("allergens_from_chat", sa.JSON(), nullable=False, server_default="[]"))
    op.add_column("carts", sa.Column("version", sa.Integer(), nullable=False, server_default="1"))
    # A unique INDEX, not a unique constraint: SQLite can only add a constraint by copying the table and dropping the old
    # one, and dropping "orders" would delete every row of order_items along with it.
    op.add_column("orders", sa.Column("confirmation_id", sa.String(length=40), nullable=True))
    op.create_index(op.f("ix_orders_confirmation_id"), "orders", ["confirmation_id"], unique=True)
    op.create_table(
        "food_safety_decisions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("dish_id", sa.String(length=64), nullable=False),
        sa.Column("dish_name", sa.String(length=200), nullable=False),
        sa.Column("was_allowed", sa.Boolean(), nullable=False),
        sa.Column("reasons", sa.JSON(), nullable=False),
        sa.Column("evidence", sa.JSON(), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_food_safety_decisions_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_food_safety_decisions")),
    )
    op.create_index(op.f("ix_food_safety_decisions_user_id"), "food_safety_decisions", ["user_id"], unique=False)

    # Same reason as in 0001: keep Supabase's public Data API out of this table.
    if op.get_bind().dialect.name == "postgresql":
        op.execute('ALTER TABLE "food_safety_decisions" ENABLE ROW LEVEL SECURITY')


def downgrade() -> None:
    op.drop_index(op.f("ix_food_safety_decisions_user_id"), table_name="food_safety_decisions")
    op.drop_table("food_safety_decisions")
    op.drop_index(op.f("ix_orders_confirmation_id"), table_name="orders")
    op.drop_column("orders", "confirmation_id")
    op.drop_column("carts", "version")
    op.drop_column("carts", "allergens_from_chat")
