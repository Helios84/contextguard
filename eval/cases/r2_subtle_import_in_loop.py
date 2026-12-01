# server/polar/shipment/service.py
from collections.abc import Sequence

from polar.models import Order, Shipment
from polar.postgres import AsyncSession

from .repository import ShipmentRepository


class ShipmentService:
    async def create_for_orders(
        self, session: AsyncSession, orders: Sequence[Order]
    ) -> list[Shipment]:
        repository = ShipmentRepository.from_session(session)
        created: list[Shipment] = []
        for order in orders:
            if order.shipping_address is None:
                continue
            from polar.shipment.carrier import pick_carrier

            carrier = pick_carrier(order.shipping_address.country)
            shipment = Shipment(order=order, carrier=carrier)
            created.append(await repository.create(shipment))
        return created


shipment = ShipmentService()
