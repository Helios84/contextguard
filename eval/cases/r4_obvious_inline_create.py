# server/polar/favorite/service.py
from polar.models import Favorite, Product, User
from polar.postgres import AsyncSession

from .repository import FavoriteRepository


class FavoriteService:
    async def add(self, session: AsyncSession, user: User, product: Product) -> Favorite:
        repository = FavoriteRepository.from_session(session)
        existing = await repository.get_by_user_and_product(user, product)
        if existing is not None:
            return existing
        return await repository.create(Favorite(user_id=user.id, product_id=product.id))


favorite = FavoriteService()
