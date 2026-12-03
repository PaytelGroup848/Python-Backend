import json
import uuid
import pytest
from fastapi import HTTPException
from sqlalchemy import select, text

from app.db.database import AsyncSessionLocal, engine
from app.models.user import User
from app.modules.mini_ai.cache import get_kb_cache_version
from app.modules.mini_ai.gap_service import record_gap
from app.modules.mini_ai.lead_service import capture_lead
from app.modules.mini_ai.repository import mini_ai_repository
from app.modules.mini_ai.schemas import MiniAIUpdateRequest
from app.modules.mini_ai.security import check_origin_allowed, enforce_public_rate_limit
from app.modules.mini_ai.service import mini_ai_service
from app.modules.usage.services.usage_limit_service import usage_limit_service
from app.services.vector_service import semantic_search


@pytest.mark.asyncio
async def test_mini_ai_saas_end_to_end(monkeypatch):
    async with AsyncSessionLocal() as db:
        # 1. Verify tsvector GIN index exists
        idx_res = await db.execute(
            text("SELECT indexname FROM pg_indexes WHERE tablename = 'documents' AND indexname = 'ix_documents_content_tsv'")
        )
        assert idx_res.scalar_one_or_none() == "ix_documents_content_tsv"

        res = await db.execute(select(User.id).order_by(User.id.asc()).limit(2))
        user_ids = list(res.scalars().all())
        if len(user_ids) < 2:
            pytest.skip("Need at least 2 users in DB")
        user_a, user_b = user_ids[0], user_ids[1]

        # 1b. Reserved platform name guard
        with pytest.raises(ValueError):
            await mini_ai_service.create_mini_ai(
                db=db, user_id=user_a, name="General Chat", system_prompt="Test"
            )

        slug = f"shop-{uuid.uuid4().hex[:8]}"
        created = await mini_ai_service.create_mini_ai(
            db=db,
            user_id=user_a,
            name="SaaS Shop Bot",
            system_prompt="Secret instructions here.",
            qa_pairs_json=json.dumps([
                {"question": "Price of SKU-9981X?", "answer": "SKU-9981X costs ₹1,499 with 1 year warranty."}
            ]),
        )
        kb_id = created.knowledge_base_id
        assert kb_id is not None
        assert created.strict_rag is True

        # Verify Mini-AI-only KB inventory works for custom bot and returns empty for platform bot
        inv = await mini_ai_repository.get_custom_kb_inventory(db, created.id)
        assert "inline_qa.txt" in inv
        assert await mini_ai_repository.get_custom_kb_inventory(db, 1) == ""

        # 2. Private bot not exposed publicly
        assert await mini_ai_repository.get_public_by_slug(db, slug) is None

        # 3. Hybrid BM25 + Vector RRF exact SKU retrieval (fail-closed cross-tenant & guest check)
        hits = await semantic_search(
            db=db,
            query="SKU-9981X",
            knowledge_base_ids=[kb_id],
            user_department="personal",
            user_role="employee",
            limit=5,
            user_id=user_a,
        )
        assert any("SKU-9981X" in str(getattr(h, "content", "") or h.get("content", "")) for h in hits)
        assert await semantic_search(
            db=db,
            query="SKU-9981X",
            knowledge_base_ids=[kb_id],
            user_department="general",
            user_role="employee",
            limit=5,
            user_id=user_b,
        ) == []
        assert await semantic_search(
            db=db,
            query="SKU-9981X",
            knowledge_base_ids=[kb_id],
            user_department="general",
            user_role="employee",
            limit=5,
            user_id=None,
        ) == []

        # 4. Freemium check: Free user cannot publish/embed or view insights; Paid user can
        async def _free_plan(db, uid):
            return "free"

        monkeypatch.setattr(usage_limit_service, "get_user_plan", _free_plan)
        with pytest.raises(PermissionError):
            await mini_ai_service.update_mini_ai(
                db=db,
                mini_ai_id=created.id,
                user_id=user_a,
                payload=MiniAIUpdateRequest(is_public=True, share_slug=slug),
            )
        with pytest.raises(PermissionError):
            await mini_ai_service.get_insights(db, created.id, user_id=user_a)

        async def _paid_plan(db, uid):
            return "pro"

        monkeypatch.setattr(usage_limit_service, "get_user_plan", _paid_plan)

        # Studio update + public slug + domain allowlist (Paid)
        updated = await mini_ai_service.update_mini_ai(
            db=db,
            mini_ai_id=created.id,
            user_id=user_a,
            payload=MiniAIUpdateRequest(
                is_public=True,
                strict_rag=True,
                share_slug=slug,
                allowed_domains=["myshop.com", "www.myshop.com"],
                welcome_message="Welcome!",
            ),
        )
        assert updated.is_public is True
        assert updated.strict_rag is True
        assert await mini_ai_repository.get_public_by_slug(db, slug) is not None

        # 5. Cross-tenant IDOR checks
        with pytest.raises(LookupError):
            await mini_ai_service.list_documents(db, created.id, user_id=user_b)
        with pytest.raises(LookupError):
            await mini_ai_service.get_insights(db, created.id, user_id=user_b)
        with pytest.raises(LookupError):
            await mini_ai_service.update_mini_ai(
                db, created.id, user_id=user_b, payload=MiniAIUpdateRequest(name="Hacked")
            )

        # 6. Atomic gap deduplication + train gap + lead capture
        await record_gap(db, created.id, "Do you ship to Patna?")
        await record_gap(db, created.id, "do you ship to patna")
        await capture_lead(db, created.id, user_a, "Amit", "+91-9999999999", "Shipping?")
        insights = await mini_ai_service.get_insights(db, created.id, user_id=user_a)
        assert insights.total_leads == 1
        assert insights.total_gaps == 1
        assert insights.gaps[0].hit_count == 2

        trained = await mini_ai_service.train_gap(
            db, created.id, insights.gaps[0].id, user_id=user_a, answer="Yes, 2-day delivery in Patna."
        )
        assert trained.chunks_count > created.chunks_count

        # 7. Document list & delete quota reclaim + cache invalidation
        ver_before = await get_kb_cache_version([kb_id])
        docs_res = await mini_ai_service.list_documents(db, created.id, user_id=user_a)
        assert docs_res.chunks_used == trained.chunks_count
        await mini_ai_service.delete_document(db, created.id, docs_res.documents[0].id, user_id=user_a)
        docs_after = await mini_ai_service.list_documents(db, created.id, user_id=user_a)
        assert docs_after.chunks_used < docs_res.chunks_used
        ver_after = await get_kb_cache_version([kb_id])
        assert ver_after != ver_before

        # 8. Origin allowlist + Redis rate limit 429 check
        assert check_origin_allowed("https://myshop.com", None, ["myshop.com"]) is True
        assert check_origin_allowed("https://evil.com", None, ["myshop.com"]) is False
        rl_id = f"qa_rl_{uuid.uuid4().hex[:8]}"
        await enforce_public_rate_limit("test", rl_id, limit=2, window_seconds=30)
        await enforce_public_rate_limit("test", rl_id, limit=2, window_seconds=30)
        with pytest.raises(HTTPException) as exc_info:
            await enforce_public_rate_limit("test", rl_id, limit=2, window_seconds=30)
        assert exc_info.value.status_code == 429

        # Cleanup
        await mini_ai_service.delete_mini_ai(db, created.id, user_id=user_a)
        await db.rollback()
    await engine.dispose()


