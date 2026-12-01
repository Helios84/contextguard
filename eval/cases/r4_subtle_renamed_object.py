# server/polar/subscription_pause/service.py
from datetime import timedelta

from polar.models import Subscription, SubscriptionPause
from polar.postgres import AsyncSession

from .repository import SubscriptionPauseRepository


class SubscriptionPauseService:
    async def pause(
        self, session: AsyncSession, subscription: Subscription, days: int
    ) -> SubscriptionPause:
        sub = subscription
        if sub.ended_at is not None:
            raise ValueError("An ended subscription cannot be paused")
        repository = SubscriptionPauseRepository.from_session(session)
        pause = SubscriptionPause(subscription_id=sub.id, length=timedelta(days=days))
        return await repository.create(pause, flush=True)


subscription_pause = SubscriptionPauseService()
