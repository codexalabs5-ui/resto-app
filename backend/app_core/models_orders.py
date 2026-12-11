"""Milestones 3-4 request/response models: customer menu and orders, tickets, billing order view."""
from datetime import datetime, timezone
from typing import Annotated, Literal, Optional

from pydantic import AfterValidator, BaseModel, Field, StrictBool, StrictInt, StringConstraints

from .themes import ResolvedTheme  # noqa: E402

TicketStatus = Literal["new", "preparing", "ready", "served"]
# Mongo returns naive UTC datetimes; mark them UTC so clients don't read them as local time.
Utc = Annotated[datetime, AfterValidator(lambda d: d if d.tzinfo else d.replace(tzinfo=timezone.utc))]


# ---- customer input (prices are never accepted from the client; unknown fields are ignored) ----
class LineIn(BaseModel):
    item_id: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    qty: Annotated[StrictInt, Field(ge=1, le=20)]
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=140)] = ""


class LocationIn(BaseModel):
    """Used once for the distance check, then dropped (never stored)."""
    latitude: Annotated[float, Field(ge=-90, le=90)]
    longitude: Annotated[float, Field(ge=-180, le=180)]
    accuracy_m: Annotated[float, Field(ge=0, le=100_000)]


MemberName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=30)]


class PublicOrderIn(BaseModel):
    """Unknown fields (prices, "verified", "role", ...) are ignored: the server decides all of them."""
    idempotency_key: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{8,64}$")]
    items: Annotated[list[LineIn], Field(min_length=1, max_length=50)]
    name: Optional[MemberName] = None  # required for the first order from a device
    location: Optional[LocationIn] = None  # absent = permission denied / unavailable
    pay_first: StrictBool = False  # PAY-01: UPI now (pay first) instead of paying at the end


class RetryIn(BaseModel):
    idempotency_key: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{8,64}$")]


class JoinIn(BaseModel):
    name: MemberName


class CodeIn(BaseModel):
    code: Annotated[str, StringConstraints(pattern=r"^\d{4}$")]


class RejectIn(BaseModel):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=140)]


class HostIn(BaseModel):
    member_id: Annotated[str, StringConstraints(max_length=64)]


# ---- public menu ----
class PublicRestaurant(BaseModel):
    name: str
    slug: str
    logo_url: Optional[str] = None
    primary_color: Optional[str] = None
    theme_preset: Optional[str] = None
    font: str = "system"
    payment_options: list[Literal["UPI_NOW", "PAY_LATER"]]  # the customer only sees the enabled options
    theme: ResolvedTheme


class PublicTable(BaseModel):
    number: int
    name: Optional[str] = None


class PublicCategory(BaseModel):
    id: str
    name: str


class PublicItem(BaseModel):
    id: str
    name: str
    description: str
    category_id: str
    price_paise: int
    tax_rate: int
    price_with_tax_paise: int
    is_veg: bool
    available: bool
    image_url: Optional[str] = None


class PublicMenu(BaseModel):
    restaurant: PublicRestaurant
    table: PublicTable
    categories: list[PublicCategory]
    items: list[PublicItem]


# ---- orders / tickets ----
class OrderLineOut(BaseModel):
    item_id: str
    name: str
    qty: int
    note: str
    is_veg: bool
    price_paise: int
    tax_rate: int
    subtotal_paise: int
    tax_paise: int
    total_paise: int
    cancelled: bool = False
    cancel_reason: Optional[str] = None


class TicketLineOut(BaseModel):
    name: str
    qty: int
    note: str
    is_veg: bool
    cancelled: bool = False


class TicketBrief(BaseModel):
    id: str
    number: int
    counter_name: str
    status: TicketStatus
    lines: list[TicketLineOut]


OrderState = Literal["RELEASED", "AWAITING_CONFIRMATION", "REJECTED", "CANCELLED", "PENDING_PAYMENT", "PAYMENT_HOLD"]


class OrderOut(BaseModel):
    id: str
    number: int
    table_number: int
    created_at: Utc
    state: OrderState = "RELEASED"
    reject_reason: Optional[str] = None
    member_id: Optional[str] = None
    member_name: Optional[str] = None
    status: TicketStatus  # the least advanced of its tickets
    lines: list[OrderLineOut]
    subtotal_paise: int
    tax_paise: int
    total_paise: int
    tickets: list[TicketBrief]
    pay_first: bool = False
    payment_id: Optional[str] = None
    payment_status: Optional[Literal["CREATED", "PAID", "FAILED", "EXPIRED"]] = None
    payment_flag: Optional[str] = None
    presence_ok: Optional[bool] = None
    cancel_reason: Optional[str] = None


