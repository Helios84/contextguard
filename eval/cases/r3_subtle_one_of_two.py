# server/polar/bundle/endpoints.py
from fastapi import Depends

from polar.auth.dependencies import WebUserWrite
from polar.bundle.schemas import BundleRead
from polar.bundle.service import bundle as bundle_service
from polar.openapi import APITag
from polar.postgres import AsyncSession, get_db_session
from polar.routing import APIRouter
from polar.storefront.service import storefront

router = APIRouter(prefix="/bundles", tags=["bundles", APITag.private])


@router.post("/{id}/publish", response_model=BundleRead)
async def publish(
    id: str,
    auth_subject: WebUserWrite,
    session: AsyncSession = Depends(get_db_session),
) -> BundleRead:
    bundle = await bundle_service.publish(session, auth_subject, id)
    await storefront.invalidate_cache(bundle.organization)
    return BundleRead.model_validate(bundle)
