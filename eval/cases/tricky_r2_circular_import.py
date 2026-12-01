# server/polar/gift_wrap/service.py
from polar.models import GiftWrap, Order
from polar.postgres import AsyncSession

from .repository import GiftWrapRepository


class GiftWrapService:
    async def add_to_order(self, session: AsyncSession, order: Order, style: str) -> GiftWrap:
        # Imported here to avoid a circular import: polar.order.service imports
        # this module at load time.
        from polar.order.service import order as order_service

        repository = GiftWrapRepository.from_session(session)
        wrap = await repository.create(GiftWrap(order=order, style=style))
        await order_service.recalculate_total(session, order)
        return wrap


gift_wrap = GiftWrapService()
