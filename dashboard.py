"""
dashboard.py — Interactive Competitor Price Intelligence Dashboard (Flipkart vs Amazon).
"""
import streamlit as st

from core.data_loader import build_comparison_table, load_market_data
from ui.components import (
    init_app_state,
    render_catalog,
    render_filter_bar,
    render_kpi_strip,
    render_market_insights,
    render_ml_view,
    render_product_detail,
)

st.set_page_config(
    page_title="Competitor Price Intelligence",
    page_icon=":material/monitoring:",
    layout="wide",
    initial_sidebar_state="collapsed",
)


@st.cache_data(ttl=300, show_spinner="Loading market data...")
def get_market_data_cached():
    market_df = load_market_data("all")
    comp_df = build_comparison_table(market_df)
    return market_df, comp_df


init_app_state()
market_df, comp_df = get_market_data_cached()

# Header & Navigation
with st.container(horizontal=True, horizontal_alignment="distribute", vertical_alignment="center"):
    st.markdown("### :material/monitoring: Competitor price intelligence")
    active_view = st.segmented_control(
        "Section",
        options=[
            ":material/storefront: Catalog",
            ":material/analytics: Market insights",
            ":material/psychology: ML price predictor",
        ],
        default=":material/storefront: Catalog",
        label_visibility="collapsed",
        key="active_view",
        persist_state="page",
    )

st.caption("Flipkart vs Amazon price tracking, ML deal evaluation, and market insights across Mobiles, Laptops, and Home Appliances.")

if comp_df.empty:
    st.warning("No product datasets found in `data/`. Run the scraping pipeline to populate product data.")
    st.stop()

current_view = active_view or ":material/storefront: Catalog"

# Detail view takes precedence when user selects a product from Catalog
sel_key = st.session_state.get("selected_row_key")
if sel_key and "Catalog" in current_view:
    sel_match = comp_df[comp_df["row_key"] == sel_key]
    if not sel_match.empty:
        render_product_detail(sel_match.iloc[0].to_dict())
        st.stop()
    st.session_state["selected_row_key"] = None

if "ML price predictor" in current_view:
    render_ml_view(comp_df, market_df)
else:
    filtered_df = render_filter_bar(comp_df)
    render_kpi_strip(filtered_df)
    if "Market insights" in current_view:
        render_market_insights(filtered_df)
    else:
        render_catalog(filtered_df)
