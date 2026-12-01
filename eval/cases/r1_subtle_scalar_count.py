# server/polar/support_ticket/service.py
from sqlalchemy import func, select

from polar.models import Organization, SupportTicket
from polar.postgres import AsyncSession

from .repository import SupportTicketRepository
from .schemas import SupportTicketCreate


class SupportTicketService:
    async def open(
        self, session: AsyncSession, organization: Organization, create: SupportTicketCreate
    ) -> SupportTicket:
        open_count = await session.scalar(
            select(func.count(SupportTicket.id)).where(
                SupportTicket.organization_id == organization.id,
                SupportTicket.closed_at.is_(None),
            )
        )
        priority = "high" if (open_count or 0) > 10 else "normal"
        repository = SupportTicketRepository.from_session(session)
        ticket = SupportTicket(
            organization=organization, subject=create.subject, priority=priority
        )
        return await repository.create(ticket, flush=True)


support_ticket = SupportTicketService()