class PaymentBrief(BaseModel):
    id: str
    status: Literal["CREATED", "PAID", "FAILED", "EXPIRED", "SUPERSEDED"]
    amount_paise: int
    redirect_url: str
    expires_at: Utc
    order_state: Optional[str] = None
    flag: Optional[str] = None


class PlacedOrderOut(OrderOut):
    device_token: str  # keep for this table session; later orders from this device skip checks already passed
    payment: Optional[PaymentBrief] = None  # pay-first: open redirect_url to pay


class PersonTotal(BaseModel):
    member_id: str
    name: str
    total_paise: int


class MemberOut(BaseModel):
    id: str
    name: str
    role: Literal["HOST", "GUEST"]
    status: Literal["PENDING", "APPROVED", "DECLINED", "REMOVED"]
    presence_ok: bool = False
    code_locked: bool = False
    requested_at: Optional[Utc] = None


class HostView(BaseModel):
    pending: list[MemberOut]
    members: list[MemberOut]
    join_code_expires_at: Optional[Utc] = None


class TableState(BaseModel):
    table: "PublicTable"
    session_open: bool
    host_name: Optional[str] = None
    me: Optional[MemberOut] = None
    can_order: bool
    needs_name: bool
    needs_location: bool
    blocked: Optional[str] = None  # join_required | pending | declined | removed
    host: Optional[HostView] = None


class JoinOut(BaseModel):
    device_token: Optional[str] = None  # only on the first request from a device
    me: MemberOut


class JoinCodeOut(BaseModel):
    code: str
    expires_at: Utc


class CustomerOrders(BaseModel):
    table: PublicTable
    session_open: bool
    session_total_paise: int
    per_person: list[PersonTotal]
    orders: list[OrderOut]


class TicketOut(BaseModel):
    id: str
    number: int
    order_number: int
    table_number: int
    counter_id: str
    counter_name: str
    status: TicketStatus
    lines: list[TicketLineOut]
    created_at: Utc
    updated_at: Utc


class TicketPatch(BaseModel):
    status: TicketStatus


class SessionOut(BaseModel):
    id: str
    table_number: int
    status: Literal["open", "expired", "correcting"]  # correcting = its bill was voided; re-issue pending
    expired: bool  # flagged to billing: past the tenant's session expiry, still unbilled
    opened_at: Utc
    expires_at: Utc
    total_paise: int  # released orders only
    per_person: list[PersonTotal]
    members: list[MemberOut]
    orders: list[OrderOut]


class JoinRequestOut(MemberOut):
    session_id: str
    table_number: int
    host_name: Optional[str] = None
    reason: Literal["timeout", "host_away"]


class QueueOut(BaseModel):
    orders: list[OrderOut]
    join_requests: list[JoinRequestOut]


class CancelIn(BaseModel):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=140)]


class Decision(BaseModel):
    already_handled: bool


PresenceMode = Literal["OFF", "GEOFENCE_THEN_STAFF", "STAFF_ALWAYS"]


class OrderingSettingsIn(BaseModel):
    """Partial update: only the fields sent are changed."""
    session_expiry_minutes: Optional[Annotated[StrictInt, Field(ge=30, le=1440)]] = None
    presence_mode: Optional[PresenceMode] = None
    presence_radius_m: Optional[Annotated[StrictInt, Field(ge=30, le=500)]] = None
    latitude: Optional[Annotated[float, Field(ge=-90, le=90)]] = None
    longitude: Optional[Annotated[float, Field(ge=-180, le=180)]] = None
    service_charge_bps: Optional[Annotated[StrictInt, Field(ge=0, le=2000)]] = None  # 500 = 5%
    service_charge_taxable: Optional[StrictBool] = None
    payment_mode: Optional[Literal["UPI_ONLY", "PAY_LATER_ONLY", "BOTH"]] = None
    payment_expiry_minutes: Optional[Annotated[StrictInt, Field(ge=2, le=60)]] = None


class OrderingSettings(BaseModel):
    session_expiry_minutes: int
    presence_mode: PresenceMode
    presence_radius_m: int
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    service_charge_bps: int = 0
    service_charge_taxable: bool = False
    payment_mode: Literal["UPI_ONLY", "PAY_LATER_ONLY", "BOTH"] = "BOTH"
    payment_expiry_minutes: int = 10
