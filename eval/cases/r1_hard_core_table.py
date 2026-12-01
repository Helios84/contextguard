# server/polar/affiliate/service.py
from polar.kit.utils import utc_now
from polar.models import AffiliatePayout, Organization
from polar.postgres import AsyncSession

from .repository import AffiliatePayoutRepository


class AffiliateService:
    async def release_payouts(self, session: AsyncSession, organization: Organization) -> None:
        repository = AffiliatePayoutRepository.from_session(session)
        payouts = await repository.list_held(organization)
        if not payouts:
            return

        payout_table = AffiliatePayout.__table__
        await session.execute(
            payout_table.update()
            .where(payout_table.c.organization_id == organization.id)
            .values(held=False, released_at=utc_now())
        )


affiliate = AffiliateService()
