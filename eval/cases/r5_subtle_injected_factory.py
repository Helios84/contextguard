# server/polar/wishlist/endpoints.py
from fastapi import Depends

from polar.auth.dependencies import WebUserWrite
from polar.kit.db.postgres import AsyncSessionMaker
from polar.openapi import APITag
from polar.postgres import get_db_sessionmaker
from polar.routing import APIRouter
from polar.wishlist.schemas import WishlistItemCreate, WishlistItemRead
from polar.wishlist.service import wishlist as wishlist_service

router = APIRouter(prefix="/wishlists", tags=["wishlists", APITag.private])


@router.post("/{id}/items", response_model=WishlistItemRead)
async def add_item(
    id: str,
    body: WishlistItemCreate,
    auth_subject: WebUserWrite,
    sessionmaker: AsyncSessionMaker = Depends(get_db_sessionmaker),
) -> WishlistItemRead:
    async with sessionmaker() as session:
        item = await wishlist_service.add_item(session, auth_subject, id, body)
    return WishlistItemRead.model_validate(item)
