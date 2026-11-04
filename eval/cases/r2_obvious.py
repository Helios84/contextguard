# server/polar/gift_card/service.py
from polar.models import GiftCard
from polar.postgres import AsyncSession

from .repository import GiftCardRepository


class GiftCardService:
    async def export_codes(self, session: AsyncSession, gift_card: GiftCard) -> str:
        import json

        repository = GiftCardRepository.from_session(session)
        codes = await repository.list_codes(gift_card)
        return json.dumps([code.value for code in codes])


gift_card = GiftCardService()
