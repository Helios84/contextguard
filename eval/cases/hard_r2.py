# server/polar/voucher/service.py
import uuid
from collections.abc import Sequence

from polar.models import Voucher
from polar.postgres import AsyncSession

from .repository import VoucherRepository


class VoucherService:
    async def export_summary(
        self, session: AsyncSession, voucher_ids: Sequence[uuid.UUID]
    ) -> str:
        repository = VoucherRepository.from_session(session)
        vouchers = await repository.get_all_by_ids(voucher_ids)

        def format_line(voucher: Voucher) -> str:
            from decimal import Decimal

            amount = Decimal(voucher.amount) / 100
            return f"{voucher.code}: {amount:.2f}"

        return "\n".join(format_line(v) for v in vouchers)


voucher = VoucherService()
