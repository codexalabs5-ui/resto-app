"""Pay-first UPI (PAY-01..07): provider webhook, billing view of flagged payments (refund / release),
and the dev-only mock payment page (served only when MOCK_UPI_DEV_PAGE=true)."""
from html import escape
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from . import payments as PM
from .auth import require_roles
from .models import Principal, Role
from .models_bills import OnlinePaymentOut, ReasonIn
from .models_menu import out
from .models_orders import Decision
from .money import format_inr
from .payment_provider import get_provider
from .repository import TenantRepo

router = APIRouter()
dev_router = APIRouter()
Billing = Annotated[Principal, Depends(require_roles(Role.OWNER, Role.ADMIN, Role.BILLING))]


@router.post("/payments/webhook/mock_upi")
async def mock_upi_webhook(request: Request, x_mock_upi_signature: Annotated[str | None, Header(max_length=128)] = None):
    """Signature-verified, idempotent; needs no customer page (works before the redirect and if the browser closed)."""
    return {"result": await PM.handle_webhook(get_provider(), await request.body(), x_mock_upi_signature)}


@router.get("/online-payments", response_model=list[OnlinePaymentOut])
async def list_flagged(p: Billing):
    """Flagged to billing: amount mismatch, paid after expiry / failure, or a paid order that was rejected."""
    repo = TenantRepo(p)
    await PM.expire_unpaid(repo)
    return [out(OnlinePaymentOut, x) for x in await repo.find("online_payments", {"flag": {"$ne": None}, "resolved": False}, sort=[("created_at", -1)])]


@router.post("/online-payments/{payment_id}/refund", response_model=OnlinePaymentOut)
async def refund_flagged(payment_id: str, body: ReasonIn, p: Billing):
    return out(OnlinePaymentOut, await PM.refund_flagged(TenantRepo(p), payment_id, body.reason))


@router.post("/online-payments/{payment_id}/release", response_model=Decision)
async def release_flagged(payment_id: str, p: Billing):
    await PM.release_flagged(TenantRepo(p), payment_id)
    return {"already_handled": False}


# ---------------- dev-only mock payment page (the simulated gateway) ----------------
ACTIONS = {"success": "Pay successfully", "fail": "Payment fails", "abandon": "Abandon (go back without paying)",
           "duplicate": "Pay, webhook delivered twice", "wrong_amount": "Pay a wrong amount (+₹1)"}


@dev_router.get("/dev/mock-upi/{ref}", response_class=HTMLResponse, include_in_schema=False)
async def mock_page(ref: str):
    doc = await get_provider().gateway_payment(ref)
    if not doc:
        raise HTTPException(status_code=404, detail="Unknown payment")
    buttons = "".join(f'<form method="post" action="/api/dev/mock-upi/{escape(ref)}/{a}"><button>{escape(label)}</button></form>'
                      for a, label in ACTIONS.items())
    return f"""<!doctype html><html><head><meta name="viewport" content="width=device-width,initial-scale=1"><title>Mock UPI</title>
<style>body{{font-family:sans-serif;max-width:420px;margin:32px auto;padding:0 16px}}button{{width:100%;min-height:48px;margin:6px 0;font-size:16px}}</style>
</head><body><h2>Mock UPI (dev only)</h2><p>No real money moves. Amount: <b>{escape(format_inr(doc['amount_paise']))}</b></p>
<p>Status: {escape(doc['status'])}</p>{buttons}</body></html>"""


@dev_router.post("/dev/mock-upi/{ref}/{action}", include_in_schema=False)
async def mock_action(ref: str, action: Literal["success", "fail", "abandon", "duplicate", "wrong_amount"]):
    prov = get_provider()
    doc = await prov.gateway_payment(ref)
    if not doc:
        raise HTTPException(status_code=404, detail="Unknown payment")
    for raw, sig in await prov.simulate(ref, action):  # the gateway calls our webhook (in-process for the mock)
        await PM.handle_webhook(prov, raw, sig)
    return RedirectResponse(doc["return_url"], status_code=303)
