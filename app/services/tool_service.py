import logging
from sqlalchemy import select, func
from app.core.config import settings
from app.models.document_job import DocumentJob
from app.models.document import Document
from app.models.knowledge_base import KnowledgeBase
from app.models.assistant import Assistant
from app.models.assistant_knowledge_base import AssistantKnowledgeBase
from app.services.vector_service import semantic_search

logger = logging.getLogger("tool_service")


async def get_system_stats(db):
    try:
        # Check if db is async session
        if hasattr(db, "execute"):
            total_jobs = (await db.execute(select(func.count(DocumentJob.id)))).scalar() or 0
            completed_jobs = (await db.execute(select(func.count(DocumentJob.id)).filter(DocumentJob.status == "completed"))).scalar() or 0
            failed_jobs = (await db.execute(select(func.count(DocumentJob.id)).filter(DocumentJob.status == "failed"))).scalar() or 0
            total_docs = (await db.execute(select(func.count(Document.id)))).scalar() or 0
        else:
            total_jobs = db.query(DocumentJob).count()
            completed_jobs = db.query(DocumentJob).filter(DocumentJob.status == "completed").count()
            failed_jobs = db.query(DocumentJob).filter(DocumentJob.status == "failed").count()
            total_docs = db.query(Document).count()

        return {
            "total_jobs": total_jobs,
            "completed_jobs": completed_jobs,
            "failed_jobs": failed_jobs,
            "total_documents": total_docs
        }
    except Exception as e:
        logger.warning(f"get_system_stats error: {e}")
        return {
            "total_jobs": 0,
            "completed_jobs": 0,
            "failed_jobs": 0,
            "total_documents": 0
        }


async def search_documents_tool(
    db,
    query: str,
    user_department: str,
    user_role: str,
    assistant_id: int | None = None,
    user_id: int | None = None,
    knowledge_base_ids: list[int] | None = None,
):
    """Searches strictly scoped knowledge bases with ownership verification and relevance cutoff."""
    try:
        scoped_kb_ids: list[int] = list(knowledge_base_ids or [])

        if not scoped_kb_ids and assistant_id is not None:
            asst_res = await db.execute(
                select(Assistant.owner_user_id, Assistant.is_custom).where(
                    Assistant.id == int(assistant_id)
                )
            )
            asst_row = asst_res.first()
            if asst_row is None:
                return []
            owner_id, is_custom = asst_row
            if is_custom and owner_id is not None and (user_id is None or int(owner_id) != int(user_id)):
                return []

            kb_res = await db.execute(
                select(AssistantKnowledgeBase.knowledge_base_id)
                .join(KnowledgeBase, KnowledgeBase.id == AssistantKnowledgeBase.knowledge_base_id)
                .where(
                    AssistantKnowledgeBase.assistant_id == int(assistant_id),
                    AssistantKnowledgeBase.is_active.is_(True),
                    KnowledgeBase.is_active.is_(True),
                )
            )
            scoped_kb_ids = [row[0] for row in kb_res.fetchall()]

        if not scoped_kb_ids:
            return []

        results = await semantic_search(
            db=db,
            query=query,
            knowledge_base_ids=scoped_kb_ids,
            user_department=user_department,
            user_role=user_role,
            limit=5,
            user_id=user_id,
        )

        threshold = float(getattr(settings, "RAG_SIMILARITY_THRESHOLD", 0.72))
        formatted = []
        for r in results:
            distance = r.get("distance", 1.0) if isinstance(r, dict) else getattr(r, "distance", 1.0)
            if distance is not None and float(distance) > threshold:
                continue
            content = r.get("content", "") if isinstance(r, dict) else (getattr(r, "content", "") or "")
            source_file = r.get("source_file") if isinstance(r, dict) else getattr(r, "source_file", None)
            page_number = r.get("page_number") if isinstance(r, dict) else getattr(r, "page_number", None)
            if content:
                formatted.append({
                    "content": content[:300],
                    "source_file": source_file,
                    "page_number": page_number,
                })

        return formatted
    except Exception as e:
        logger.warning(f"search_documents_tool error: {e}")
        return []