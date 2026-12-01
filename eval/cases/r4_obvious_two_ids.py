# server/polar/return_label/service.py
from polar.models import Customer, Order, ReturnLabel
from polar.postgres import AsyncSession

from .repository import ReturnLabelRepository


class ReturnLabelService:
    async def issue(
        self, session: AsyncSession, order: Order, customer: Customer, carrier: str
    ) -> ReturnLabel:
        repository = ReturnLabelRepository.from_session(session)
        label = ReturnLabel(
            order_id=order.id,
            customer_id=customer.id,
            carrier=carrier,
        )
        return await repository.create(label, flush=True)


return_label = ReturnLabelService()
