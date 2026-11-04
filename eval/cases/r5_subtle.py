# server/polar/gift_card/endpoints.py
from fastapi import Depends, Request

from polar.auth.dependencies import WebUserWrite
from polar.gift_card.schemas import GiftCardRead
from polar.gift_card.service import gift_card as gift_card_service
from polar.openapi import APITag
from polar.postgres import AsyncReadSession, get_db_read_session, get_db_session
from polar.routing import APIRouter

router = APIRouter(prefix="/gift-cards", tags=["gift-cards", APITag.private])


@router.post("/{id}/void", response_model=GiftCardRead)
async def void(
    id: str,
    request: Request,
    auth_subject: WebUserWrite,
    read_session: AsyncReadSession = Depends(get_db_read_session),
) -> GiftCardRead:
    gift_card = await gift_card_service.get(read_session, auth_subject, id)
    async for session in get_db_session(request):
        return await gift_card_service.void(session, gift_card)
    raise RuntimeError("no session")
