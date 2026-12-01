# server/polar/referral/tasks.py
import uuid

from polar.referral.service import referral
from polar.worker import AsyncSessionMaker, TaskPriority, actor


@actor(actor_name="referral.reward", priority=TaskPriority.LOW)
async def referral_reward(referral_id: uuid.UUID) -> None:
    async with AsyncSessionMaker() as session:
        await referral.reward(session, referral_id)
