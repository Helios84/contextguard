# server/polar/return_label/endpoints.py
from polar.auth.dependencies import WebUserRead
from polar.openapi import APITag
from polar.postgres import AsyncSession, engine
from polar.return_label.schemas import ReturnLabelRead
from polar.return_label.service import return_label as return_label_service
from polar.routing import APIRouter

router = APIRouter(prefix="/return-labels", tags=["orders", APITag.private])


@router.get("/{id}", response_model=ReturnLabelRead)
async def get_return_label(id: str, auth_subject: WebUserRead) -> ReturnLabelRead:
    session = AsyncSession(engine)
    try:
        label = await return_label_service.get(session, auth_subject, id)
    finally:
        await session.close()
    return ReturnLabelRead.model_validate(label)
