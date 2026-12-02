"""
ui — Streamlit presentation layer for Competitor Price Intelligence.
"""
from ui.charts import (
    chart_platform_spread,
    chart_group_average_prices,
    chart_price_distribution,
    chart_winner_by_category,
    chart_price_history,
    chart_sentiment_breakdown,
    chart_ml_benchmark,
)
from ui.components import (
    init_app_state,
    render_filter_bar,
    render_kpi_strip,
    render_catalog,
    render_market_insights,
    render_product_detail,
    render_ml_view,
)

__all__ = [
    "chart_platform_spread",
    "chart_group_average_prices",
    "chart_price_distribution",
    "chart_winner_by_category",
    "chart_price_history",
    "chart_sentiment_breakdown",
    "chart_ml_benchmark",
    "init_app_state",
    "render_filter_bar",
    "render_kpi_strip",
    "render_catalog",
    "render_market_insights",
    "render_product_detail",
    "render_ml_view",
]
