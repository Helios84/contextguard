# server/polar/referral/service.py
from polar.customer.service import customer as customer_svc
from polar.models import Customer, Referral
from polar.postgres import AsyncSession

from .repository import ReferralRepository


class ReferralService:
    async def accept(
        self, session: AsyncSession, code: str, new_customer: Customer
    ) -> Referral | None:
        repository = ReferralRepository.from_session(session)
        referral = await repository.get_open_by_code(code)
        if referral is None:
            return None

        referrer = await customer_svc.get(session, referral.referrer_id)
        referral.referred_customer = new_customer
        referral.accepted = referrer is not None
        return await repository.update(referral)


referral = ReferralService()
