# server/polar/loyalty/service.py
from polar.models import Customer, LoyaltyReward, Organization
from polar.postgres import AsyncSession

from .repository import LoyaltyRewardRepository


class LoyaltyService:
    async def grant_reward(
        self,
        session: AsyncSession,
        *,
        organization: Organization,
        customer: Customer,
        points: int,
    ) -> LoyaltyReward:
        repository = LoyaltyRewardRepository.from_session(session)
        reward = LoyaltyReward(
            **{
                "organization_id": organization.id,
                "customer_id": customer.id,
                "points": points,
            }
        )
        return await repository.create(reward, flush=True)


loyalty = LoyaltyService()
