"""
ui/components — Modular Streamlit UI components.
"""
from ui.components.filters import init_app_state, render_filter_bar
from ui.components.kpis import render_kpi_strip
from ui.components.catalog import render_catalog
from ui.components.insights import render_market_insights
from ui.components.detail import render_product_detail
from ui.components.ml_view import render_ml_view

__all__ = [
    "init_app_state",
    "render_filter_bar",
    "render_kpi_strip",
    "render_catalog",
    "render_market_insights",
    "render_product_detail",
    "render_ml_view",
]
