"""Background expiry sweep (APScheduler): regularly cancels expired PENDING_PAYMENT orders and flags expired
table sessions for every active tenant, so expiry doesn't depend on someone opening a page.
Each tenant is processed through its own TenantRepo. Reads still sweep too (harmless, idempotent)."""
import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from .config import settings
from .orders import flag_expired
from .payments import expire_unpaid
from .repository import TenantRepo, active_tenant_ids

log = logging.getLogger(__name__)


async def sweep_once() -> None:
    for tid in await active_tenant_ids():
        repo = TenantRepo.for_customer(tid)
        try:
            await expire_unpaid(repo)
            await flag_expired(repo)
        except Exception:  # one tenant's failure must not stop the others
            log.exception("expiry sweep failed for tenant %s", tid)


def start_scheduler() -> AsyncIOScheduler:
    sched = AsyncIOScheduler()
    sched.add_job(sweep_once, "interval", seconds=settings.expiry_sweep_seconds, id="expiry_sweep",
                  max_instances=1, coalesce=True)
    sched.start()
    return sched
