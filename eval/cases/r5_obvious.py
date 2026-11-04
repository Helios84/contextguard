# server/polar/gift_card/endpoints.py
from collections.abc import Sequence

from polar.gift_card.schemas import GiftCardRead
from polar.gift_card.service import gift_card as gift_card_service
from polar.kit.db.postgres import create_async_sessionmaker
from polar.openapi import APITag
from polar.postgres import create_async_engine
from polar.routing import APIRouter

router = APIRouter(prefix="/gift-cards", tags=["gift-cards", APITag.private])


@router.get("/", response_model=list[GiftCardRead])
async def list_gift_cards(organization_id: str) -> Sequence[GiftCardRead]:
    engine = create_async_engine("app")
    sessionmaker = create_async_sessionmaker(engine)
    async with sessionmaker() as session:
        return await gift_card_service.list_by_organization(session, organization_id)
