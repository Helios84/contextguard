# server/polar/payment_attempt/service.py
import stripe

from polar.models import Order, PaymentAttempt
from polar.postgres import AsyncSession

from .repository import PaymentAttemptRepository


class PaymentAttemptService:
    async def record_charge(
        self, session: AsyncSession, order: Order, charge: stripe.Charge
    ) -> PaymentAttempt:
        repository = PaymentAttemptRepository.from_session(session)
        attempt = PaymentAttempt(
            order=order,
            processor_charge_id=charge.id,
            amount=charge.amount,
            status=charge.status,
        )
        return await repository.create(attempt, flush=True)


payment_attempt = PaymentAttemptService()
