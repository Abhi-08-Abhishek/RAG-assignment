"""Durable processing and versioned evidence. Preserve the existing document namespace."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "dd8e27b4c631"
down_revision = "b73d6aab5321"
branch_labels = depends_on = None


def upgrade():
    op.add_column("conversations", sa.Column("active_version", sa.Uuid()))
    op.add_column("conversations", sa.Column("checksum", sa.String()))
    op.add_column("conversations", sa.Column("upload_key", sa.Uuid()))
    op.add_column("conversations", sa.Column("deleted", sa.Boolean(), nullable=False, server_default="false"))
    op.create_index("uq_upload_key", "conversations", ["owner", "upload_key"], unique=True)
    op.add_column("passages", sa.Column("version", sa.Uuid()))
    op.add_column("passages", sa.Column("provenance", JSONB()))
    op.create_table("document_versions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("chat", sa.Uuid(), sa.ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("parser", sa.String(), nullable=False),
        sa.Column("embedding", sa.String()),
        sa.Column("page_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("image_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("chunks", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("indexed", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("published", sa.DateTime(timezone=True)),
        sa.Column("created", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()))
    op.create_index("ix_document_versions_chat", "document_versions", ["chat"])
    op.create_table("ingestion_jobs",
        sa.Column("chat", sa.Uuid(), sa.ForeignKey("conversations.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("id", sa.Uuid(), unique=True, nullable=False),
        sa.Column("version", sa.Uuid(), nullable=False),
        sa.Column("operation", sa.String(), nullable=False),
        sa.Column("page", sa.Integer()),
        sa.Column("stage", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("completed", sa.Integer(), nullable=False),
        sa.Column("total", sa.Integer(), nullable=False),
        sa.Column("error", sa.String()),
        sa.Column("due", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("lease", sa.Uuid()),
        sa.Column("created", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("upload", sa.LargeBinary()))
    op.create_index("ix_jobs_due", "ingestion_jobs", ["status", "due"])
    op.execute("""
        INSERT INTO document_versions (id,chat,parser,page_count,image_count,chunks,indexed,published)
        SELECT id,id,'legacy',page_count,image_count,
            (SELECT count(*) FROM passages WHERE chat=conversations.id),index_state='ready',now()
        FROM conversations
    """)
    op.execute("UPDATE conversations SET active_version=id, index_state=CASE WHEN index_state='indexing' THEN 'failed' ELSE index_state END")
    op.execute("UPDATE passages SET version=chat")
    op.create_index("ix_passages_version", "passages", ["version"])


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS(SELECT 1 FROM document_versions WHERE parser <> 'legacy') OR EXISTS(SELECT 1 FROM ingestion_jobs)")):
        raise RuntimeError("Use version rollback. Downgrade would mix different versions of evidence.")
    op.drop_table("ingestion_jobs")
    op.drop_table("document_versions")
    op.drop_column("passages","provenance")
    op.drop_column("passages","version")
    for name in ("deleted","upload_key","checksum","active_version"):
        op.drop_column("conversations", name)
