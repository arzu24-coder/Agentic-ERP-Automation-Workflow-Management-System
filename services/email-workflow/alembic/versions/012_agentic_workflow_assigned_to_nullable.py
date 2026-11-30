"""012_agentic_workflow_assigned_to_nullable

Imported workflows (copied from another project's published version) are not
assigned to any user, so agentic_workflows.assigned_to becomes nullable.

Revision ID: a7b8c9d0e1f2
Revises: e1f2a3b4c5d6
Create Date: 2026-11-30 10:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a7b8c9d0e1f2'
down_revision: Union[str, None] = 'e1f2a3b4c5d6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column(
        'agentic_workflows',
        'assigned_to',
        existing_type=sa.Integer(),
        nullable=True,
    )


def downgrade() -> None:
    # Fails if unassigned (imported) workflows exist; assign or delete them first.
    op.alter_column(
        'agentic_workflows',
        'assigned_to',
        existing_type=sa.Integer(),
        nullable=False,
    )
