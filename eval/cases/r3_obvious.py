# server/polar/gift_card/endpoints.py
from fastapi import Depends

from polar.customer.service import customer
from polar.gift_card.service import gift_card
from polar.kit.schemas import Schema
from polar.openapi import APITag
from polar.postgres import AsyncSession, get_db_session
from polar.routing import APIRouter

router = APIRouter(prefix="/gift-cards", tags=["gift-cards", APITag.private])


class GiftCardRedeem(Schema):
    code: str
    customer_email: str


@router.post("/redeem")
async def redeem(
    body: GiftCardRedeem, session: AsyncSession = Depends(get_db_session)
) -> None:
    buyer = await customer.get_by_email(session, body.customer_email)
    await gift_card.redeem_code(session, body.code, buyer)
