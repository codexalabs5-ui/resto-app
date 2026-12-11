"""Tenant branding: logo + theme preset with colour and font overrides. TEN-03, TEN-04."""
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException

from .auth import require_roles
from .models import Principal, Role
from .models_menu import BrandingIn, BrandingOut
from .repository import CatalogRepo, TenantRepo
from .storage import public_url
from .themes import ThemeOut, entitled, parse, resolve, selectable_theme

router = APIRouter()
Admin = Annotated[Principal, Depends(require_roles(Role.OWNER, Role.ADMIN))]
Staff = Annotated[Principal, Depends(require_roles(Role.OWNER, Role.ADMIN, Role.BILLING, Role.COUNTER_STAFF))]


async def _themes(repo: TenantRepo) -> list[dict]:
    out = []
    for d in await CatalogRepo().list_themes():
        t = parse(d)
        if t and t.type != "SCENE_3D":
            out.append({"id": t.id, "name": t.name, "type": t.type, "is_premium": t.is_premium, "entitled": await entitled(repo, t),
                        "primary": t.tokens.colors.primary, "accent": t.tokens.colors.accent, "layout": t.layout.model_dump()})
    return out


async def _out(repo: TenantRepo, t: dict) -> BrandingOut:
    theme = await resolve(t)
    return BrandingOut(
        name=t["name"], slug=t["slug"], theme_preset=theme["id"], primary_color=theme["colors"]["primary"],
        font=t.get("font", "system"), logo_key=t.get("logo_key"), logo_url=public_url(t.get("logo_key")),
        presets={x["id"]: x["primary"] for x in await _themes(repo) if x["entitled"]}, theme=theme,
    )


@router.get("/themes", response_model=list[ThemeOut])
async def list_themes(p: Staff):
    """Theme catalogue with this restaurant's entitlement to each (premium themes need one)."""
    return await _themes(TenantRepo(p))


@router.get("/branding", response_model=BrandingOut)
async def get_branding(p: Staff):
    repo = TenantRepo(p)
    return await _out(repo, await repo.get_tenant())


@router.put("/branding", response_model=BrandingOut)
async def put_branding(body: BrandingIn, p: Admin):
    repo = TenantRepo(p)
    if not await repo.owns_file(body.logo_key):
        raise HTTPException(status_code=422, detail="Unknown logo image")
    theme = await selectable_theme(repo, body.theme_preset)  # rejects premium themes without an entitlement
    t = await repo.update_tenant({
        "theme_preset": theme.id,
        "primary_color": body.primary_color or theme.tokens.colors.primary,
        "font": body.font,
        "logo_key": body.logo_key,
    })
    await repo.audit("branding_updated", {"theme_preset": body.theme_preset})
    return await _out(repo, t)
