# server/polar/credit_note/service.py
from decimal import Decimal

from polar.invoice.repository import InvoiceRepository
from polar.models import CreditNote
from polar.postgres import AsyncSession

from .repository import CreditNoteRepository


class CreditNoteService:
    async def create_for_invoice(
        self, session: AsyncSession, invoice_number: str, amount: Decimal
    ) -> CreditNote:
        invoice = await InvoiceRepository.from_session(session).get_by_number(invoice_number)
        if invoice is None:
            raise LookupError(invoice_number)
        invoice_id = invoice.id
        currency = invoice.currency
        repository = CreditNoteRepository.from_session(session)
        credit_note = CreditNote(invoice_id=invoice_id, amount=amount, currency=currency)
        return await repository.create(credit_note, flush=True)


credit_note = CreditNoteService()
