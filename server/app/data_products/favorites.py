"""Account-owned Product bookmarks shared by Saved and Product detail."""

from typing import Annotated

from fastapi import APIRouter, Depends, Response
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert

from app.core.dependencies import DatabaseSession, get_current_user
from app.data_products.favorite_model import DataProductFavorite
from app.data_products.service import get_data_product_or_404
from app.users.model import User

router = APIRouter()
CurrentUser = Annotated[User, Depends(get_current_user)]


@router.get("/me/favorites/data-products", response_model=list[int])
def list_favorites(db: DatabaseSession, user: CurrentUser) -> list[int]:
    # The caller can only see their own bookmark IDs, never another visitor's collection.
    return list(
        db.scalars(
            select(DataProductFavorite.data_product_id)
            .where(DataProductFavorite.user_id == user.id)
            .order_by(DataProductFavorite.data_product_id)
        )
    )


@router.put("/me/favorites/data-products/{product_id}", status_code=204)
def save_favorite(product_id: int, db: DatabaseSession, user: CurrentUser) -> Response:
    # Authenticated catalogue visibility is the existing Product read policy; bookmarking grants no edit right.
    get_data_product_or_404(product_id, db)
    statement = insert(DataProductFavorite).values(
        user_id=user.id, data_product_id=product_id
    )
    db.execute(
        statement.on_conflict_do_nothing(
            index_elements=[
                DataProductFavorite.user_id,
                DataProductFavorite.data_product_id,
            ]
        )
    )
    db.commit()
    return Response(status_code=204)


@router.delete("/me/favorites/data-products/{product_id}", status_code=204)
def remove_favorite(
    product_id: int, db: DatabaseSession, user: CurrentUser
) -> Response:
    # Removal is idempotent even when a Product disappeared after the Saved page loaded.
    db.execute(
        delete(DataProductFavorite).where(
            DataProductFavorite.user_id == user.id,
            DataProductFavorite.data_product_id == product_id,
        )
    )
    db.commit()
    return Response(status_code=204)
