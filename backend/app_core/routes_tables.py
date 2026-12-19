"""Tables, QR codes (PNG + printable PDF sheet), token rotation, public QR resolve. TBL-01..07."""
import secrets
from io import BytesIO
from typing import Annotated

import segno
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pymongo.errors import DuplicateKeyError
from reportlab.graphics import renderPDF
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.lib.colors import HexColor, black, white
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from .auth import require_roles
from .config import settings
from .models import Principal, Role, new_id, utcnow
from .models_menu import TableIn, TableOut, TablePatch, out
from .orders import resolve
from .ratelimit import ip_table_key
from .plans import enforce_limit
from .repository import TenantRepo
from .routes_auth import limiter
from .storage import get_storage, public_url

router = APIRouter()
Admin = Annotated[Principal, Depends(require_roles(Role.OWNER, Role.ADMIN))]
Viewer = Annotated[Principal, Depends(require_roles(Role.OWNER, Role.ADMIN, Role.BILLING))]


def new_token() -> str:
    return secrets.token_urlsafe(18)  # 144 random bits: unguessable


def qr_url(slug: str, token: str) -> str:
    return f"{settings.public_web_url}/r/{slug}?t={token}"


def table_label(t: dict) -> str:
    return f"Table {t['number']}" + (f" · {t['name']}" if t.get("name") else "")


async def _slug(repo: TenantRepo) -> str:
    return (await repo.get_tenant())["slug"]


def _out(t: dict, slug: str) -> TableOut:
    return out(TableOut, t, qr_url=qr_url(slug, t["qr_token"]))


@router.get("/tables", response_model=list[TableOut])
async def list_tables(p: Viewer):
    repo = TenantRepo(p)
    slug = await _slug(repo)
    return [_out(t, slug) for t in await repo.find("tables", sort=[("number", 1)])]


@router.post("/tables", response_model=TableOut, status_code=201)
async def create_table(body: TableIn, p: Admin):
    repo = TenantRepo(p)
    await enforce_limit(repo, "tables")
    doc = {"_id": new_id(), **body.model_dump(), "qr_token": new_token(), "created_at": utcnow(), "token_rotated_at": None}
    try:
        return _out(await repo.insert("tables", doc), await _slug(repo))
    except DuplicateKeyError:
        raise HTTPException(status_code=409, detail=f"Table {body.number} already exists")


@router.patch("/tables/{table_id}", response_model=TableOut)
async def update_table(table_id: str, body: TablePatch, p: Admin):
    repo = TenantRepo(p)
    try:
        t = await repo.update("tables", table_id, body.model_dump(exclude_unset=True))
    except DuplicateKeyError:
        raise HTTPException(status_code=409, detail=f"Table {body.number} already exists")
    if not t:
        raise HTTPException(status_code=404, detail="Table not found")
    return _out(t, await _slug(repo))


@router.post("/tables/{table_id}/rotate-token", response_model=TableOut)
async def rotate_token(table_id: str, p: Admin):
    """TBL-05: the old QR stops working on the very next scan."""
    repo = TenantRepo(p)
    t = await repo.get("tables", table_id)
    if not t:
        raise HTTPException(status_code=404, detail="Table not found")
    await repo.retire_token(t["qr_token"], table_id)
    t = await repo.update("tables", table_id, {"qr_token": new_token(), "token_rotated_at": utcnow()})
    await repo.audit("table_token_rotated", {"table_id": table_id})
    return _out(t, await _slug(repo))


@router.get("/tables/{table_id}/qr.png")
async def table_qr_png(table_id: str, p: Viewer):
    repo = TenantRepo(p)
    t = await repo.get("tables", table_id)
    if not t:
        raise HTTPException(status_code=404, detail="Table not found")
    buf = BytesIO()
    segno.make(qr_url(await _slug(repo), t["qr_token"]), error="m").save(buf, kind="png", scale=12, border=3)
    return Response(buf.getvalue(), media_type="image/png",
                    headers={"Content-Disposition": f'attachment; filename="table-{t["number"]}-qr.png"', "Cache-Control": "no-store"})


