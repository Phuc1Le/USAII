"""Keep the chosen planning window. Earlier projects have only step dates."""
from alembic import op
import sqlalchemy as sa

revision = "182930415263"
down_revision = "071829304152"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("projects", sa.Column("plan_start", sa.Date(), nullable=True))
    op.add_column("projects", sa.Column("complete_in", sa.Integer(), nullable=True))


def downgrade():
    op.drop_column("projects", "complete_in")
    op.drop_column("projects", "plan_start")
