# server/polar/gift_card/service.py
import uuid

from sqlalchemy import update

from polar.kit.utils import utc_now
from polar.models import GiftCard
from polar.postgres import AsyncSession

from .repository import GiftCardRepository


class GiftCardService:
    async def redeem(
        self, session: AsyncSession, gift_card_id: uuid.UUID, amount: int
    ) -> GiftCard | None:
        repository = GiftCardRepository.from_session(session)
        gift_card = await repository.get_by_id(gift_card_id)
        if gift_card is None or gift_card.balance < amount:
            return None

        await session.execute(
            update(GiftCard)
            .where(GiftCard.id == gift_card.id)
            .values(balance=GiftCard.balance - amount, redeemed_at=utc_now())
        )
        return await repository.get_by_id(gift_card_id)


gift_card = GiftCardService()
