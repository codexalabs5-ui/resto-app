"""Billing endpoints (BIL-*, PAY-*): complete order -> one bill, void/re-issue, cancellations, payments, PDF, share."""
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from . import billing as B
from .auth import require_roles
from .config import settings
from .models import Principal, Role
from .models_bills import BillOut, CompleteIn, PaymentIn, RefundIn, ShareIn, ShareOut, VoidIn
from .models_menu import out
from .models_orders import CancelIn, Decision
from .pdf_bill import render_bill
from .repository import TenantRepo
from .routes_auth import limiter
from .storage import get_storage

router = APIRouter()
Billing = Annotated[Principal, Depends(require_roles(Role.OWNER, Role.ADMIN, Role.BILLING))]
LINK_TTL = timedelta(days=settings.bill_link_days)


async def _bill(repo: TenantRepo, bill_id: str) -> dict:
    b = await repo.get("bills", bill_id)
    if not b:
        raise HTTPException(status_code=404, detail="Bill not found")
    return b


def _pdf(bill: dict) -> Response:
    key = bill["restaurant"].get("logo_key")
    logo = get_storage().get(key) if key else None
    return Response(render_bill(bill, logo), media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="bill-{bill["number"]}.pdf"', "Cache-Control": "no-store"})


@router.post("/bills", response_model=BillOut, status_code=201)
async def complete(body: CompleteIn, response: Response, p: Billing):
    """"Complete order": merges the table session into one bill and closes the session (exactly once)."""
    bill, created = await B.complete_session(TenantRepo(p), body.session_id)
    if not created:
        response.status_code = 200
    return out(BillOut, bill, already_completed=not created)


@router.get("/bills", response_model=list[BillOut])
async def list_bills(p: Billing):
    return [out(BillOut, b) for b in (await TenantRepo(p).find("bills", sort=[("number", -1)]))[:50]]


@router.get("/bills/{bill_id}", response_model=BillOut)
async def get_bill(bill_id: str, p: Billing):
    return out(BillOut, await _bill(TenantRepo(p), bill_id))


@router.post("/bills/{bill_id}/void", response_model=BillOut)
async def void(bill_id: str, body: VoidIn, p: Billing):
    return out(BillOut, await B.void_bill(TenantRepo(p), bill_id, body.reason))


@router.post("/bills/{bill_id}/payments", response_model=BillOut)
async def pay(bill_id: str, body: PaymentIn, p: Billing):
    return out(BillOut, await B.add_payment(TenantRepo(p), bill_id, body.method, body.amount_paise, body.reference))


@router.post("/bills/{bill_id}/payments/{index}/refunds", response_model=BillOut)
async def refund(bill_id: str, index: int, body: RefundIn, p: Billing):
    return out(BillOut, await B.refund_payment(TenantRepo(p), bill_id, index, body.amount_paise, body.reason))


@router.get("/bills/{bill_id}/pdf")
async def bill_pdf(bill_id: str, p: Billing):
    return _pdf(await _bill(TenantRepo(p), bill_id))


@router.post("/bills/{bill_id}/share", response_model=ShareOut)
async def share(bill_id: str, body: ShareIn, p: Billing):
    """A fresh signed link each time (so an expired link is fixed by sharing again)."""
    repo = TenantRepo(p)
    bill = await _bill(repo, bill_id)
    if bill["status"] != B.ISSUED:
        raise HTTPException(status_code=409, detail="This bill is void. Share the re-issued bill.")
    token, exp = B.sign_link(repo.tenant_id, bill_id, LINK_TTL)
    url = f"{settings.public_web_url}/api/public/bills/{token}"
    await repo.audit("bill_shared", {"bill_id": bill_id, "number": bill["number"]})
    return {"url": url, "expires_at": exp, **B.share_links(bill, url, body.phone)}


@router.get("/public/bills/{token}")
@limiter.limit(settings.public_rate_limit)
async def public_bill(request: Request, token: str):
    """Customer view of a shared bill (no login). Expired or replaced links say so; anything else is 404."""
    claims = B.read_link(token)
    if claims and claims.get("expired"):
        raise HTTPException(status_code=410, detail={"code": "expired", "message": "This bill link has expired. Ask the restaurant to send it again."})
    if not claims:
        raise HTTPException(status_code=404, detail="Not found")
    bill = await TenantRepo.for_customer(claims["tid"]).get("bills", claims["bid"])
    if not bill:
        raise HTTPException(status_code=404, detail="Not found")
    if bill["status"] != B.ISSUED:
        raise HTTPException(status_code=410, detail={"code": "replaced", "message": "This bill was corrected. Ask the restaurant for the new one."})
    return _pdf(bill)


@router.post("/orders/{order_id}/cancel", response_model=Decision)
async def cancel_order(order_id: str, body: CancelIn, p: Billing):
    await B.cancel_order(TenantRepo(p), order_id, body.reason)
    return {"already_handled": False}


@router.post("/orders/{order_id}/lines/{index}/cancel", response_model=Decision)
async def cancel_line(order_id: str, index: int, body: CancelIn, p: Billing):
    await B.cancel_line(TenantRepo(p), order_id, index, body.reason)
    return {"already_handled": False}
