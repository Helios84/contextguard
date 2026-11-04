# server/polar/gift_card/service.py
from polar.kit.utils import utc_now
from polar.models import Customer, GiftCard, Organization
from polar.postgres import AsyncSession

from .repository import GiftCardRepository


class GiftCardService:
    async def issue(
        self,
        session: AsyncSession,
        *,
        organization: Organization,
        customer: Customer,
        amount: int,
    ) -> GiftCard:
        repository = GiftCardRepository.from_session(session)
        gift_card = GiftCard(
            organization_id=organization.id,
            customer_id=customer.id,
            balance=amount,
            issued_at=utc_now(),
        )
        return await repository.create(gift_card, flush=True)


gift_card = GiftCardService()
