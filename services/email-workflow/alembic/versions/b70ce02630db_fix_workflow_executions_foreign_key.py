"""fix workflow executions foreign key

Revision ID: b70ce02630db
Revises: repair_execution_tables
Create Date: 2026-08-14 06:47:06.806837
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b70ce02630db'
down_revision: Union[str, None] = 'repair_execution_tables'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

def upgrade() -> None:
    op.drop_constraint(
        "workflow_executions_workflow_id_fkey",
        "workflow_executions",
        type_="foreignkey",
    )

    op.create_foreign_key(
        "workflow_executions_workflow_id_fkey",
        "workflow_executions",
        "phase3_workflows",
        ["workflow_id"],
        ["id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "workflow_executions_workflow_id_fkey",
        "workflow_executions",
        type_="foreignkey",
    )

    op.create_foreign_key(
        "workflow_executions_workflow_id_fkey",
        "workflow_executions",
        "workflows",
        ["workflow_id"],
        ["id"],
    )
