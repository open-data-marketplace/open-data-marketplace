"""Account-owned saved Product identities."""

from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database.base import Base


class DataProductFavorite(Base):
    # Composite ownership prevents duplicate bookmarks and removes obsolete links on account/Product deletion.
    __tablename__ = "data_product_favorite"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    data_product_id: Mapped[int] = mapped_column(
        ForeignKey("data_product.id", ondelete="CASCADE"), primary_key=True
    )
