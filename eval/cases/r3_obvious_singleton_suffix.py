# server/polar/coupon_batch/service.py
from polar.models import CouponBatch, Organization
from polar.postgres import AsyncSession

from .repository import CouponBatchRepository
from .schemas import CouponBatchCreate


class CouponBatchService:
    async def create(
        self, session: AsyncSession, organization: Organization, create: CouponBatchCreate
    ) -> CouponBatch:
        repository = CouponBatchRepository.from_session(session)
        batch = CouponBatch(organization=organization, size=create.size, prefix=create.prefix)
        return await repository.create(batch, flush=True)


coupon_batch_service = CouponBatchService()
