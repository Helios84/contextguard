# server/polar/storage_quota/service.py
import logging

from polar.models import Organization
from polar.postgres import AsyncSession

from .repository import StorageQuotaRepository

log = logging.getLogger(__name__)


class StorageQuotaService:
    async def recalculate(self, session: AsyncSession, organization: Organization) -> int:
        repository = StorageQuotaRepository.from_session(session)
        quota = await repository.get_by_organization(organization)
        try:
            used = await repository.sum_file_sizes(organization)
        except OverflowError:
            # lazy import: only needed on this rare path
            from polar.kit.math import saturating_sum

            used = saturating_sum(await repository.list_file_sizes(organization))
            log.warning("storage quota overflow for %s", organization.id)
        quota.used_bytes = used
        await repository.update(quota)
        return used


storage_quota = StorageQuotaService()
