# server/polar/referral/service.py
from polar.kit.utils import utc_now
from polar.models import Customer, Organization, Referral
from polar.postgres import AsyncSession

from .repository import ReferralRepository


class ReferralService:
    async def record(
        self,
        session: AsyncSession,
        *,
        organization: Organization,
        referrer: Customer,
        referred: Customer,
    ) -> Referral:
        repository = ReferralRepository.from_session(session)
        referral = Referral(
            organization=organization,
            referrer=referrer,
            referred_customer_id=referred.id,
            accepted_at=utc_now(),
        )
        return await repository.create(referral, flush=True)


referral = ReferralService()
