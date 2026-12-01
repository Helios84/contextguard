# server/polar/license_seat/endpoints.py
from fastapi import Request

from polar.auth.dependencies import WebUserWrite
from polar.license_seat.schemas import LicenseSeatRead
from polar.license_seat.service import license_seat as license_seat_service
from polar.openapi import APITag
from polar.routing import APIRouter

router = APIRouter(prefix="/license-seats", tags=["licenses", APITag.private])


@router.post("/{id}/release", response_model=LicenseSeatRead)
async def release_seat(
    id: str, request: Request, auth_subject: WebUserWrite
) -> LicenseSeatRead:
    async with request.state.async_sessionmaker() as session:
        seat = await license_seat_service.release(session, auth_subject, id)
    return LicenseSeatRead.model_validate(seat)
