from datetime import datetime

from sqlalchemy import (
    Column,
    ForeignKey,
    Integer,
    String,
    Boolean,
    DateTime,
    Text
)

from app.db.database import Base


class KnowledgeBase(Base):

    __tablename__ = "knowledge_bases"

    id = Column(
        Integer,
        primary_key=True,
        index=True
    )

    name = Column(
        String(255),
        nullable=False
    )

    code = Column(
        String(100),
        unique=True,
        nullable=False,
        index=True
    )

    description = Column(
        Text,
        nullable=True
    )

    is_active = Column(
        Boolean,
        default=True,
        nullable=False
    )

    owner_user_id = Column(
        Integer,
        ForeignKey("users.id", name="fk_kb_owner_user_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    scope = Column(
        String(32),
        default="user_upload",
        server_default="user_upload",
        nullable=False,
        index=True,
    )

    created_at = Column(
        DateTime,
        default=datetime.utcnow,
        nullable=False
    )

    updated_at = Column(
        DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False
    )