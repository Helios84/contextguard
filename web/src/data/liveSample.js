// Sample input for live mode: fictional code that runs a database query inside
// a service class, so a real check has something to report.
export const LIVE_SAMPLE_SNIPPET = `from sqlalchemy import select

from .models import GiftCard
from .postgres import AsyncSession


class GiftCardService:
    async def get_by_code(self, session: AsyncSession, code: str) -> GiftCard | None:
        statement = select(GiftCard).where(
            GiftCard.code == code, GiftCard.deleted_at.is_(None)
        )
        result = await session.execute(statement)
        return result.scalar_one_or_none()


gift_card = GiftCardService()`;
