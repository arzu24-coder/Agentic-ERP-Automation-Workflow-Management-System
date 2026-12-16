"""010_agentic_workflow_add_json_drop_description

Revision ID: f1e2d3c4b5a6
Revises: 9a8b7c6d5e4f
Create Date: 2026-11-24 12:45:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'f1e2d3c4b5a6'
down_revision: Union[str, None] = '9a8b7c6d5e4f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Add workflow_json to agentic_workflows (nullable=True, default=None)
    op.add_column(
        'agentic_workflows',
        sa.Column('workflow_json', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )

    # 2. Drop description column from agentic_workflows
    op.drop_column('agentic_workflows', 'description')


def downgrade() -> None:
    # 1. Re-add description column
    op.add_column(
        'agentic_workflows',
        sa.Column('description', sa.Text(), nullable=True),
    )

    # 2. Drop workflow_json column
    op.drop_column('agentic_workflows', 'workflow_json')
