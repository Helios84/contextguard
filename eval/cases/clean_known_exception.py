# server/polar/gift_card/tasks.py
import uuid

from polar.worker import AsyncSessionMaker, TaskPriority, actor


@actor(actor_name="gift_card.expire", priority=TaskPriority.LOW)
async def gift_card_expire(gift_card_id: uuid.UUID) -> None:
    # Imported here to avoid a circular import: polar.gift_card.service
    # imports polar.worker, which imports this module.
    from polar.gift_card.service import gift_card as gift_card_service

    async with AsyncSessionMaker() as session:
        await gift_card_service.expire(session, gift_card_id)
