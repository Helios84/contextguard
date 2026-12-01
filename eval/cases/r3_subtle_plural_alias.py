# server/polar/shipment/endpoints.py
from fastapi import Depends

from polar.auth.dependencies import WebUserRead
from polar.openapi import APITag
from polar.order.service import order as order_service
from polar.postgres import AsyncReadSession, get_db_read_session
from polar.routing import APIRouter
from polar.shipment.schemas import ShipmentRead
from polar.shipment.service import shipment as shipments

router = APIRouter(prefix="/shipments", tags=["shipments", APITag.private])


@router.get("/by-order/{order_id}", response_model=list[ShipmentRead])
async def list_for_order(
    order_id: str,
    auth_subject: WebUserRead,
    session: AsyncReadSession = Depends(get_db_read_session),
) -> list[ShipmentRead]:
    order = await order_service.get(session, auth_subject, order_id)
    results = await shipments.list_by_order(session, order)
    return [ShipmentRead.model_validate(result) for result in results]
