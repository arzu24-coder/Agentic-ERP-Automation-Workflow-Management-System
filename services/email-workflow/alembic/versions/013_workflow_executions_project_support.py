"""013_workflow_executions_project_support

Allow WorkflowExecution rows to track published Project / Main Workflow runs
without requiring a row in phase3_workflows (leaving phase3_workflows untouched).

Revision ID: b8c9d0e1f2a3
Revises: a7b8c9d0e1f2
Create Date: 2026-12-01 17:40:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b8c9d0e1f2a3'
down_revision: Union[str, None] = 'a7b8c9d0e1f2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column(
        'workflow_executions',
        'workflow_id',
        existing_type=sa.Integer(),
        nullable=True,
    )
    op.add_column(
        'workflow_executions',
        sa.Column('project_id', sa.Integer(), nullable=True),
    )
    op.add_column(
        'workflow_executions',
        sa.Column('published_workflow_id', sa.Integer(), nullable=True),
    )
    op.add_column(
        'workflow_executions',
        sa.Column('published_version', sa.String(length=50), nullable=True),
    )
    op.create_foreign_key(
        'fk_workflow_executions_project_id',
        'workflow_executions',
        'projects',
        ['project_id'],
        ['id'],
        ondelete='SET NULL',
    )
    op.create_foreign_key(
        'fk_workflow_executions_published_workflow_id',
        'workflow_executions',
        'published_workflows',
        ['published_workflow_id'],
        ['id'],
        ondelete='SET NULL',
    )
    op.create_index(op.f('ix_workflow_executions_project_id'), 'workflow_executions', ['project_id'], unique=False)
    op.create_index(
        op.f('ix_workflow_executions_published_workflow_id'),
        'workflow_executions',
        ['published_workflow_id'],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f('ix_workflow_executions_published_workflow_id'), table_name='workflow_executions')
    op.drop_index(op.f('ix_workflow_executions_project_id'), table_name='workflow_executions')
    op.drop_constraint('fk_workflow_executions_published_workflow_id', 'workflow_executions', type_='foreignkey')
    op.drop_constraint('fk_workflow_executions_project_id', 'workflow_executions', type_='foreignkey')
    op.drop_column('workflow_executions', 'published_version')
    op.drop_column('workflow_executions', 'published_workflow_id')
    op.drop_column('workflow_executions', 'project_id')
    op.alter_column(
        'workflow_executions',
        'workflow_id',
        existing_type=sa.Integer(),
        nullable=False,
    )
