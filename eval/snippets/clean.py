import uuid
from collections.abc import Sequence

from polar.models import Voucher
from polar.postgres import AsyncSession
from polar.voucher.repository import VoucherRepository


class VoucherService:
    async def list_active_for_customer(
        self, session: AsyncSession, customer_id: uuid.UUID
    ) -> Sequence[Voucher]:
        repository = VoucherRepository.from_session(session)
        return await repository.list_active_by_customer(customer_id)


voucher = VoucherService()
