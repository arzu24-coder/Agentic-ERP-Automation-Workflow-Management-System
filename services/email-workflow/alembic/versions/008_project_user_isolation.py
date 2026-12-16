"""008_project_user_isolation

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2026-11-18 17:10:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'b2c3d4e5f6a7'
down_revision: Union[str, None] = 'a1b2c3d4e5f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Drop global name+version constraint so different users can have identical project names
    try:
        op.drop_constraint('uq_projects_name_version', 'projects', type_='unique')
    except Exception:
        pass

    try:
        op.create_unique_constraint(
            'uq_projects_user_name_version',
            'projects',
            ['user_id', 'project_name', 'version_name'],
        )
    except Exception:
        pass


def downgrade() -> None:
    try:
        op.drop_constraint('uq_projects_user_name_version', 'projects', type_='unique')
    except Exception:
        pass
    try:
        op.create_unique_constraint(
            'uq_projects_name_version',
            'projects',
            ['project_name', 'version_name'],
        )
    except Exception:
        pass
