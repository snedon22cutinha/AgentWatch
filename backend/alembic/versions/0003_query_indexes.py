"""indexes for the query APIs (trace/span filters, sorting, error grouping, tag filter)

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-07
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0003'
down_revision: Union[str, None] = '0002'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index('ix_errors_project_fingerprint', 'errors', ['project_id', 'fingerprint', 'occurred_at'], unique=False)
    op.create_index('ix_spans_project_kind_started', 'spans', ['project_id', 'kind', 'started_at'], unique=False)
    op.create_index('ix_spans_project_model', 'spans', ['project_id', 'model'], unique=False)
    op.create_index('ix_traces_attributes_gin', 'traces', ['attributes'], unique=False, postgresql_using='gin')
    op.create_index('ix_traces_project_duration', 'traces', ['project_id', 'duration_ms'], unique=False)
    op.create_index('ix_traces_project_status_started', 'traces', ['project_id', 'status', 'started_at'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_traces_project_status_started', table_name='traces')
    op.drop_index('ix_traces_project_duration', table_name='traces')
    op.drop_index('ix_traces_attributes_gin', table_name='traces', postgresql_using='gin')
    op.drop_index('ix_spans_project_model', table_name='spans')
    op.drop_index('ix_spans_project_kind_started', table_name='spans')
    op.drop_index('ix_errors_project_fingerprint', table_name='errors')
