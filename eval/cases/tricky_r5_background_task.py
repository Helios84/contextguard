# server/polar/storage_quota/tasks.py
import uuid

from polar.organization.repository import OrganizationRepository
from polar.storage_quota.service import storage_quota as storage_quota_service
from polar.worker import AsyncSessionMaker, TaskPriority, actor


@actor(actor_name="storage_quota.recalculate", priority=TaskPriority.LOW)
async def storage_quota_recalculate(organization_id: uuid.UUID) -> None:
    async with AsyncSessionMaker() as session:
        repository = OrganizationRepository.from_session(session)
        organization = await repository.get_by_id(organization_id)
        if organization is None:
            return
        await storage_quota_service.recalculate(session, organization)
