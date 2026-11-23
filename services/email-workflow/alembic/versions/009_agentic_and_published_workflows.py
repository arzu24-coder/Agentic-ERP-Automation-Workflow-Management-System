"""009_agentic_and_published_workflows

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-11-23 16:30:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '9a8b7c6d5e4f'
down_revision: Union[str, None] = 'b2c3d4e5f6a7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Create agentic_workflows table
    op.create_table(
        'agentic_workflows',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('project_id', sa.Integer(), nullable=False),
        sa.Column('workflow_name', sa.String(length=255), nullable=False),
        sa.Column('assigned_to', sa.Integer(), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('status', sa.String(length=50), nullable=False, server_default='DRAFT'),
        sa.Column('version', sa.String(length=50), nullable=False, server_default='v1.0.0'),
        sa.Column('created_by', sa.String(length=255), nullable=True),
        sa.Column('updated_by', sa.String(length=255), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['assigned_to'], ['users.id'], ondelete='RESTRICT'),
        sa.UniqueConstraint('project_id', 'workflow_name', name='uq_agentic_workflows_project_name'),
    )
    op.create_index(op.f('ix_agentic_workflows_id'), 'agentic_workflows', ['id'], unique=False)
    op.create_index(op.f('ix_agentic_workflows_project_id'), 'agentic_workflows', ['project_id'], unique=False)
    op.create_index(op.f('ix_agentic_workflows_assigned_to'), 'agentic_workflows', ['assigned_to'], unique=False)
    op.create_index(op.f('ix_agentic_workflows_workflow_name'), 'agentic_workflows', ['workflow_name'], unique=False)

    # 2. Create published_workflows table
    op.create_table(
        'published_workflows',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('project_id', sa.Integer(), nullable=False),
        sa.Column('workflow_id', sa.Integer(), nullable=False),
        sa.Column(
            'workflow_json',
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'),
            nullable=False,
        ),
        sa.Column(
            'referenced_workflows',
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'),
            nullable=False,
            server_default='[]',
        ),
        sa.Column('status', sa.String(length=50), nullable=False, server_default='DRAFT'),
        sa.Column('version', sa.String(length=50), nullable=False, server_default='v1.0.0'),
        sa.Column('created_by', sa.String(length=255), nullable=True),
        sa.Column('published_by', sa.String(length=255), nullable=True),
        sa.Column('published_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
    )
    op.create_index(op.f('ix_published_workflows_id'), 'published_workflows', ['id'], unique=False)
    op.create_index(op.f('ix_published_workflows_project_id'), 'published_workflows', ['project_id'], unique=False)
    op.create_index(op.f('ix_published_workflows_workflow_id'), 'published_workflows', ['workflow_id'], unique=False)
    op.create_index(op.f('ix_published_workflows_status'), 'published_workflows', ['status'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_published_workflows_status'), table_name='published_workflows')
    op.drop_index(op.f('ix_published_workflows_workflow_id'), table_name='published_workflows')
    op.drop_index(op.f('ix_published_workflows_project_id'), table_name='published_workflows')
    op.drop_index(op.f('ix_published_workflows_id'), table_name='published_workflows')
    op.drop_table('published_workflows')

    op.drop_index(op.f('ix_agentic_workflows_workflow_name'), table_name='agentic_workflows')
    op.drop_index(op.f('ix_agentic_workflows_assigned_to'), table_name='agentic_workflows')
    op.drop_index(op.f('ix_agentic_workflows_project_id'), table_name='agentic_workflows')
    op.drop_index(op.f('ix_agentic_workflows_id'), table_name='agentic_workflows')
    op.drop_table('agentic_workflows')
