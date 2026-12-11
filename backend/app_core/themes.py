"""Theme foundation (TEN-03/04): versioned theme definitions that are data only, and ONE resolver that feeds
the customer menu, the staff dashboards and the bill PDF.

Definitions are validated with Pydantic: unknown keys are ignored, invalid values are rejected. Every value is
constrained (hex colours, fixed font / layout keys, bounded numbers, random public asset names, plain-text names),
so a definition can never carry script, HTML or URLs.
"""
import logging
from typing import Annotated, Literal, Optional

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StringConstraints, ValidationError

from .models import utcnow
from .models_menu import Font, HexColor
from .repository import CatalogRepo, TenantRepo
from .storage import public_url

log = logging.getLogger(__name__)
SCHEMA_VERSION = 1
DEFAULT_THEME = "terracotta"
ThemeId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{1,40}$")]
PlainText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60, pattern=r"^[A-Za-z0-9 .,'&()-]+$")]
AssetName = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{32}\.(png|jpg|webp)$")]  # random public file name
ThemeType = Literal["BASIC", "LAYOUT", "SCENE_3D"]  # SCENE_3D is reserved: accepted in the catalogue, not selectable yet


class _Data(BaseModel):
    model_config = ConfigDict(extra="ignore")


class Colors(_Data):
    primary: HexColor
    on_primary: HexColor = "#FFFFFF"
    background: HexColor = "#F9F9F8"
    surface: HexColor = "#FFFFFF"
    text: HexColor = "#1A1A19"
    muted: HexColor = "#888885"
    accent: HexColor


class Fonts(_Data):
    body: Font = "system"
    heading: Font = "system"


class Radius(_Data):
    sm: Annotated[StrictInt, Field(ge=0, le=24)] = 6
    md: Annotated[StrictInt, Field(ge=0, le=32)] = 12
    lg: Annotated[StrictInt, Field(ge=0, le=48)] = 20


class Spacing(_Data):
    unit: Annotated[StrictInt, Field(ge=2, le=12)] = 8


class Tokens(_Data):
    colors: Colors
    fonts: Fonts = Fonts()
    radius: Radius = Radius()
    spacing: Spacing = Spacing()


class Layout(_Data):
    menu_card: Literal["list", "grid", "compact"] = "list"
    header: Literal["standard", "banner", "centered"] = "standard"


class Assets(_Data):
    header_image: Optional[AssetName] = None


class ThemeDefinition(_Data):
    schema_version: Literal[1]
    id: ThemeId
    name: PlainText
    type: ThemeType
    is_premium: StrictBool = False
    tokens: Tokens
    layout: Layout = Layout()
    assets: Assets = Assets()


# The five M2 presets, migrated to versioned BASIC definitions (same primary colour), plus one premium LAYOUT theme.
PRESET_COLORS = {"terracotta": "#D35400", "forest": "#2C7A4D", "ocean": "#1F6F8B", "berry": "#A23B5B", "charcoal": "#2F3437"}
BUILTIN = [
    ThemeDefinition(schema_version=1, id=k, name=k.title(), type="BASIC", tokens=Tokens(colors=Colors(primary=v, accent=v)))
    for k, v in PRESET_COLORS.items()
] + [ThemeDefinition(
    schema_version=1, id="saffron-gold", name="Saffron Gold", type="LAYOUT", is_premium=True,
    tokens=Tokens(colors=Colors(primary="#9A6B00", background="#FFF8E7", surface="#FFFDF7", text="#2B1D0E", muted="#8A7356", accent="#7A1F1F"),
                  fonts=Fonts(body="serif", heading="serif"), radius=Radius(sm=4, md=16, lg=28)),
    layout=Layout(menu_card="grid", header="banner"),
)]
FALLBACK = BUILTIN[0]


async def install_builtin_themes() -> None:
    """Migration: (re)writes the built-in definitions so the catalogue always has the presets."""
    for t in BUILTIN:
        await CatalogRepo().upsert_theme(t.model_dump())


def parse(doc: Optional[dict]) -> Optional[ThemeDefinition]:
    if not doc:
        return None
    try:
        return ThemeDefinition.model_validate({k: v for k, v in doc.items() if k != "_id"})
    except ValidationError:
        log.warning("invalid theme definition %s ignored", doc.get("id"))
        return None


async def entitled(repo: TenantRepo, theme: ThemeDefinition) -> bool:
    return not theme.is_premium or bool(await repo.find_one("tenant_theme_entitlements", {"theme_id": theme.id}))


async def selectable_theme(repo: TenantRepo, theme_id: str) -> ThemeDefinition:
    """The server refuses unknown, reserved and un-entitled premium themes; free presets are always allowed."""
    theme = parse(await CatalogRepo().get_theme(theme_id))
    if not theme:
        raise HTTPException(status_code=422, detail="Unknown theme")
    if theme.type == "SCENE_3D":
        raise HTTPException(status_code=422, detail="This theme type isn't available yet")
    if not await entitled(repo, theme):
        raise HTTPException(status_code=403, detail="This is a premium theme. Your restaurant doesn't have it yet.")
    return theme


async def resolve(tenant: dict) -> dict:
    """The one resolver: theme definition + tenant overrides (custom primary colour, non-system font)."""
    repo = TenantRepo.for_customer(tenant["_id"])
    theme = parse(await CatalogRepo().get_theme(tenant.get("theme_preset") or DEFAULT_THEME))
    if not theme or theme.type == "SCENE_3D" or not await entitled(repo, theme):
        theme = FALLBACK
    t = theme.tokens
    colors = t.colors.model_dump()
    if tenant.get("primary_color"):
        colors["primary"] = tenant["primary_color"]
    fonts = t.fonts.model_dump()
    if tenant.get("font") and tenant["font"] != "system":
        fonts = {"body": tenant["font"], "heading": tenant["font"]}
    return {"id": theme.id, "name": theme.name, "type": theme.type, "colors": colors, "fonts": fonts,
            "radius": t.radius.model_dump(), "spacing": t.spacing.model_dump(), "layout": theme.layout.model_dump(),
            "assets": {"header_image_url": public_url(theme.assets.header_image)}}


async def grant(repo: TenantRepo, theme_id: str, source: str) -> None:
    if not await repo.find_one("tenant_theme_entitlements", {"theme_id": theme_id}):
        await repo.insert("tenant_theme_entitlements", {"_id": f"{repo.tenant_id}:{theme_id}", "theme_id": theme_id,
                                                        "source": source, "acquired_at": utcnow()})


class ResolvedTheme(BaseModel):
    id: str
    name: str
    type: str
    colors: dict[str, str]
    fonts: dict[str, str]
    radius: dict[str, int]
    spacing: dict[str, int]
    layout: dict[str, str]
    assets: dict[str, Optional[str]]


class ThemeOut(BaseModel):
    id: str
    name: str
    type: str
    is_premium: bool
    entitled: bool
    primary: str
    accent: str
    layout: dict[str, str]
