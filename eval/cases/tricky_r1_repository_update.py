# server/polar/shipment/repository.py
from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, update

from polar.kit.repository import RepositoryBase
from polar.models import Shipment


class ShipmentRepository(RepositoryBase[Shipment]):
    model = Shipment

    async def mark_delivered(self, shipment_ids: list[UUID], delivered_at: datetime) -> None:
        statement = (
            update(Shipment)
            .where(Shipment.id.in_(shipment_ids))
            .values(delivered_at=delivered_at)
        )
        await self.session.execute(statement)

    async def purge_cancelled_before(self, cutoff: datetime) -> None:
        await self.session.execute(
            delete(Shipment).where(
                Shipment.cancelled_at.is_not(None), Shipment.cancelled_at < cutoff
            )
        )
