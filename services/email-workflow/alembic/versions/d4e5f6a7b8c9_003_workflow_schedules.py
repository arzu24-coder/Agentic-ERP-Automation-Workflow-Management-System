"""003_workflow_schedules

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-11-16 12:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'd4e5f6a7b8c9'
down_revision: Union[str, None] = 'c3d4e5f6a7b8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'workflow_schedules',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('workflow_id', sa.Integer(), nullable=False),
        sa.Column('workflow_version', sa.Integer(), nullable=False, server_default='1'),
        sa.Column('schedule_name', sa.String(length=255), nullable=False),
        sa.Column('scheduled_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('timezone', sa.String(length=100), nullable=False, server_default='Asia/Kolkata'),
        sa.Column('repeat_type', sa.String(length=50), nullable=False),
        sa.Column('cron_expression', sa.String(length=255), nullable=True),
        sa.Column('selected_weekdays', sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'), nullable=True),
        sa.Column('input_payload', sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'), nullable=True),
        sa.Column('status', sa.String(length=50), nullable=False, server_default='ACTIVE'),
        sa.Column('temporal_schedule_id', sa.String(length=255), nullable=False),
        sa.Column('last_execution_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('next_execution_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['workflow_id'], ['phase3_workflows.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_workflow_schedules_id'), 'workflow_schedules', ['id'], unique=False)
    op.create_index(op.f('ix_workflow_schedules_workflow_id'), 'workflow_schedules', ['workflow_id'], unique=False)
    op.create_index(op.f('ix_workflow_schedules_status'), 'workflow_schedules', ['status'], unique=False)
    op.create_index(op.f('ix_workflow_schedules_temporal_schedule_id'), 'workflow_schedules', ['temporal_schedule_id'], unique=True)


def downgrade() -> None:
    op.drop_index(op.f('ix_workflow_schedules_temporal_schedule_id'), table_name='workflow_schedules')
    op.drop_index(op.f('ix_workflow_schedules_status'), table_name='workflow_schedules')
    op.drop_index(op.f('ix_workflow_schedules_workflow_id'), table_name='workflow_schedules')
    op.drop_index(op.f('ix_workflow_schedules_id'), table_name='workflow_schedules')
    op.drop_table('workflow_schedules')

