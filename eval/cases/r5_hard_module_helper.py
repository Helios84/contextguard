# server/polar/storage_quota/endpoints.py
from polar.auth.dependencies import WebUserRead
from polar.kit.db.postgres import open_read_session
from polar.models import Organization
from polar.openapi import APITag
from polar.routing import APIRouter
from polar.storage_quota.schemas import StorageQuotaRead
from polar.storage_quota.service import storage_quota as storage_quota_service

router = APIRouter(prefix="/storage-quotas", tags=["storage", APITag.private])


async def _load_quota(organization: Organization) -> StorageQuotaRead:
    async with open_read_session() as session:
        quota = await storage_quota_service.get(session, organization)
    return StorageQuotaRead.model_validate(quota)


@router.get("/current", response_model=StorageQuotaRead)
async def get_current_quota(auth_subject: WebUserRead) -> StorageQuotaRead:
    return await _load_quota(auth_subject.subject.organization)
