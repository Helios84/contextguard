# server/polar/gift_card/repository.py
from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import Select, func, select

from polar.kit.repository import RepositoryBase, RepositorySoftDeletionMixin
from polar.models import GiftCard


class GiftCardRepository(RepositorySoftDeletionMixin[GiftCard], RepositoryBase[GiftCard]):
    model = GiftCard

    def get_unredeemed_statement(self, organization_id: UUID) -> Select[tuple[GiftCard]]:
        return (
            select(GiftCard)
            .where(
                GiftCard.organization_id == organization_id,
                GiftCard.redeemed_at.is_(None),
                GiftCard.deleted_at.is_(None),
            )
            .order_by(GiftCard.created_at.desc())
        )

    async def list_unredeemed_by_organization(
        self, organization_id: UUID
    ) -> Sequence[GiftCard]:
        return await self.get_all(self.get_unredeemed_statement(organization_id))

    async def count_unredeemed(self, organization_id: UUID) -> int:
        statement = select(func.count(GiftCard.id)).where(
            GiftCard.organization_id == organization_id,
            GiftCard.redeemed_at.is_(None),
        )
        result = await self.session.execute(statement)
        return result.scalar_one()
