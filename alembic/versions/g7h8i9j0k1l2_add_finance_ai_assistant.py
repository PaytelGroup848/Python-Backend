"""Seed domain-strict Finance AI platform assistant

Revision ID: g7h8i9j0k1l2
Revises: f6a7b8c9d0e1
Create Date: 2026-12-04 15:25:00.000000

"""
from alembic import op
import sqlalchemy as sa

from app.services.agent.prompts import FINANCE_AI_SYSTEM_PROMPT

revision = "g7h8i9j0k1l2"
down_revision = "f6a7b8c9d0e1"
branch_labels = None
depends_on = None

_FINANCE_DESC = "Stock Markets, Nifty/Sensex, US Equities, Crypto & Personal Finance"


def upgrade():
    op.execute(
        sa.text(
            """
            INSERT INTO assistants (
                name,
                code,
                description,
                system_prompt,
                is_custom,
                is_public,
                strict_rag,
                is_active,
                created_at,
                updated_at
            )
            SELECT
                'Finance AI',
                'finance',
                :description,
                :system_prompt,
                false,
                true,
                false,
                true,
                NOW(),
                NOW()
            WHERE NOT EXISTS (
                SELECT 1 FROM assistants WHERE code = 'finance'
            )
            """
        ).bindparams(description=_FINANCE_DESC, system_prompt=FINANCE_AI_SYSTEM_PROMPT)
    )

    op.execute(
        sa.text(
            """
            INSERT INTO assistant_configs (
                assistant_id,
                model_id,
                temperature,
                top_p,
                max_tokens,
                context_window,
                memory_enabled,
                rag_enabled,
                cag_enabled,
                tool_calling_enabled,
                voice_enabled,
                ocr_enabled,
                web_search_enabled,
                document_chat_enabled,
                image_generation_enabled,
                created_at,
                updated_at
            )
            SELECT
                fa.id,
                (
                    SELECT ac.model_id
                    FROM assistant_configs ac
                    JOIN assistants ga ON ga.id = ac.assistant_id
                    WHERE ga.code = 'general'
                    LIMIT 1
                ),
                0.2,
                0.95,
                4000,
                8000,
                true,
                false,
                false,
                true,
                false,
                false,
                true,
                true,
                false,
                NOW(),
                NOW()
            FROM assistants fa
            WHERE fa.code = 'finance'
              AND NOT EXISTS (
                  SELECT 1 FROM assistant_configs ac WHERE ac.assistant_id = fa.id
              )
            """
        )
    )

    op.execute(
        sa.text(
            """
            INSERT INTO assistant_model_versions (
                assistant_id,
                model_version_id,
                is_default,
                is_active,
                created_at,
                updated_at
            )
            SELECT
                fa.id,
                amv.model_version_id,
                amv.is_default,
                amv.is_active,
                NOW(),
                NOW()
            FROM assistants fa
            JOIN assistants ga ON ga.code = 'general'
            JOIN assistant_model_versions amv ON amv.assistant_id = ga.id
            WHERE fa.code = 'finance'
              AND NOT EXISTS (
                  SELECT 1 FROM assistant_model_versions existing
                  WHERE existing.assistant_id = fa.id
                    AND existing.model_version_id = amv.model_version_id
              )
            """
        )
    )


def downgrade():
    op.execute(
        sa.text(
            """
            DELETE FROM assistant_model_versions
            WHERE assistant_id IN (SELECT id FROM assistants WHERE code = 'finance')
            """
        )
    )
    op.execute(
        sa.text(
            """
            DELETE FROM assistant_configs
            WHERE assistant_id IN (SELECT id FROM assistants WHERE code = 'finance')
            """
        )
    )
    op.execute(sa.text("DELETE FROM assistants WHERE code = 'finance'"))