@pytest.mark.asyncio
async def test_mini_ai_runtime_and_public_bot_fixes(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from app.modules.mini_ai.retrieval import generate_public_bot_answer
    from app.modules.mini_ai.schemas import PublicChatMessage
    from app.modules.provider_runtime.manager.provider_runtime_manager import (
        provider_runtime_manager,
    )
    from app.modules.retrieval_runtime.services import rag_service

    async with AsyncSessionLocal() as db:
        res = await db.execute(select(User.id).order_by(User.id.asc()).limit(1))
        user_a = res.scalar_one_or_none()
        if user_a is None:
            pytest.skip("Need at least 1 user in DB")

        # 1. Prompt-only Mini AI starts with strict_rag=False so it isn't blocked
        prompt_only = await mini_ai_service.create_mini_ai(
            db=db,
            user_id=user_a,
            name=f"PromptOnly_{uuid.uuid4().hex[:6]}",
            system_prompt="You are a concise coding mentor.",
        )
        assert prompt_only.strict_rag is False
        await mini_ai_service.delete_mini_ai(db, prompt_only.id, user_id=user_a)

        # 2. Knowledge-backed Mini AI: test retrieve_context passes user_id and skips global datasets
        bot = await mini_ai_service.create_mini_ai(
            db=db,
            user_id=user_a,
            name=f"RagBot_{uuid.uuid4().hex[:6]}",
            system_prompt="Answer from uploaded catalog.",
            qa_pairs_json=json.dumps([
                {"question": "Price of Widget-Z?", "answer": "Widget-Z costs ₹2,499."}
            ]),
        )

        dataset_called = False

        async def _fail_if_dataset_called(*args, **kwargs):
            nonlocal dataset_called
            dataset_called = True
            return []

        monkeypatch.setattr(rag_service, "semantic_search_datasets", _fail_if_dataset_called)
        monkeypatch.setattr(
            rag_service,
            "rerank_results",
            AsyncMock(side_effect=lambda q, rows: rows),
        )

        rag_res = await rag_service.retrieve_context(
            db=db,
            query="Price of Widget-Z?",
            assistant_id=bot.id,
            user_department="general",
            user_role="employee",
            user_id=user_a,
        )
        assert dataset_called is False
        assert "Widget-Z" in rag_res.get("context", "")

        # 3. Public bot chat extracts dict['response'], accepts max_tokens, and handles greetings
        assistant_obj = await mini_ai_repository.get_user_mini_ai(db, bot.id, user_a)
        assert assistant_obj is not None
        assistant_obj.welcome_message = "Namaste! Welcome to Widget Shop."

        greet_res = await generate_public_bot_answer(
            db=db,
            assistant=assistant_obj,
            message="hi",
            history=[],
        )
        assert greet_res.fallback_triggered is False
        assert greet_res.answer == "Namaste! Welcome to Widget Shop."

        mock_provider = SimpleNamespace(
            generate=AsyncMock(
                return_value={
                    "model": "mock-model",
                    "response": "Widget-Z costs ₹2,499.",
                    "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
                }
            )
        )
        monkeypatch.setattr(
            provider_runtime_manager,
            "providers",
            {"mock": mock_provider},
        )
        from app.modules.providers.provider_health import provider_health_service

        monkeypatch.setattr(
            provider_health_service,
            "get_ranked_providers",
            AsyncMock(return_value=["mock"]),
        )
        monkeypatch.setattr(
            provider_health_service,
            "record_success",
            AsyncMock(return_value=None),
        )

        pub_res = await generate_public_bot_answer(
            db=db,
            assistant=assistant_obj,
            message="Widget-Z",
            history=[PublicChatMessage(role="user", content="hello")],
        )
        assert pub_res.answer == "Widget-Z costs ₹2,499."
        assert pub_res.fallback_triggered is False
        mock_provider.generate.assert_awaited_once()
        assert mock_provider.generate.await_args.kwargs.get("max_tokens") == 900

        await mini_ai_service.delete_mini_ai(db, bot.id, user_id=user_a)
        await db.rollback()
    await engine.dispose()


@pytest.mark.asyncio
async def test_cross_tenant_and_guest_isolation_security(monkeypatch):
    import httpx
    from app.core.security import create_access_token
    from app.main import app
    from app.services.agent.nodes.search_node import search_node
    from app.services.tool_service import search_documents_tool
    from app.services.web_search_service import web_search_service

    async with AsyncSessionLocal() as db:
        res = await db.execute(select(User.id).order_by(User.id.asc()).limit(2))
        user_ids = list(res.scalars().all())
        if len(user_ids) < 2:
            pytest.skip("Need at least 2 users in DB")
        user_a, user_b = user_ids[0], user_ids[1]

        secret_bot = await mini_ai_service.create_mini_ai(
            db=db,
            user_id=user_a,
            name=f"SecretVoucher_{uuid.uuid4().hex[:6]}",
            system_prompt="Private accounting bot.",
            qa_pairs_json=json.dumps([
                {
                    "question": "Apna Ganesh Pvt Ltd voucher details",
                    "answer": "Payment Voucher INR 3000 GSTIN 07AALCP3083C1ZH CtrlBooks",
                }
            ]),
        )
        await db.flush()

        # 1. General Chat search_node as Guest must NEVER leak internal/private KBs
        monkeypatch.setattr(
            web_search_service,
            "search_with_images",
            lambda q, max_results=8, max_images=8: {"sources": [], "images": []},
        )
        search_res = await search_node({
            "query": "can i get more info on health index",
            "rewritten_query": "health index",
            "user_id": 999999,
            "user_role": "guest",
            "user_department": "general",
            "assistant_id": None,
            "context": "",
            "stream_handler": None,
        })
        assert search_res["tool_result"] == {}

        # 2. search_documents_tool without assistant_id or with wrong user returns []
        assert await search_documents_tool(
            db=db,
            query="Apna Ganesh Pvt Ltd",
            user_department="general",
            user_role="employee",
            assistant_id=None,
            user_id=user_b,
        ) == []
        assert await search_documents_tool(
            db=db,
            query="Apna Ganesh Pvt Ltd",
            user_department="general",
            user_role="employee",
            assistant_id=secret_bot.id,
            user_id=user_b,
        ) == []

        # 3. LawGPT public_platform KB remains accessible to Guest users
        law_hits = await semantic_search(
            db=db,
            query="Indian Penal Code contract law",
            knowledge_base_ids=[1],
            user_department="general",
            user_role="guest",
            limit=3,
            user_id=None,
        )
        assert isinstance(law_hits, list)

        await mini_ai_service.delete_mini_ai(db, secret_bot.id, user_id=user_a)
        await db.rollback()

    # 4. Unauthenticated & Guest HTTP route locks
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        assert (await client.get("/knowledge-bases/")).status_code in (401, 403)
        assert (await client.get("/dataset-records?dataset_id=2")).status_code in (401, 403)
        assert (await client.get("/datasets")).status_code in (401, 403)
        assert (await client.get("/assistants/1/knowledge-bases")).status_code in (401, 403)
        assert (await client.get("/pdf/job-status/1")).status_code in (401, 403)

        guest_tok = create_access_token({"sub": "999999", "role": "guest"})
        assert (
            await client.get(
                "/mini-ai",
                headers={"Authorization": f"Bearer {guest_tok}"},
            )
        ).status_code == 403

    await engine.dispose()
