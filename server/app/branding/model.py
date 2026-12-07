"""One installation-wide profile and a registry of vetted raster assets."""

from datetime import datetime

from sqlalchemy import DateTime, Integer
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database.base import Base
from app.core.database.types import JSON, String


class BrandingProfile(Base):
    __tablename__ = "branding_profile"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    values: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_by: Mapped[int | None] = mapped_column(Integer)


class BrandingAsset(Base):
    __tablename__ = "branding_asset"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    activated_at: Mapped[datetime | None] = mapped_column(DateTime)
