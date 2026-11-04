# server/polar/gift_card/service.py
import uuid
from collections.abc import Sequence

from polar.customer.service import customer as customer_service
from polar.kit.utils import utc_now
from polar.models import GiftCard, Organization
from polar.postgres import AsyncSession

from .repository import GiftCardRepository


class GiftCardService:
    async def list_unredeemed(
        self, session: AsyncSession, organization: Organization
    ) -> Sequence[GiftCard]:
        repository = GiftCardRepository.from_session(session)
        return await repository.list_unredeemed_by_organization(organization.id)

    async def issue(
        self,
        session: AsyncSession,
        *,
        organization: Organization,
        customer_id: uuid.UUID,
        amount: int,
    ) -> GiftCard:
        customer = await customer_service.get(session, customer_id)
        repository = GiftCardRepository.from_session(session)
        return await repository.create(
            GiftCard(
                organization=organization,
                customer=customer,
                balance=amount,
                issued_at=utc_now(),
            ),
            flush=True,
        )


gift_card = GiftCardService()
