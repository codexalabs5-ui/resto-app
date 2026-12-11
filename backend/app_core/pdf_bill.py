"""Branded bill PDF (BIL-*) with reportlab: logo, restaurant name, bill number, table, date/time (IST),
itemised lines with GST, totals, payments and per-person subtotals, in the colours of the theme resolver
(snapshotted on the bill when it was issued)."""
from io import BytesIO
from typing import Optional
from zoneinfo import ZoneInfo

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from .money import format_inr
from .presence import aware

IST = ZoneInfo("Asia/Kolkata")  # D-35: bills show Indian Standard Time
DEFAULT_COLOR = "#D35400"
W, H = A4
M = 40  # margin


def render_bill(bill: dict, logo: Optional[bytes]) -> bytes:
    theme = (bill["restaurant"].get("theme") or {}).get("colors") or {}
    brand = HexColor(theme.get("primary") or bill["restaurant"].get("primary_color") or DEFAULT_COLOR)
    on_brand = HexColor(theme.get("on_primary") or "#FFFFFF")
    accent = HexColor(theme.get("accent") or theme.get("primary") or bill["restaurant"].get("primary_color") or DEFAULT_COLOR)
    ink = HexColor(theme.get("text") or "#222222")
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=A4, pageCompression=0)
    c.setTitle(f"Bill {bill['number']} - {bill['restaurant']['name']}")

    def header() -> float:
        c.setFillColor(brand)
        c.rect(0, H - 110, W, 110, stroke=0, fill=1)
        x = M
        if logo:
            try:
                c.drawImage(ImageReader(BytesIO(logo)), M, H - 95, 80, 80, preserveAspectRatio=True, mask="auto")
                x = M + 95
            except Exception:  # unreadable image: bill still renders
                pass
        c.setFillColor(on_brand)
        c.setFont("Helvetica-Bold", 22)
        c.drawString(x, H - 50, bill["restaurant"]["name"][:40])
        c.setFont("Helvetica", 11)
        when = aware(bill["issued_at"]).astimezone(IST).strftime("%d %b %Y, %I:%M %p IST")
        c.drawString(x, H - 70, f"Bill #{bill['number']}   ·   Table {bill['table_number']}   ·   {when}")
        if bill["status"] == "VOID":
            c.setFont("Helvetica-Bold", 14)
            c.drawRightString(W - M, H - 50, "VOID")
        return H - 140

    y = header()

    def need(h: float) -> None:
        nonlocal y
        if y - h < M:
            c.showPage()
            y = header()

    def row(cols: list[tuple[float, str, str]], bold: bool = False, size: int = 10) -> None:
        nonlocal y
        need(16)
        c.setFillColor(ink)
        c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        for x, text, align in cols:
            (c.drawRightString if align == "r" else c.drawString)(x, y, text)
        y -= 16

    def rule() -> None:
        nonlocal y
        c.setStrokeColor(accent)
        c.setLineWidth(1)
        c.line(M, y + 10, W - M, y + 10)
        y -= 6

    cols = lambda a, b, q, p, g, t: [(M, a, "l"), (M + 250, b, "l"), (M + 330, q, "r"), (M + 400, p, "r"), (M + 445, g, "r"), (W - M, t, "r")]  # noqa: E731
    row(cols("Item", "Ordered by", "Qty", "Price", "GST", "Amount"), bold=True)
    rule()
    for ln in bill["lines"]:
        row(cols(ln["name"][:38], (ln.get("member_name") or "")[:14], str(ln["qty"]), format_inr(ln["price_paise"]),
                 f"{ln['tax_rate']}%", format_inr(ln["total_paise"])))
    rule()
    right = lambda label, value, bold=False: row([(M + 300, label, "l"), (W - M, value, "r")], bold=bold)  # noqa: E731
    right("Items subtotal", format_inr(bill["items_subtotal_paise"]))
    for t in bill["tax_breakdown"]:
        right(f"GST {t['rate']}% on {format_inr(t['taxable_paise'])}", format_inr(t["tax_paise"]))
    if bill["service_charge_paise"]:
        bps = bill["service_charge_bps"]
        right(f"Service charge {bps // 100}.{bps % 100:02d}%", format_inr(bill["service_charge_paise"]))
    if bill.get("service_charge_tax_paise"):
        right(f"GST {bill['service_charge_tax_rate']}% on service charge", format_inr(bill["service_charge_tax_paise"]))
    right("Round off", format_inr(bill["round_off_paise"]))
    need(30)
    c.setFillColor(brand)
    c.rect(M + 290, y - 6, W - 2 * M - 290, 22, stroke=0, fill=1)
    c.setFillColor(on_brand)
    c.setFont("Helvetica-Bold", 13)
    c.drawString(M + 300, y, "Total")
    c.drawRightString(W - M - 6, y, format_inr(bill["total_paise"]))
    y -= 30
    for p in bill["payments"]:
        label = "Paid online (UPI, at order)" if p.get("online_payment_id") else f"Paid ({p['method'].title()})"
        right(label, format_inr(p["amount_paise"]))
    for r in bill.get("refunds", []):
        right(f"Refund: {r['reason'][:22]}", format_inr(-r["amount_paise"]))
    right("Paid", format_inr(bill["paid_paise"]))
    right("Balance", format_inr(bill["balance_paise"]), bold=True)

    if len(bill["per_person"]) > 1:
        y -= 10
        row([(M, "Per person (incl. GST, service charge and round-off)", "l")], bold=True)
        rule()
        for p in bill["per_person"]:
            paid = f"  (paid {format_inr(p['prepaid_paise'])})" if p.get("prepaid_paise") else ""
            row([(M, p["name"][:30] + paid, "l"), (W - M, format_inr(p["total_paise"]), "r")])
    y -= 14
    row([(M, "Thank you for dining with us.", "l")], size=9)
    c.showPage()
    c.save()
    return buf.getvalue()
