# server/polar/gift_card/service.py
import uuid
from collections.abc import Sequence

from sqlalchemy import select

from polar.models import GiftCard
from polar.postgres import AsyncSession


class GiftCardService:
    async def list_unredeemed(
        self, session: AsyncSession, organization_id: uuid.UUID
    ) -> Sequence[GiftCard]:
        statement = (
            select(GiftCard)
            .where(
                GiftCard.organization_id == organization_id,
                GiftCard.redeemed_at.is_(None),
                GiftCard.deleted_at.is_(None),
            )
            .order_by(GiftCard.created_at.desc())
        )
        result = await session.execute(statement)
        return result.scalars().all()


gift_card = GiftCardService()
