# server/polar/gift_registry/endpoints.py
from fastapi import Depends

from polar.auth.dependencies import WebUserRead
from polar.openapi import APITag
from polar.postgres import AsyncReadSession, get_db_read_session
from polar.routing import APIRouter

from .schemas import GiftRegistryRead
from .service import gift_registry

router = APIRouter(prefix="/gift-registries", tags=["gift-registries", APITag.private])


@router.get("/{slug}", response_model=GiftRegistryRead)
async def get_by_slug(
    slug: str,
    auth_subject: WebUserRead,
    session: AsyncReadSession = Depends(get_db_read_session),
) -> GiftRegistryRead:
    registry = await gift_registry.get_by_slug(session, slug)
    return GiftRegistryRead.model_validate(registry)
