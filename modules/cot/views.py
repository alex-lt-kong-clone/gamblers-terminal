"""FastAPI router for the CFTC COT module: dashboard + JSON API."""

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

from core.module import make_templates

from . import cache, config

SLUG = "cot"

router = APIRouter()
templates = make_templates(__file__)


@router.get("/", include_in_schema=False)
def dashboard(request: Request) -> HTMLResponse:
    contracts = [{"key": k, "name": name, "index": idx} for k, _, name, _, idx in config.CONTRACTS]
    return templates.TemplateResponse(
        request,
        "dashboard.html",
        {"api_base": f"/{SLUG}/api", "contracts": contracts, "extreme_z": config.EXTREME_Z, **cache.get()},
    )


@router.get("/api/data", response_model=None)
def api_data() -> dict[str, object]:
    return cache.get()


@router.post("/api/refresh", response_model=None)
def api_refresh() -> dict[str, object]:
    try:
        return cache.refresh()
    except cache.Busy:
        raise HTTPException(status_code=409, detail="refresh already in progress") from None
