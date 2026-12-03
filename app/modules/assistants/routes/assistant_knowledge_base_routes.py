from fastapi import APIRouter
from fastapi import Depends
from fastapi import HTTPException
from fastapi import status

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import require_role, verify_token
from app.db.database import get_db

from app.modules.assistants.repositories.assistant_repository import (
    assistant_repository,
)
from app.modules.assistants.schemas.assistant_knowledge_base_schema import (
    AssistantKnowledgeBaseCreate,
    AssistantKnowledgeBaseResponse
)

from app.modules.assistants.services.assistant_knowledge_base_service import (
    assistant_knowledge_base_service
)

router = APIRouter(
    prefix="/assistants",
    tags=["Assistant Knowledge Bases"]
)


@router.post(
    "/{assistant_id}/knowledge-bases",
    response_model=AssistantKnowledgeBaseResponse,
    status_code=status.HTTP_201_CREATED
)
async def create_mapping(

    assistant_id: int,

    payload: AssistantKnowledgeBaseCreate,

    db: AsyncSession = Depends(
        get_db
    ),
    user=Depends(require_role("admin")),
):

    try:

        mapping = await (
            assistant_knowledge_base_service
            .create_mapping(
                db=db,
                assistant_id=assistant_id,
                knowledge_base_id=
                payload.knowledge_base_id
            )
        )

        await db.commit()

        return mapping

    except ValueError as e:

        raise HTTPException(
            status_code=400,
            detail=str(e)
        )


@router.get(
    "/{assistant_id}/knowledge-bases",
    response_model=list[
        AssistantKnowledgeBaseResponse
    ]
)
async def list_assistant_knowledge_bases(

    assistant_id: int,

    db: AsyncSession = Depends(
        get_db
    ),
    user=Depends(verify_token),
):

    assistant = await assistant_repository.get_by_id(db, assistant_id)
    if not assistant:
        raise HTTPException(status_code=404, detail="Assistant not found")
    if (
        user.get("role") != "admin"
        and assistant.owner_user_id is not None
        and int(assistant.owner_user_id) != int(user["user_id"])
    ):
        raise HTTPException(status_code=403, detail="Access denied to this assistant's knowledge bases")

    return await (
        assistant_knowledge_base_service
        .list_assistant_knowledge_bases(
            db=db,
            assistant_id=assistant_id
        )
    )