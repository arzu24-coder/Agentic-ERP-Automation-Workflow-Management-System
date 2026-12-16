"""006_projects

Revision ID: f6a7b8c9d0e1
Revises: cdc3d6ec18e4
Create Date: 2026-11-17 17:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'f6a7b8c9d0e1'
down_revision: Union[str, None] = 'cdc3d6ec18e4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Create projects table
    op.create_table(
        'projects',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('project_name', sa.String(length=255), nullable=False),
        sa.Column('version_name', sa.String(length=100), nullable=False, server_default='v1.0'),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('project_url', sa.String(length=1024), nullable=True),
        sa.Column('status', sa.String(length=50), nullable=False, server_default='ACTIVE'),
        sa.Column('created_by', sa.String(length=255), nullable=True),
        sa.Column('updated_by', sa.String(length=255), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('project_name', 'version_name', name='uq_projects_name_version'),
    )
    op.create_index(op.f('ix_projects_id'), 'projects', ['id'], unique=False)
    op.create_index(op.f('ix_projects_project_name'), 'projects', ['project_name'], unique=False)

    # 2. Add project_id to phase3_workflows table
    op.add_column('phase3_workflows', sa.Column('project_id', sa.Integer(), nullable=True))
    op.create_foreign_key(
        'fk_phase3_workflows_project_id',
        'phase3_workflows',
        'projects',
        ['project_id'],
        ['id'],
        ondelete='SET NULL',
    )
    op.create_index(op.f('ix_phase3_workflows_project_id'), 'phase3_workflows', ['project_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_phase3_workflows_project_id'), table_name='phase3_workflows')
    op.drop_constraint('fk_phase3_workflows_project_id', 'phase3_workflows', type_='foreignkey')
    op.drop_column('phase3_workflows', 'project_id')
    op.drop_index(op.f('ix_projects_project_name'), table_name='projects')
    op.drop_index(op.f('ix_projects_id'), table_name='projects')
    op.drop_table('projects')
