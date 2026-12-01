# server/polar/storefront_banner/endpoints.py
from fastapi import Depends

from polar.auth.dependencies import WebUserWrite
from polar.openapi import APITag
from polar.postgres import AsyncSession, get_db_session
from polar.routing import APIRouter
from polar.storefront_banner.schemas import BannerRead, BannerUpdate
from polar.storefront_banner.service import storefront_banner as storefront_banner_service

router = APIRouter(prefix="/storefront-banners", tags=["storefront", APITag.private])


@router.patch("/{id}", response_model=BannerRead)
async def update_banner(
    id: str,
    body: BannerUpdate,
    auth_subject: WebUserWrite,
    session: AsyncSession = Depends(get_db_session),
) -> BannerRead:
    from polar.kit.html import sanitize_html

    body.content = sanitize_html(body.content)
    banner = await storefront_banner_service.update(session, auth_subject, id, body)
    return BannerRead.model_validate(banner)
