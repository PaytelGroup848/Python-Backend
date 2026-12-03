from fastapi import APIRouter
from fastapi import Depends
from fastapi import UploadFile
from fastapi import File
from fastapi import HTTPException
from fastapi import status

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import verify_token
from app.db.database import get_db

from app.modules.knowledge_bases.services.knowledge_base_service import (
    knowledge_base_service,
)
from app.modules.knowledge_bases.services.knowledge_base_upload_service import (
    knowledge_base_upload_service
)

from app.modules.knowledge_bases.schemas.knowledge_base_document_schema import (
    KnowledgeBaseDocumentResponse
)

from app.modules.knowledge_bases.services.knowledge_base_document_service import (
    knowledge_base_document_service
)

router = APIRouter(
    prefix="/knowledge-bases",
    tags=["Knowledge Base Documents"]
)


async def _assert_kb_access(
    db: AsyncSession,
    knowledge_base_id: int,
    user: dict,
    write: bool = False,
):
    kb = await knowledge_base_service.get_knowledge_base(db, knowledge_base_id)
    if not kb:
        raise HTTPException(status_code=404, detail="Knowledge base not found")
    if user.get("role") == "admin":
        return kb
    owner_id = getattr(kb, "owner_user_id", None)
    if write:
        if owner_id is None or int(owner_id) != int(user["user_id"]):
            raise HTTPException(status_code=403, detail="Access denied to modify this knowledge base")
    else:
        is_public_kb = getattr(kb, "scope", None) == "public_platform"
        if not is_public_kb and (owner_id is None or int(owner_id) != int(user["user_id"])):
            raise HTTPException(status_code=403, detail="Access denied to this knowledge base")
    return kb


@router.post(
    "/{knowledge_base_id}/documents",
    status_code=status.HTTP_201_CREATED
)
async def upload_document(

    knowledge_base_id: int,

    file: UploadFile = File(...),

    db: AsyncSession = Depends(
        get_db
    ),
    user=Depends(verify_token),
):

    await _assert_kb_access(db, knowledge_base_id, user, write=True)

    try:

        return await (
            knowledge_base_upload_service
            .upload_document(
                db=db,
                knowledge_base_id=knowledge_base_id,
                file=file,
                uploaded_by=int(user["user_id"]),
            )
        )

    except ValueError as e:

        raise HTTPException(
            status_code=400,
            detail=str(e)
        )
    
@router.get(
    "/{knowledge_base_id}/documents",
    response_model=list[
        KnowledgeBaseDocumentResponse
    ]
)
async def list_documents(

    knowledge_base_id: int,

    db: AsyncSession = Depends(
        get_db
    ),
    user=Depends(verify_token),
):

    await _assert_kb_access(db, knowledge_base_id, user, write=False)

    return await (
        knowledge_base_document_service
        .list_documents(
            db=db,
            knowledge_base_id=
            knowledge_base_id
        )
    )

@router.get(
    "/documents/{document_id}",
    response_model=
    KnowledgeBaseDocumentResponse
)
async def get_document(

    document_id: int,

    db: AsyncSession = Depends(
        get_db
    ),
    user=Depends(verify_token),
):

    document = await (
        knowledge_base_document_service
        .get_document(
            db=db,
            document_id=document_id
        )
    )

    if not document:

        raise HTTPException(
            status_code=404,
            detail="Document not found"
        )

    await _assert_kb_access(db, document.knowledge_base_id, user, write=False)

    return document