"""In-process event broker for live dashboards (SSE). One queue per connected staff client.

Single-instance only: running several backend instances needs a shared bus (Redis pub/sub);
clients fall back to polling, so a missed event only delays a refresh. See DEVIATIONS D-24.
"""
import asyncio
from collections import defaultdict
from contextlib import contextmanager
from typing import Iterator

from .models import Principal, Role


class Broker:
    def __init__(self) -> None:
        self._subs: dict[str, set[asyncio.Queue]] = defaultdict(set)

    def publish(self, tenant_id: str, event: dict) -> None:
        for q in list(self._subs.get(tenant_id, ())):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:  # slow client: it will catch up via its polling fallback
                pass

    @contextmanager
    def subscribe(self, tenant_id: str) -> Iterator[asyncio.Queue]:
        q: asyncio.Queue = asyncio.Queue(maxsize=200)
        self._subs[tenant_id].add(q)
        try:
            yield q
        finally:
            self._subs[tenant_id].discard(q)


def visible_to(p: Principal, event: dict) -> bool:
    """Counter staff only receive events for their own counters."""
    if p.role != Role.COUNTER_STAFF:
        return True
    return event.get("counter_id") in p.counter_ids


def ticket_event(kind: str, t: dict) -> dict:
    return {"type": kind, "ticket_id": t["_id"], "order_id": t["order_id"], "counter_id": t["counter_id"], "status": t["status"]}


broker = Broker()
