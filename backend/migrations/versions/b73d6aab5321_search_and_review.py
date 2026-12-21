"""Searchable passages, original page counts and per-answer evaluation."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR

revision = "b73d6aab5321"
down_revision = "74b84ac2309b"


def upgrade():
    op.add_column("conversations", sa.Column("page_count", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("turns", sa.Column("trace", JSONB))
    op.add_column("turns", sa.Column("review", JSONB))
    passages = op.create_table(
        "passages",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("chat", sa.Uuid(), sa.ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("page", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("body", sa.String(), nullable=False),
        sa.Column("search", TSVECTOR, sa.Computed("to_tsvector('english'::regconfig, body)", persisted=True), nullable=False),
    )
    db = op.get_bind()
    db.execute(sa.text("""
        UPDATE conversations SET page_count = p.last_page FROM
        (SELECT chat, MAX(number) AS last_page FROM pages GROUP BY chat) p
        WHERE conversations.id = p.chat
    """))
    # Keep the original offsets so existing Pinecone IDs still resolve.
    for chat, page, body in db.execute(sa.text("SELECT chat, number, body FROM pages")):
        offset = 0
        rows = []
        while offset < len(body):
            end = min(offset + 1000, len(body))
            if end < len(body):
                split = body.rfind(" ", offset + 700, end)
                if split != -1:
                    end = split
            rows.append(dict(id=f"{chat.hex}-{page}-{offset}", chat=chat, page=page,
                             kind="text", body=body[offset:end].strip()))
            if end == len(body):
                break
            offset = end - 100
        if rows:
            db.execute(passages.insert(), rows)
    op.create_index("ix_passage_chat_page", "passages", ["chat", "page"])
    op.create_index("ix_passage_search", "passages", ["search"], postgresql_using="gin")


def downgrade():
    op.drop_table("passages")
    op.drop_column("turns", "review")
    op.drop_column("turns", "trace")
    op.drop_column("conversations", "page_count")
