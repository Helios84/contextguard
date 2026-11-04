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

// The same change as a unified diff: a fictional service file gains a method
// that builds and runs a select() query itself. It adds new-file lines 3-4
// and 14-20.
export const LIVE_SAMPLE_DIFF = `diff --git a/src/gift_card/service.py b/src/gift_card/service.py
index 4e1c2a7..9b3f0d5 100644
--- a/src/gift_card/service.py
+++ b/src/gift_card/service.py
@@ -1,5 +1,7 @@
 import uuid

+from sqlalchemy import select
+
 from .models import GiftCard
 from .postgres import AsyncSession
 from .repository import GiftCardRepository
@@ -9,6 +11,13 @@ class GiftCardService:
     async def get(self, session: AsyncSession, id: uuid.UUID) -> GiftCard | None:
         repository = GiftCardRepository.from_session(session)
         return await repository.get_by_id(id)
+
+    async def get_by_code(self, session: AsyncSession, code: str) -> GiftCard | None:
+        statement = select(GiftCard).where(
+            GiftCard.code == code, GiftCard.deleted_at.is_(None)
+        )
+        result = await session.execute(statement)
+        return result.scalar_one_or_none()


 gift_card = GiftCardService()
`;
