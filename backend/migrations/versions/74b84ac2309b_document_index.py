"""Track ingestion of document vectors and local images."""
from alembic import op
import sqlalchemy as sa

revision = "74b84ac2309b"
down_revision = "1f460109c435"


def upgrade():
    op.add_column("conversations", sa.Column("index_state", sa.String(), nullable=False, server_default="local"))
    for name in ("chunk_count", "image_count"):
        op.add_column("conversations", sa.Column(name, sa.Integer(), nullable=False, server_default="0"))


def downgrade():
    for name in ("image_count", "chunk_count", "index_state"):
        op.drop_column("conversations", name)
