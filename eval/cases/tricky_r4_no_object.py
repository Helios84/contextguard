# server/polar/audit_trail/service.py
import uuid

from polar.models import AuditTrailEntry
from polar.postgres import AsyncSession

from .repository import AuditTrailRepository


class AuditTrailService:
    async def record(
        self,
        session: AsyncSession,
        *,
        organization_id: uuid.UUID,
        actor_id: uuid.UUID | None,
        action: str,
    ) -> AuditTrailEntry:
        repository = AuditTrailRepository.from_session(session)
        entry = AuditTrailEntry(
            organization_id=organization_id, actor_id=actor_id, action=action
        )
        return await repository.create(entry)


audit_trail = AuditTrailService()
