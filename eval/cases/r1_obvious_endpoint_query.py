# server/polar/price_alert/endpoints.py
from fastapi import Depends
from sqlalchemy import select

from polar.auth.dependencies import WebUserRead
from polar.models import PriceAlert
from polar.openapi import APITag
from polar.postgres import AsyncReadSession, get_db_read_session
from polar.price_alert.schemas import PriceAlertRead
from polar.routing import APIRouter

router = APIRouter(prefix="/price-alerts", tags=["price-alerts", APITag.private])


@router.get("/", response_model=list[PriceAlertRead])
async def list_price_alerts(
    auth_subject: WebUserRead,
    session: AsyncReadSession = Depends(get_db_read_session),
) -> list[PriceAlertRead]:
    statement = select(PriceAlert).where(PriceAlert.user_id == auth_subject.subject.id)
    result = await session.execute(statement)
    return [PriceAlertRead.model_validate(alert) for alert in result.scalars()]
