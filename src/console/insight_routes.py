"""Register the Inzicht page, its telemetry API and document checks together."""

from collections.abc import Callable

from fastapi import FastAPI, Request

from src.settings.insight_v1 import install_insight_routes
from src.settings.view_check import install as install_view_checks
from src.telemetry.routes import install_telemetry_routes


def install_insight_workspace(
    app: FastAPI,
    state,
    *,
    require_account: Callable[[Request], dict],
    render_page: Callable[..., str],
    nav: Callable[..., str],
) -> None:
    install_telemetry_routes(app, require_account=require_account)
    install_insight_routes(app, state, require_account=require_account, render_page=render_page, nav=nav)
    install_view_checks(app, state, require_account, render_page, nav)
