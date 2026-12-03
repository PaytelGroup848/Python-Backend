"""Add knowledge base ownership, isolation scope, and uploader tracking

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-12-02 16:50:00.000000

"""
from alembic import op
import sqlalchemy as sa

revision = "e5f6a7b8c9d0"
down_revision = "d4e5f6a7b8c9"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "knowledge_bases",
        sa.Column("owner_user_id", sa.Integer(), nullable=True),
    )
    op.add_column(
        "knowledge_bases",
        sa.Column(
            "scope",
            sa.String(length=32),
            nullable=False,
            server_default=sa.text("'user_upload'"),
        ),
    )
    op.create_foreign_key(
        "fk_kb_owner_user_id",
        "knowledge_bases",
        "users",
        ["owner_user_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_knowledge_bases_owner_user_id", "knowledge_bases", ["owner_user_id"])
    op.create_index("ix_knowledge_bases_scope", "knowledge_bases", ["scope"])

    op.add_column(
        "knowledge_base_documents",
        sa.Column("uploaded_by", sa.Integer(), nullable=True),
    )
    op.create_index("ix_knowledge_base_documents_uploaded_by", "knowledge_base_documents", ["uploaded_by"])

    # Backfill custom Mini AI knowledge bases -> owner_user_id + mini_ai_private
    op.execute(
        """
        UPDATE knowledge_bases kb
        SET owner_user_id = a.owner_user_id,
            scope = 'mini_ai_private'
        FROM assistant_knowledge_bases akb
        JOIN assistants a ON a.id = akb.assistant_id
        WHERE akb.knowledge_base_id = kb.id
          AND a.is_custom IS TRUE
        """
    )

    # Backfill platform assistant knowledge bases (e.g. LEGAL_KB for LawGPT) -> public_platform
    op.execute(
        """
        UPDATE knowledge_bases kb
        SET scope = 'public_platform',
            owner_user_id = NULL
        WHERE kb.code = 'LEGAL_KB'
           OR EXISTS (
               SELECT 1
               FROM assistant_knowledge_bases akb
               JOIN assistants a ON a.id = akb.assistant_id
               WHERE akb.knowledge_base_id = kb.id
                 AND a.is_custom IS FALSE
                 AND a.owner_user_id IS NULL
           )
        """
    )

    # Backfill uploaded_by on existing knowledge_base_documents from chunks or KB owner
    op.execute(
        """
        UPDATE knowledge_base_documents kbd
        SET uploaded_by = COALESCE(
            (
                SELECT MAX(d.uploaded_by)
                FROM documents d
                WHERE d.knowledge_base_document_id = kbd.id
                  AND d.uploaded_by IS NOT NULL
                  AND d.uploaded_by > 0
            ),
            (
                SELECT kb.owner_user_id
                FROM knowledge_bases kb
                WHERE kb.id = kbd.knowledge_base_id
            )
        )
        WHERE kbd.uploaded_by IS NULL
        """
    )


def downgrade():
    op.drop_index("ix_knowledge_base_documents_uploaded_by", table_name="knowledge_base_documents")
    op.drop_column("knowledge_base_documents", "uploaded_by")

    op.drop_index("ix_knowledge_bases_scope", table_name="knowledge_bases")
    op.drop_index("ix_knowledge_bases_owner_user_id", table_name="knowledge_bases")
    op.drop_constraint("fk_kb_owner_user_id", "knowledge_bases", type_="foreignkey")
    op.drop_column("knowledge_bases", "scope")
    op.drop_column("knowledge_bases", "owner_user_id")
