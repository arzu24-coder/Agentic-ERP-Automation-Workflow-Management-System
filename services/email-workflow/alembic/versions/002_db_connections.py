"""002_db_connections

Revision ID: c3d4e5f6a7b8
Revises: bba8976d106d
Create Date: 2026-10-14 12:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'c3d4e5f6a7b8'
down_revision: Union[str, None] = 'bba8976d106d'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('db_connections',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('owner_email', sa.String(length=255), nullable=True),
    sa.Column('connection_name', sa.String(length=255), nullable=False),
    sa.Column('db_type', sa.String(length=50), nullable=False),
    sa.Column('host', sa.String(length=255), nullable=False),
    sa.Column('port', sa.Integer(), nullable=False),
    sa.Column('database', sa.String(length=255), nullable=False),
    sa.Column('username', sa.String(length=255), nullable=False),
    sa.Column('password_encrypted', sa.String(length=1024), nullable=False),
    sa.Column('ssl_mode', sa.String(length=50), nullable=True),
    sa.Column('options', sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('owner_email', 'connection_name', 'db_type', 'host', 'database', name='uq_db_connections_identity')
    )
    op.create_index(op.f('ix_db_connections_id'), 'db_connections', ['id'], unique=False)
    op.create_index(op.f('ix_db_connections_owner_email'), 'db_connections', ['owner_email'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_db_connections_owner_email'), table_name='db_connections')
    op.drop_index(op.f('ix_db_connections_id'), table_name='db_connections')
    op.drop_table('db_connections')
