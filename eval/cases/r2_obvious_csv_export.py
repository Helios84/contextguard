# server/polar/tax_receipt/service.py
import io

from polar.models import Organization
from polar.postgres import AsyncReadSession

from .repository import TaxReceiptRepository


class TaxReceiptService:
    async def export_csv(self, session: AsyncReadSession, organization: Organization) -> str:
        import csv

        repository = TaxReceiptRepository.from_session(session)
        receipts = await repository.list_by_organization(organization)
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(["number", "amount", "currency"])
        for receipt in receipts:
            writer.writerow([receipt.number, receipt.amount, receipt.currency])
        return buffer.getvalue()


tax_receipt = TaxReceiptService()
