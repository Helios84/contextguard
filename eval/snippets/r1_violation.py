import uuid
from collections.abc import Sequence

from sqlalchemy import select

from polar.models import Voucher
from polar.postgres import AsyncSession


class VoucherService:
    async def list_active_for_customer(
        self, session: AsyncSession, customer_id: uuid.UUID
    ) -> Sequence[Voucher]:
        statement = (
            select(Voucher)
            .where(
                Voucher.customer_id == customer_id,
                Voucher.is_active.is_(True),
                Voucher.deleted_at.is_(None),
            )
            .order_by(Voucher.created_at.desc())
        )
        result = await session.execute(statement)
        return result.scalars().all()


voucher = VoucherService()
