# server/polar/gift_card/endpoints.py
from fastapi import Depends

from polar.auth.dependencies import WebUserRead
from polar.gift_card.schemas import GiftCardRead
from polar.gift_card.service import gift_card as gift_card_service
from polar.kit.pagination import ListResource, PaginationParamsQuery
from polar.openapi import APITag
from polar.postgres import AsyncReadSession, get_db_read_session
from polar.routing import APIRouter

router = APIRouter(prefix="/gift-cards", tags=["gift-cards", APITag.private])


@router.get("/", response_model=ListResource[GiftCardRead])
async def list_gift_cards(
    auth_subject: WebUserRead,
    pagination: PaginationParamsQuery,
    session: AsyncReadSession = Depends(get_db_read_session),
) -> ListResource[GiftCardRead]:
    results, count = await gift_card_service.list(session, auth_subject, pagination=pagination)
    return ListResource.from_paginated_results(
        [GiftCardRead.model_validate(result) for result in results], count, pagination
    )
