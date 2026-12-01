# server/polar/price_alert/service.py
from sqlalchemy import delete

from polar.kit.utils import utc_now
from polar.models import PriceAlert, Product
from polar.postgres import AsyncSession

from .repository import PriceAlertRepository


class PriceAlertService:
    async def trigger(self, session: AsyncSession, product: Product) -> int:
        repository = PriceAlertRepository.from_session(session)
        alerts = await repository.list_active_by_product(product)
        for alert in alerts:
            alert.triggered_at = utc_now()
            await repository.update(alert)

        await session.execute(
            delete(PriceAlert).where(
                PriceAlert.product_id == product.id,
                PriceAlert.expires_at < utc_now(),
            )
        )
        return len(alerts)


price_alert = PriceAlertService()
