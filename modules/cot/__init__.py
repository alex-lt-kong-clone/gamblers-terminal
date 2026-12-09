"""CFTC COT module: exposes MODULE for the host to discover."""

from core.module import Module

from . import cache, views

MODULE = Module(
    slug=views.SLUG,
    name="CFTC COT",
    description="Weekly CFTC TFF Leveraged Funds & Asset Manager positioning in E-mini S&P 500 and Nasdaq-100.",
    router=views.router,
    order=115,
    icon="📊",
    scheduler=cache.scheduler_lifespan,
)
