"""Add discover_stories table for persistent multi-source news clusters

Revision ID: f6a7b8c9d0e1
Revises: e5f6a7b8c9d0
Create Date: 2026-12-03 11:15:00.000000

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "f6a7b8c9d0e1"
down_revision = "e5f6a7b8c9d0"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "discover_stories",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("slug", sa.String(length=40), nullable=False),
        sa.Column("topic", sa.String(length=40), nullable=False),
        sa.Column("region", sa.String(length=16), server_default=sa.text("'IN'"), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("summary", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column("canonical_url", sa.String(length=1024), nullable=False),
        sa.Column("image_url", sa.String(length=1024), nullable=True),
        sa.Column("primary_publisher", sa.String(length=80), server_default=sa.text("''"), nullable=False),
        sa.Column("source_count", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column(
            "sources_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "summary_paragraphs_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("provider", sa.String(length=32), server_default=sa.text("'rss'"), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_discover_stories_id", "discover_stories", ["id"])
    op.create_index("ix_discover_stories_slug", "discover_stories", ["slug"], unique=True)
    op.create_index("ix_discover_stories_topic", "discover_stories", ["topic"])
    op.create_index("ix_discover_stories_published_at", "discover_stories", ["published_at"])
    op.create_index("ix_discover_stories_topic_published", "discover_stories", ["topic", "published_at"])


def downgrade():
    op.drop_index("ix_discover_stories_topic_published", table_name="discover_stories")
    op.drop_index("ix_discover_stories_published_at", table_name="discover_stories")
    op.drop_index("ix_discover_stories_topic", table_name="discover_stories")
    op.drop_index("ix_discover_stories_slug", table_name="discover_stories")
    op.drop_index("ix_discover_stories_id", table_name="discover_stories")
    op.drop_table("discover_stories")
