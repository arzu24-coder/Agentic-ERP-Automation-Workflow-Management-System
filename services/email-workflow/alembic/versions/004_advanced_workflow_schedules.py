"""004_advanced_workflow_schedules

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-11-16 13:30:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'e5f6a7b8c9d0'
down_revision: Union[str, None] = 'd4e5f6a7b8c9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Add advanced schedule fields to workflow_schedules
    op.add_column('workflow_schedules', sa.Column('schedule_type', sa.String(length=50), nullable=True))
    op.add_column('workflow_schedules', sa.Column('start_date', sa.Date(), nullable=True))
    op.add_column('workflow_schedules', sa.Column('end_date', sa.Date(), nullable=True))
    op.add_column('workflow_schedules', sa.Column('no_end_date', sa.Boolean(), nullable=False, server_default=sa.text('false')))
    op.add_column('workflow_schedules', sa.Column('selected_days', sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'), nullable=True))
    op.add_column('workflow_schedules', sa.Column('time_slots', sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'), nullable=True))
    op.add_column('workflow_schedules', sa.Column('automatic_retry', sa.Boolean(), nullable=False, server_default=sa.text('false')))
    op.add_column('workflow_schedules', sa.Column('max_retries', sa.Integer(), nullable=False, server_default=sa.text('3')))
    op.add_column('workflow_schedules', sa.Column('notification_email', sa.String(length=255), nullable=True))
    op.add_column('workflow_schedules', sa.Column('notify_on_success', sa.Boolean(), nullable=False, server_default=sa.text('false')))
    op.add_column('workflow_schedules', sa.Column('notify_on_failure', sa.Boolean(), nullable=False, server_default=sa.text('true')))

    # Allow repeat_type in 003 to be nullable if it had a constraint
    op.alter_column('workflow_schedules', 'repeat_type', existing_type=sa.String(length=50), nullable=True)

    # 2. Add schedule_id to workflow_executions
    op.add_column('workflow_executions', sa.Column('schedule_id', sa.Integer(), nullable=True))
    op.create_foreign_key(
        'fk_workflow_executions_schedule_id',
        'workflow_executions',
        'workflow_schedules',
        ['schedule_id'],
        ['id'],
        ondelete='SET NULL'
    )
    op.create_index(op.f('ix_workflow_executions_schedule_id'), 'workflow_executions', ['schedule_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_workflow_executions_schedule_id'), table_name='workflow_executions')
    op.drop_constraint('fk_workflow_executions_schedule_id', 'workflow_executions', type_='foreignkey')
    op.drop_column('workflow_executions', 'schedule_id')

    op.drop_column('workflow_schedules', 'notify_on_failure')
    op.drop_column('workflow_schedules', 'notify_on_success')
    op.drop_column('workflow_schedules', 'notification_email')
    op.drop_column('workflow_schedules', 'max_retries')
    op.drop_column('workflow_schedules', 'automatic_retry')
    op.drop_column('workflow_schedules', 'time_slots')
    op.drop_column('workflow_schedules', 'selected_days')
    op.drop_column('workflow_schedules', 'no_end_date')
    op.drop_column('workflow_schedules', 'end_date')
    op.drop_column('workflow_schedules', 'start_date')
    op.drop_column('workflow_schedules', 'schedule_type')
