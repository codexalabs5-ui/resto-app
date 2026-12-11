"""Milestone 5 models: bills, payments, share links (BIL-*, PAY-*)."""
from typing import Annotated, Literal, Optional

from pydantic import BaseModel, Field, StrictInt, StringConstraints

from .models_orders import Utc

Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=140)]


class CompleteIn(BaseModel):
    session_id: Annotated[str, StringConstraints(max_length=64)]


class VoidIn(BaseModel):
    reason: Reason


class PaymentIn(BaseModel):
    method: Literal["CASH", "UPI", "CARD"]
    amount_paise: Annotated[StrictInt, Field(gt=0)]
    reference: Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)] = ""


class RefundIn(BaseModel):
    amount_paise: Annotated[StrictInt, Field(gt=0)]
    reason: Reason


class ReasonIn(BaseModel):
    reason: Reason


class ShareIn(BaseModel):
    phone: Optional[Annotated[str, StringConstraints(pattern=r"^\+?[0-9 ]{10,16}$")]] = None  # used for the links only, never stored


class BillLine(BaseModel):
    order_number: int
    name: str
    qty: int
    price_paise: int
    tax_rate: int
    subtotal_paise: int
    tax_paise: int
    total_paise: int
    member_name: Optional[str] = None


class TaxRow(BaseModel):
    rate: int
    taxable_paise: int
    tax_paise: int


class PersonShare(BaseModel):
    member_id: Optional[str] = None
    name: str
    items_paise: int  # their lines incl. GST
    service_charge_paise: int
    service_charge_tax_paise: int = 0
    round_off_paise: int
    total_paise: int
    prepaid_paise: int = 0  # their pay-first UPI payments already credited (net of refunds)


class Payment(BaseModel):
    method: str
    amount_paise: int
    reference: str = ""
    recorded_at: Utc
    recorded_by: Optional[str] = None
    refunded_paise: int = 0
    online_payment_id: Optional[str] = None  # set for pay-first UPI payments credited from the order


class Refund(BaseModel):
    payment_index: int
    amount_paise: int
    reason: str
    at: Utc
    by: Optional[str] = None


class BillOut(BaseModel):
    id: str
    number: int
    session_id: str
    table_number: int
    status: Literal["ISSUED", "VOID"]
    lines: list[BillLine]
    tax_breakdown: list[TaxRow]
    items_subtotal_paise: int
    tax_paise: int
    service_charge_bps: int
    service_charge_paise: int
    service_charge_taxable: bool = False
    service_charge_tax_rate: int = 0
    service_charge_tax_paise: int = 0
    round_off_paise: int
    total_paise: int
    paid_paise: int
    balance_paise: int  # negative = refund due (e.g. prepaid more than a rounded-down total)
    payments: list[Payment]
    refunds: list[Refund] = []
    per_person: list[PersonShare]
    issued_at: Utc
    replaces_bill_id: Optional[str] = None
    replaced_by_bill_id: Optional[str] = None
    void_reason: Optional[str] = None
    already_completed: bool = False


class OnlinePaymentOut(BaseModel):
    id: str
    order_id: str
    order_number: int
    table_number: int
    member_name: Optional[str] = None
    amount_paise: int
    received_paise: int
    refunded_paise: int
    status: str
    flag: Optional[str] = None
    resolved: bool
    provider_ref: str
    created_at: Utc
    expires_at: Utc
    paid_at: Optional[Utc] = None


class ShareOut(BaseModel):
    url: str
    expires_at: Utc
    text: str
    whatsapp_url: str
    sms_url: str
