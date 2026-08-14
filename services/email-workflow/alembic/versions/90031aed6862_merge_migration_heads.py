"""merge migration heads

Revision ID: 90031aed6862
Revises: 0005_execution_tracking, 0006_workflow_activities
Create Date: 2026-08-12 09:30:02.648297
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '90031aed6862'
down_revision: Union[str, None] = ('0005_execution_tracking', '0006_workflow_activities')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
