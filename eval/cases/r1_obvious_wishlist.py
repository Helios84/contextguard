# server/polar/wishlist/service.py
from collections.abc import Sequence

from sqlalchemy import select

from polar.models import Wishlist, WishlistItem
from polar.postgres import AsyncReadSession


class WishlistService:
    async def list_items(
        self, session: AsyncReadSession, wishlist: Wishlist
    ) -> Sequence[WishlistItem]:
        statement = (
            select(WishlistItem)
            .where(WishlistItem.wishlist_id == wishlist.id)
            .order_by(WishlistItem.position)
        )
        result = await session.execute(statement)
        return result.scalars().all()


wishlist = WishlistService()
