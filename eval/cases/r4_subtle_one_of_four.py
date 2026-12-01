# server/polar/refund_note/service.py
from polar.models import Order, RefundNote, User
from polar.postgres import AsyncSession

from .repository import RefundNoteRepository


class RefundNoteService:
    async def add(
        self, session: AsyncSession, order: Order, author: User, body: str
    ) -> RefundNote:
        repository = RefundNoteRepository.from_session(session)
        note = RefundNote(
            order=order,
            organization=order.organization,
            author_id=author.id,
            body=body,
        )
        return await repository.create(note, flush=True)


refund_note = RefundNoteService()
