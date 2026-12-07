"""token usage, cost estimates and project pricing

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-07

Hand-reviewed: renames columns instead of drop/add (no data loss) and adds the CHECK constraints
that Alembic autogenerate does not emit.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002"
down_revision: Union[str, None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TOKENS_CHECK = (
    "(input_tokens IS NULL OR input_tokens >= 0)"
    " AND (output_tokens IS NULL OR output_tokens >= 0)"
    " AND (total_tokens IS NULL OR total_tokens >= 0)"
    " AND (cached_input_tokens IS NULL OR cached_input_tokens >= 0)"
    " AND (reasoning_tokens IS NULL OR reasoning_tokens >= 0)"
)
OLD_TOKENS_CHECK = "input_tokens >= 0 AND output_tokens >= 0"
COST_CHECK = (
    "(estimated_cost_usd IS NULL OR estimated_cost_usd >= 0)"
    " AND (reported_cost_usd IS NULL OR reported_cost_usd >= 0)"
)
PRICE_CHECK = (
    "input_price_per_mtok >= 0 AND output_price_per_mtok >= 0"
    " AND (cached_input_price_per_mtok IS NULL OR cached_input_price_per_mtok >= 0)"
)
OLD_PRICE_CHECK = "input_price_per_mtok >= 0 AND output_price_per_mtok >= 0"
NUMERIC = sa.Numeric(precision=18, scale=8)


def upgrade() -> None:
    # --- model_pricing: project scope, cached price, prefix matching, versions ---------------
    op.add_column("model_pricing", sa.Column("project_id", sa.Uuid(), nullable=True))
    op.add_column(
        "model_pricing",
        sa.Column("match_prefix", sa.Boolean(), server_default="false", nullable=False),
    )
    op.add_column("model_pricing", sa.Column("cached_input_price_per_mtok", NUMERIC, nullable=True))
    op.add_column(
        "model_pricing", sa.Column("version", sa.Integer(), server_default="1", nullable=False)
    )
    op.drop_constraint(op.f("uq_model_pricing_version"), "model_pricing", type_="unique")
    op.create_index(op.f("ix_model_pricing_project_id"), "model_pricing", ["project_id"])
    op.create_index(
        "uq_model_pricing_global_entry",
        "model_pricing",
        ["provider", "model", "match_prefix", "effective_from"],
        unique=True,
        postgresql_where=sa.text("project_id IS NULL"),
    )
    op.create_index(
        "uq_model_pricing_project_entry",
        "model_pricing",
        ["project_id", "provider", "model", "match_prefix", "effective_from"],
        unique=True,
        postgresql_where=sa.text("project_id IS NOT NULL"),
    )
    op.create_foreign_key(
        op.f("fk_model_pricing_project_id_projects"),
        "model_pricing", "projects", ["project_id"], ["id"], ondelete="CASCADE",
    )
    op.drop_constraint(op.f("ck_model_pricing_price_non_negative"), "model_pricing", type_="check")
    op.create_check_constraint(
        op.f("ck_model_pricing_price_non_negative"), "model_pricing", PRICE_CHECK
    )
    op.create_check_constraint(
        op.f("ck_model_pricing_valid_period"),
        "model_pricing",
        "effective_to IS NULL OR effective_to > effective_from",
    )
    op.create_check_constraint(
        op.f("ck_model_pricing_version_positive"), "model_pricing", "version >= 1"
    )

    # --- spans: usage reported by the provider (NULL = unavailable) and cost -----------------
    for name in ("input_tokens", "output_tokens"):
        op.alter_column(
            "spans", name, existing_type=sa.Integer(), nullable=True, server_default=None
        )
    op.add_column("spans", sa.Column("total_tokens", sa.Integer(), nullable=True))
    op.add_column("spans", sa.Column("cached_input_tokens", sa.Integer(), nullable=True))
    op.add_column("spans", sa.Column("reasoning_tokens", sa.Integer(), nullable=True))
    op.add_column("spans", sa.Column("usage_source", sa.String(length=20), nullable=True))
    op.add_column("spans", sa.Column("usage_details", postgresql.JSONB(), nullable=True))
    op.add_column("spans", sa.Column("usage_raw", postgresql.JSONB(), nullable=True))
    op.add_column("spans", sa.Column("reported_cost_usd", NUMERIC, nullable=True))
    op.alter_column("spans", "cost_usd", new_column_name="estimated_cost_usd")
    op.add_column(
        "spans",
        sa.Column(
            "cost_status",
            sa.Enum(
                "estimated", "no_usage", "no_pricing",
                name="cost_status", native_enum=False, create_constraint=True, length=32,
            ),
            nullable=True,
        ),
    )
    op.add_column("spans", sa.Column("cost_details", postgresql.JSONB(), nullable=True))
    op.add_column("spans", sa.Column("pricing_id", sa.Uuid(), nullable=True))
    op.add_column("spans", sa.Column("pricing_version", sa.Integer(), nullable=True))
    op.create_foreign_key(
        op.f("fk_spans_pricing_id_model_pricing"),
        "spans", "model_pricing", ["pricing_id"], ["id"], ondelete="SET NULL",
    )
    op.drop_constraint(op.f("ck_spans_tokens_non_negative"), "spans", type_="check")
    op.create_check_constraint(op.f("ck_spans_tokens_non_negative"), "spans", TOKENS_CHECK)
    op.create_check_constraint(op.f("ck_spans_cost_non_negative"), "spans", COST_CHECK)

    # --- traces ------------------------------------------------------------------------------
    for name in ("total_input_tokens", "total_output_tokens"):
        op.alter_column(
            "traces", name, existing_type=sa.Integer(), nullable=True, server_default=None
        )
    op.alter_column("traces", "total_cost_usd", new_column_name="total_estimated_cost_usd")


def downgrade() -> None:
    # Lossy by nature: "unavailable" (NULL) token counts become 0 again.
    op.alter_column("traces", "total_estimated_cost_usd", new_column_name="total_cost_usd")
    for name in ("total_output_tokens", "total_input_tokens"):
        op.execute(f"UPDATE traces SET {name} = 0 WHERE {name} IS NULL")
        op.alter_column(
            "traces", name, existing_type=sa.Integer(), nullable=False, server_default="0"
        )

    op.drop_constraint(op.f("ck_spans_cost_non_negative"), "spans", type_="check")
    op.drop_constraint(op.f("ck_spans_tokens_non_negative"), "spans", type_="check")
    for name in ("output_tokens", "input_tokens"):
        op.execute(f"UPDATE spans SET {name} = 0 WHERE {name} IS NULL")
        op.alter_column(
            "spans", name, existing_type=sa.Integer(), nullable=False, server_default="0"
        )
    op.create_check_constraint(op.f("ck_spans_tokens_non_negative"), "spans", OLD_TOKENS_CHECK)
    op.drop_constraint(op.f("fk_spans_pricing_id_model_pricing"), "spans", type_="foreignkey")
    for name in (
        "pricing_version", "pricing_id", "cost_details", "cost_status", "reported_cost_usd",
        "usage_raw", "usage_details", "usage_source", "reasoning_tokens",
        "cached_input_tokens", "total_tokens",
    ):
        op.drop_column("spans", name)
    op.alter_column("spans", "estimated_cost_usd", new_column_name="cost_usd")

    op.drop_constraint(op.f("ck_model_pricing_version_positive"), "model_pricing", type_="check")
    op.drop_constraint(op.f("ck_model_pricing_valid_period"), "model_pricing", type_="check")
    op.drop_constraint(op.f("ck_model_pricing_price_non_negative"), "model_pricing", type_="check")
    # Project-specific prices cannot exist in the old (global-only) schema.
    op.execute("DELETE FROM model_pricing WHERE project_id IS NOT NULL")
    op.create_check_constraint(
        op.f("ck_model_pricing_price_non_negative"), "model_pricing", OLD_PRICE_CHECK
    )
    op.drop_constraint(
        op.f("fk_model_pricing_project_id_projects"), "model_pricing", type_="foreignkey"
    )
    op.drop_index("uq_model_pricing_project_entry", table_name="model_pricing")
    op.drop_index("uq_model_pricing_global_entry", table_name="model_pricing")
    op.drop_index(op.f("ix_model_pricing_project_id"), table_name="model_pricing")
    op.create_unique_constraint(
        op.f("uq_model_pricing_version"), "model_pricing", ["provider", "model", "effective_from"]
    )
    for name in ("version", "cached_input_price_per_mtok", "match_prefix", "project_id"):
        op.drop_column("model_pricing", name)
