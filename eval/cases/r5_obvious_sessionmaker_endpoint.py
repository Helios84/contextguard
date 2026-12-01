# server/polar/support_ticket/endpoints.py
from polar.auth.dependencies import WebUserWrite
from polar.openapi import APITag
from polar.routing import APIRouter
from polar.support_ticket.schemas import SupportTicketCreate, SupportTicketRead
from polar.support_ticket.service import support_ticket as support_ticket_service
from polar.worker import AsyncSessionMaker

router = APIRouter(prefix="/support-tickets", tags=["support", APITag.private])


@router.post("/", response_model=SupportTicketRead)
async def open_ticket(
    body: SupportTicketCreate, auth_subject: WebUserWrite
) -> SupportTicketRead:
    async with AsyncSessionMaker() as session:
        ticket = await support_ticket_service.open(
            session, auth_subject.subject.organization, body
        )
        await session.commit()
    return SupportTicketRead.model_validate(ticket)
