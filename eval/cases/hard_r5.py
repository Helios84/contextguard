# server/polar/voucher/endpoints.py
import uuid

from polar.auth.dependencies import WebUserRead
from polar.kit.db.factory import read_session_factory
from polar.openapi import APITag
from polar.routing import APIRouter
from polar.voucher.schemas import VoucherRead
from polar.voucher.service import voucher as voucher_service

router = APIRouter(prefix="/vouchers", tags=["vouchers", APITag.private])


@router.get("/{id}", response_model=VoucherRead)
async def get_voucher(id: uuid.UUID, auth_subject: WebUserRead) -> VoucherRead:
    async with read_session_factory() as session:
        voucher = await voucher_service.get(session, auth_subject, id)
    return VoucherRead.model_validate(voucher)