@router.get("/tables/qr-sheet.pdf")
async def qr_sheet(p: Viewer):
    """TBL-04: printable A4 sheet, 6 QR cards per page, branded with logo + primary colour."""
    repo = TenantRepo(p)
    tenant = await repo.get_tenant()
    tables = await repo.find("tables", {"active": True}, sort=[("number", 1)])
    logo = get_storage().get(tenant["logo_key"]) if tenant.get("logo_key") else None
    pdf = render_qr_sheet(tenant["name"], tenant.get("primary_color", "#D35400"), logo,
                          [(table_label(t), qr_url(tenant["slug"], t["qr_token"])) for t in tables])
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{tenant["slug"]}-table-qr-codes.pdf"', "Cache-Control": "no-store"})


def render_qr_sheet(name: str, color: str, logo: bytes | None, cards: list[tuple[str, str]]) -> bytes:
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setTitle(f"{name} – table QR codes")
    width, height = A4
    cols, rows, margin = 2, 3, 30
    cw, ch = (width - 2 * margin) / cols, (height - 2 * margin) / rows
    brand = HexColor(color)
    logo_img = ImageReader(BytesIO(logo)) if logo else None
    for i, (label, url) in enumerate(cards):
        if i and i % (cols * rows) == 0:
            c.showPage()
        k = i % (cols * rows)
        x, y = margin + (k % cols) * cw, height - margin - (k // cols + 1) * ch
        c.setStrokeColor(brand)
        c.setLineWidth(2)
        c.roundRect(x + 8, y + 8, cw - 16, ch - 16, 12)
        c.setFillColor(brand)
        c.rect(x + 8, y + ch - 52, cw - 16, 44, fill=1, stroke=0)
        text_x = x + 20
        if logo_img:
            c.drawImage(logo_img, x + 16, y + ch - 48, 36, 36, mask="auto", preserveAspectRatio=True)
            text_x = x + 60
        c.setFillColor(white)
        c.setFont("Helvetica-Bold", 15)
        c.drawString(text_x, y + ch - 35, name[:28])
        qr = QrCodeWidget(url, barLevel="M")
        x0, y0, x1, y1 = qr.getBounds()
        size = 150
        d = Drawing(size, size, transform=[size / (x1 - x0), 0, 0, size / (y1 - y0), 0, 0])
        d.add(qr)
        renderPDF.draw(d, c, x + (cw - size) / 2, y + 62)
        c.setFillColor(black)
        c.setFont("Helvetica-Bold", 18)
        c.drawCentredString(x + cw / 2, y + 40, label[:30])
        c.setFont("Helvetica", 9)
        c.drawCentredString(x + cw / 2, y + 24, "Scan with your phone camera to see the menu and order")
    if not cards:
        c.setFont("Helvetica", 14)
        c.drawString(margin, height - margin - 20, "No active tables.")
    c.save()
    return buf.getvalue()


@router.get("/public/resolve")
@limiter.limit(settings.public_rate_limit, key_func=ip_table_key)
async def public_resolve(request: Request, slug: Annotated[str, Query(max_length=60)], t: Annotated[str, Query(max_length=64)]):
    """Customer QR landing check (TBL-03/05/06/07). No login, rate-limited. Every failure (unknown restaurant,
    invalid / rotated / inactive token, suspended tenant) gets the same generic 404, so nothing leaks."""
    tenant, table, _ = await resolve(request, slug, t, lookup=True)
    return {
        "restaurant": {"name": tenant["name"], "slug": tenant["slug"], "logo_url": public_url(tenant.get("logo_key")),
                       "primary_color": tenant.get("primary_color"), "theme_preset": tenant.get("theme_preset"),
                       "font": tenant.get("font", "system")},
        "table": {"number": table["number"], "name": table.get("name")},
    }
