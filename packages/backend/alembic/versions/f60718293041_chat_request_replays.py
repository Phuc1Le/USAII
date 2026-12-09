"""Remember chat submissions so network retries cannot duplicate execution."""
from alembic import op
import sqlalchemy as sa

revision = 'f60718293041'
down_revision = 'e5f607182930'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('chat_requests',
        sa.Column('session_id', sa.Integer(), sa.ForeignKey('chat_sessions.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('request_id', sa.String(64), primary_key=True),
        sa.Column('content', sa.Text(), nullable=False),
        sa.Column('response', sa.Text(), nullable=True))


def downgrade():
    op.drop_table('chat_requests')
