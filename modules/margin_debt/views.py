"""FastAPI router for the Margin Debt module: dashboard + JSON API."""

from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from . import cache, config

SLUG = "margin-debt"
_HERE = Path(__file__).resolve().parent

router = APIRouter()
templates = Jinja2Templates(directory=str(_HERE / "templates"))


@router.get("/", include_in_schema=False)
def dashboard(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request, "dashboard.html", {"api_base": f"/{SLUG}/api", "hot_yoy": config.HOT_YOY, **cache.get()}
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
