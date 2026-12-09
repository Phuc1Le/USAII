"""Store native messages for completed chat turns."""

from alembic import op
import sqlalchemy as sa


revision = "071829304152"
down_revision = "f60718293041"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "native_chat_turns",
        sa.Column(
            "id",
            sa.Integer(),
            primary_key=True,
        ),
        sa.Column(
            "session_id",
            sa.Integer(),
            sa.ForeignKey(
                "chat_sessions.id",
                ondelete="CASCADE",
            ),
            nullable=False,
        ),
        sa.Column(
            "request_id",
            sa.String(64),
            nullable=False,
        ),
        sa.Column(
            "messages_json",
            sa.Text(),
            nullable=False,
        ),
        sa.Column(
            "format_version",
            sa.Integer(),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.UniqueConstraint(
            "session_id",
            "request_id",
            name="uq_native_chat_turn_session_request",
        ),
    )

    op.create_index(
        "ix_native_chat_turns_session_id",
        "native_chat_turns",
        ["session_id"],
    )


def downgrade():
    op.drop_index(
        "ix_native_chat_turns_session_id",
        table_name="native_chat_turns",
    )
    op.drop_table("native_chat_turns")