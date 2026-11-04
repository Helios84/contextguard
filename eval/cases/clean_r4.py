# server/polar/loyalty/service.py
from polar.kit.utils import utc_now
from polar.models import Customer, LoyaltyAccount, Organization
from polar.postgres import AsyncSession

from .repository import LoyaltyAccountRepository


class LoyaltyService:
    async def open_account(
        self,
        session: AsyncSession,
        *,
        organization: Organization,
        customer: Customer,
    ) -> LoyaltyAccount:
        repository = LoyaltyAccountRepository.from_session(session)
        account = LoyaltyAccount(
            organization=organization,
            customer=customer,
            points=0,
            tier="standard",
            opened_at=utc_now(),
        )
        return await repository.create(account, flush=True)


loyalty = LoyaltyService()
