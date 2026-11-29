"""Margin Debt module: exposes MODULE for the host to discover."""

from core.module import Module

from . import cache, views

MODULE = Module(
    slug=views.SLUG,
    name="Margin Debt",
    description="FINRA monthly margin debt and leverage regimes compared with the S&P 500.",
    router=views.router,
    order=110,
    icon="🏦",
    scheduler=cache.scheduler_lifespan,
)
