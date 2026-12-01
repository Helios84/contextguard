# server/polar/referral/service.py
from polar.customer.service import customer as customer_service
from polar.models import Customer, Organization, Referral
from polar.postgres import AsyncSession

from .repository import ReferralRepository


class ReferralService:
    async def create(
        self,
        session: AsyncSession,
        organization: Organization,
        referrer: Customer,
        referred_email: str,
    ) -> Referral:
        referred = await customer_service.get_or_create_by_email(
            session, organization, referred_email
        )
        repository = ReferralRepository.from_session(session)
        referral = Referral(
            organization=organization, referrer=referrer, referred=referred
        )
        return await repository.create(referral, flush=True)


referral = ReferralService()
