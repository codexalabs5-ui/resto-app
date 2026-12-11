"""Milestone 2 request/response models: counters, categories, menu items, tables, branding."""
from datetime import datetime
from typing import Annotated, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StringConstraints

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
HexColor = Annotated[str, StringConstraints(pattern=r"^#[0-9A-Fa-f]{6}$")]
Paise = Annotated[StrictInt, Field(ge=0, le=10_000_000)]  # StrictInt: 12.5 or "100" are rejected
TaxRate = Literal[5, 18]

FONTS = ("system", "serif", "rounded", "mono")
Font = Literal["system", "serif", "rounded", "mono"]


class Out(BaseModel):
    model_config = ConfigDict(extra="ignore")


def out(model: type[BaseModel], doc: dict, **extra) -> BaseModel:
    """Map a Mongo document (_id) to an API model (id). Unknown fields are dropped."""
    return model.model_validate({"id": doc["_id"], **{k: v for k, v in doc.items() if k != "_id"}, **extra})


# ---- counters ----
class CounterIn(BaseModel):
    name: Name
    active: StrictBool = True


class CounterPatch(BaseModel):
    name: Optional[Name] = None
    active: Optional[StrictBool] = None


class CounterOut(Out):
    id: str
    name: str
    active: bool


# ---- categories ----
class CategoryIn(BaseModel):
    name: Name
    sort_order: Annotated[StrictInt, Field(ge=0, le=999)] = 0


class CategoryPatch(BaseModel):
    name: Optional[Name] = None
    sort_order: Optional[Annotated[StrictInt, Field(ge=0, le=999)]] = None


class CategoryOut(Out):
    id: str
    name: str
    sort_order: int


# ---- menu items ----
class ItemIn(BaseModel):
    name: Name
    description: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] = ""
    category_id: str
    counter_id: str  # MNU-02: every item must be routed to a counter
    price_paise: Paise
    tax_rate: TaxRate
    is_veg: StrictBool
    available: StrictBool = True
    image_key: Optional[str] = None


class ItemPatch(BaseModel):
    name: Optional[Name] = None
    description: Optional[Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)]] = None
    category_id: Optional[str] = None
    counter_id: Optional[str] = None
    price_paise: Optional[Paise] = None
    tax_rate: Optional[TaxRate] = None
    is_veg: Optional[StrictBool] = None
    available: Optional[StrictBool] = None
    image_key: Optional[str] = None


class ItemOut(Out):
    id: str
    name: str
    description: str
    category_id: str
    counter_id: str
    price_paise: int
    tax_rate: int
    tax_paise: int  # GST on one unit, computed on the server
    price_with_tax_paise: int
    is_veg: bool
    available: bool
    image_key: Optional[str] = None
    image_url: Optional[str] = None


# ---- tables ----
class TableIn(BaseModel):
    number: Annotated[StrictInt, Field(ge=1, le=9999)]
    name: Optional[Annotated[str, StringConstraints(strip_whitespace=True, max_length=40)]] = None
    active: StrictBool = True


class TablePatch(BaseModel):
    number: Optional[Annotated[StrictInt, Field(ge=1, le=9999)]] = None
    name: Optional[Annotated[str, StringConstraints(strip_whitespace=True, max_length=40)]] = None
    active: Optional[StrictBool] = None


class TableOut(Out):
    id: str
    number: int
    name: Optional[str] = None
    active: bool
    qr_url: str
    token_rotated_at: Optional[datetime] = None


# ---- branding ----
class BrandingIn(BaseModel):
    theme_preset: Annotated[str, StringConstraints(max_length=41)]  # a theme id from the catalogue (validated by the server)
    primary_color: Optional[HexColor] = None  # TEN-04: override; None = the theme's primary colour
    font: Font = "system"
    logo_key: Optional[str] = None


class BrandingOut(BaseModel):
    name: str
    slug: str
    theme_preset: str
    primary_color: str
    font: str
    logo_key: Optional[str] = None
    logo_url: Optional[str] = None
    presets: dict[str, str] = {}  # selectable theme ids -> primary colour
    fonts: list[str] = list(FONTS)
    theme: dict  # the resolved theme (same resolver as the customer menu and the bill PDF)


class UploadOut(BaseModel):
    key: str
    url: str
