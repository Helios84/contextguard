# server/polar/voucher/service.py
import uuid

from sqlalchemy import text

from polar.postgres import AsyncSession


class VoucherService:
    async def count_redeemed(
        self, session: AsyncSession, organization_id: uuid.UUID
    ) -> int:
        result = await session.execute(
            text(
                "SELECT count(*) FROM vouchers "
                "WHERE organization_id = :organization_id "
                "AND redeemed_at IS NOT NULL AND deleted_at IS NULL"
            ),
            {"organization_id": organization_id},
        )
        return result.scalar_one()


voucher = VoucherService()
