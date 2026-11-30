"""011_published_workflows_add_release_comments

Revision ID: e1f2a3b4c5d6
Revises: f1e2d3c4b5a6
Create Date: 2026-11-25 14:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e1f2a3b4c5d6'
down_revision: Union[str, None] = 'f1e2d3c4b5a6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'published_workflows',
        sa.Column('release_comments', sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column('published_workflows', 'release_comments')
