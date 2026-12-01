# server/polar/referral_code/service.py
from __future__ import annotations

from typing import TYPE_CHECKING

from polar.models import ReferralCode
from polar.postgres import AsyncSession

from .repository import ReferralCodeRepository

if TYPE_CHECKING:
    from polar.models import Customer, Organization


class ReferralCodeService:
    async def create(
        self, session: AsyncSession, organization: Organization, owner: Customer
    ) -> ReferralCode:
        repository = ReferralCodeRepository.from_session(session)
        code = ReferralCode(organization=organization, owner=owner)
        return await repository.create(code, flush=True)


referral_code = ReferralCodeService()
