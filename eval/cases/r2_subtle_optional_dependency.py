# server/polar/invoice_reminder/service.py
import json

from polar.models import Invoice
from polar.postgres import AsyncSession

from .repository import InvoiceReminderRepository


class InvoiceReminderService:
    def _serialize(self, invoice: Invoice) -> bytes:
        payload = {"invoice": str(invoice.id), "due_at": invoice.due_at.isoformat()}
        try:
            import orjson
        except ImportError:  # the faster encoder is optional
            return json.dumps(payload).encode()
        return orjson.dumps(payload)

    async def schedule(self, session: AsyncSession, invoice: Invoice) -> None:
        repository = InvoiceReminderRepository.from_session(session)
        await repository.enqueue(invoice, payload=self._serialize(invoice))


invoice_reminder = InvoiceReminderService()
