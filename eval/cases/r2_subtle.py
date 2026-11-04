# server/polar/loyalty/service.py
from polar.models import Customer, LoyaltyAccount
from polar.postgres import AsyncSession

from .repository import LoyaltyAccountRepository


class LoyaltyService:
    async def add_points(
        self, session: AsyncSession, customer: Customer, points: int
    ) -> LoyaltyAccount:
        repository = LoyaltyAccountRepository.from_session(session)
        account = await repository.get_by_customer(customer)
        if account is None:
            account = await repository.create(LoyaltyAccount(customer=customer, points=0))

        account.points += points
        if account.points >= 1000 and account.tier == "standard":
            from datetime import timedelta

            account.tier = "gold"
            account.tier_expires_at = account.updated_at + timedelta(days=365)

        return await repository.update(account)


loyalty = LoyaltyService()
