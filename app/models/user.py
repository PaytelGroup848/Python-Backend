from datetime import datetime
from typing import Optional

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.database import Base


class User(Base):

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        index=True,
    )

    name: Mapped[str] = mapped_column(
        String,
        nullable=False,
    )

    email: Mapped[Optional[str]] = mapped_column(
        String,
        unique=True,
        index=True,
    )

    password: Mapped[Optional[str]] = mapped_column(
        String,
    )

    role: Mapped[Optional[str]] = mapped_column(
        String,
        default="employee",
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=datetime.utcnow,
        nullable=False,
    )

    city: Mapped[Optional[str]] = mapped_column(
        String(100),
        nullable=True,
    )

    country: Mapped[Optional[str]] = mapped_column(
        String(10),
        nullable=True,
    )

    @property
    def full_name(self) -> str:
        return self.name or (self.email.split("@")[0].capitalize() if self.email else "")


# =========================
# PERMISSION MODELS
# =========================

class Permission(Base):
    __tablename__ = "permissions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[Optional[str]] = mapped_column(String, unique=True)


class RolePermission(Base):
    __tablename__ = "role_permissions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    role: Mapped[Optional[str]] = mapped_column(String)
    permission_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("permissions.id"))

    permission: Mapped[Optional[Permission]] = relationship(Permission)