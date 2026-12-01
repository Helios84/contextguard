# server/polar/invoice_note/endpoints.py
from fastapi import Depends

from polar.auth.dependencies import WebUserRead
from polar.authz.service import get_accessible_org_ids
from polar.invoice_note.schemas import InvoiceNoteRead
from polar.invoice_note.service import invoice_note as invoice_note_service
from polar.openapi import APITag
from polar.postgres import AsyncReadSession, get_db_read_session
from polar.routing import APIRouter

router = APIRouter(prefix="/invoice-notes", tags=["invoices", APITag.private])


@router.get("/", response_model=list[InvoiceNoteRead])
async def list_invoice_notes(
    auth_subject: WebUserRead,
    session: AsyncReadSession = Depends(get_db_read_session),
) -> list[InvoiceNoteRead]:
    org_ids = await get_accessible_org_ids(session, auth_subject)
    notes = await invoice_note_service.list_by_organizations(session, org_ids)
    return [InvoiceNoteRead.model_validate(note) for note in notes]
