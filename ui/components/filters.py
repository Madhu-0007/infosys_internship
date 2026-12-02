"""
ui/components/filters.py — Interactive search, category, brand/appliance, price, and sort controls.
"""
import re
from typing import List
import pandas as pd
import streamlit as st

from core.appliances import _APPLIANCE_TYPE_RULES
from core.brands import normalize_str

CATEGORY_OPTIONS: List[str] = ["All", "Mobiles", "Laptops", "Home Appliances"]
_CATEGORY_TO_SLUG = {
    "All": "all",
    "Mobiles": "mobiles",
    "Laptops": "laptops",
    "Home Appliances": "home_appliances",
}
SORT_OPTIONS: List[str] = [
    "Biggest savings",
    "Lowest price",
    "Highest price",
    "Highest discount",
    "Top rated",
    "Name (A–Z)",
]
WINNER_OPTIONS: List[str] = [
    "All listings",
    "Paired (FK vs AZ)",
    "Amazon cheaper",
    "Flipkart cheaper",
    "Parity",
    "Flipkart only",
]


def init_app_state() -> None:
    """Initializes non-widget session state keys once per session."""
    st.session_state.setdefault("watchlist", set())
    st.session_state.setdefault("selected_row_key", None)


def _reset_filters() -> None:
    """Resets all filter widgets cleanly via callback before rerun."""
    for key in [
        "search_query",
        "cat_filter",
        "filter_brands",
        "filter_appliance_types",
        "winner_filter",
        "sort_by",
        "watchlist_only",
        "price_range",
        "catalog_page",
    ]:
        st.session_state.pop(key, None)


def _on_category_change() -> None:
    """Clears category-specific sub-filters and resets pagination when category switches."""
    for key in ["filter_brands", "filter_appliance_types", "price_range", "catalog_page"]:
        st.session_state.pop(key, None)


def _matches_search(row: dict, query: str) -> bool:
    """Word-boundary-safe multi-token search across title, brand, specs, and category."""
    q_norm = normalize_str(query)
    if not q_norm:
        return True

    q_norm = re.sub(r"(\d+)\s*(gb|tb|kg|ton|l|star|rpm|ssd|ram|hz|mp|w)\b", r"\1 \2", q_norm)
    q_clean = re.sub(r"[^a-z0-9\s.]", " ", q_norm)
    tokens = [t for t in q_clean.split() if t]
    if not tokens:
        return True

    cat = str(row.get("category") or "")
    pname = str(row.get("product_name") or "")
    brand = str(row.get("brand") or "")
    specs = str(row.get("specs_text") or "")
    atype = str(row.get("appliance_type") or "")

    corpus = f"{pname} {brand} {specs} {atype} {cat.replace('_', ' ')}".lower()
    corpus = re.sub(r"(\d+)\s*(gb|tb|kg|ton|l|star|rpm|ssd|ram|hz|mp|w)\b", r"\1 \2", corpus)
    if cat == "mobiles":
        corpus += " phone smartphone mobile handset"
    elif cat == "laptops":
        corpus += " laptop notebook pc computer"
    elif cat == "home_appliances":
        corpus += " home appliance"

    corpus_clean = re.sub(r"[^a-z0-9\s.]", " ", corpus)
    corpus_words = set(corpus_clean.split())

    for tok in tokens:
        if tok in corpus_words:
            continue
        if len(tok) >= 3 and tok in corpus_clean:
            continue
        return False
    return True


def render_filter_bar(comp_df: pd.DataFrame) -> pd.DataFrame:
    """Renders interactive filters and returns the filtered and sorted comparison DataFrame."""
    init_app_state()

    with st.container(border=True):
        c_search, c_cat, c_watch = st.columns([2.2, 2.2, 0.9], vertical_alignment="center")

        with c_search:
            search_query = (
                st.text_input(
                    "Search catalog",
                    type="search",
                    placeholder="Search model, brand, or spec (e.g. iPhone 16, Ryzen 5, 1.5 Ton)...",
                    label_visibility="collapsed",
                    key="search_query",
                    persist_state="page",
                )
                or ""
            ).strip()

        with c_cat:
            cat_choice = st.segmented_control(
                "Category",
                options=CATEGORY_OPTIONS,
                default="All",
                label_visibility="collapsed",
                key="cat_filter",
                on_change=_on_category_change,
                persist_state="page",
            )
            selected_cat_label = cat_choice or "All"
            selected_cat_slug = _CATEGORY_TO_SLUG[selected_cat_label]

        with c_watch:
            watch_cnt = len(st.session_state["watchlist"])
            watchlist_only = st.toggle(
                f"Watchlist ({watch_cnt})",
                value=False,
                key="watchlist_only",
                persist_state="page",
            )

        # Slice by category first so sub-filters adapt cleanly
        cat_df = comp_df if selected_cat_slug == "all" else comp_df[comp_df["category"] == selected_cat_slug]

        c_sub, c_win, c_price, c_sort = st.columns([1.8, 1.1, 1.5, 1.1], vertical_alignment="bottom")

        selected_brands: List[str] = []
        selected_types: List[str] = []
        with c_sub:
            if selected_cat_slug == "home_appliances":
                present_types = set(cat_df["appliance_type"].dropna().unique())
                ordered_types = [lbl for lbl, _s, _k in _APPLIANCE_TYPE_RULES if lbl in present_types]
                selected_types = st.multiselect(
                    "Appliance type",
                    options=ordered_types,
                    placeholder="All appliance types",
                    key="filter_appliance_types",
                    persist_state="page",
                )
            else:
                avail_brands = sorted(
                    [b for b in cat_df["brand"].dropna().unique() if str(b).strip()],
                    key=lambda b: str(b).upper(),
                )
                selected_brands = st.multiselect(
                    "Brand",
                    options=avail_brands,
                    placeholder="All brands",
                    key="filter_brands",
                    persist_state="page",
                )

        with c_win:
            winner_filter = st.selectbox(
                "Cheaper platform",
                options=WINNER_OPTIONS,
                index=0,
                key="winner_filter",
                persist_state="page",
            )

        with c_price:
            valid_prices = cat_df["best_price"].dropna()
            if not valid_prices.empty and float(valid_prices.max()) > float(valid_prices.min()):
                p_min = int(valid_prices.min() // 500 * 500)
                p_max = int(((valid_prices.max() // 500) + 1) * 500)
                # Clamp stored range if category switched
                if "price_range" in st.session_state:
                    cur_lo, cur_hi = st.session_state["price_range"]
                    if cur_lo < p_min or cur_hi > p_max or cur_lo > cur_hi:
                        st.session_state.pop("price_range", None)
                price_lo, price_hi = st.slider(
                    "Price range (₹)",
                    min_value=p_min,
                    max_value=p_max,
                    value=(p_min, p_max),
                    step=500,
                    format="₹%d",
                    key="price_range",
                    persist_state="page",
                )
            else:
                p_min, p_max = 0, 0
                price_lo, price_hi = 0, 0

        with c_sort:
            sort_by = st.selectbox(
                "Sort by",
                options=SORT_OPTIONS,
                index=0,
                key="sort_by",
                persist_state="page",
            )

        has_active_filter = bool(
            search_query
            or selected_cat_slug != "all"
            or watchlist_only
            or selected_brands
            or selected_types
            or winner_filter != "All listings"
            or (p_max > p_min and (price_lo > p_min or price_hi < p_max))
        )
        if has_active_filter:
            with st.container(horizontal=True, horizontal_alignment="right"):
                st.button(
                    "Reset filters",
                    icon=":material/restart_alt:",
                    type="tertiary",
                    on_click=_reset_filters,
                    key="btn_reset_filters",
                )

    # Apply filtering
    filtered = cat_df.copy()

    if watchlist_only:
        wl = st.session_state["watchlist"]
        filtered = filtered[filtered["row_key"].isin(wl)]

    if selected_types:
        filtered = filtered[filtered["appliance_type"].isin(selected_types)]

    if selected_brands:
        filtered = filtered[filtered["brand"].isin(selected_brands)]

    if winner_filter == "Paired (FK vs AZ)":
        filtered = filtered[filtered["cheaper_store"].isin(["Amazon", "Flipkart", "Parity"])]
    elif winner_filter == "Amazon cheaper":
        filtered = filtered[filtered["cheaper_store"] == "Amazon"]
    elif winner_filter == "Flipkart cheaper":
        filtered = filtered[filtered["cheaper_store"] == "Flipkart"]
    elif winner_filter == "Parity":
        filtered = filtered[filtered["cheaper_store"] == "Parity"]
    elif winner_filter == "Flipkart only":
        filtered = filtered[filtered["cheaper_store"] == "Flipkart only"]

    if p_max > p_min:
        filtered = filtered[
            (filtered["best_price"] >= price_lo) & (filtered["best_price"] <= price_hi)
        ]

    if search_query:
        # Cross-category fallback when single category yields zero text matches
        mask = filtered.apply(lambda r: _matches_search(r.to_dict(), search_query), axis=1)
        if not mask.any() and selected_cat_slug != "all":
            global_mask = comp_df.apply(lambda r: _matches_search(r.to_dict(), search_query), axis=1)
            if global_mask.any():
                filtered = comp_df[global_mask].copy()
                st.caption(f"No matches in {selected_cat_label}; showing {len(filtered)} results across all categories.")
            else:
                filtered = filtered[mask]
        else:
            filtered = filtered[mask]

    if filtered.empty:
        return filtered

    # Apply sort
    if sort_by == "Biggest savings":
        filtered = filtered.sort_values(["abs_diff", "pct_diff"], ascending=[False, False])
    elif sort_by == "Lowest price":
        filtered = filtered.sort_values("best_price", ascending=True, na_position="last")
    elif sort_by == "Highest price":
        filtered = filtered.sort_values("best_price", ascending=False, na_position="last")
    elif sort_by == "Highest discount":
        filtered = filtered.sort_values("best_discount", ascending=False, na_position="last")
    elif sort_by == "Top rated":
        filtered["_best_rat"] = filtered[["fk_rating", "az_rating"]].max(axis=1)
        filtered = filtered.sort_values("_best_rat", ascending=False, na_position="last").drop(columns=["_best_rat"])
    elif sort_by == "Name (A–Z)":
        filtered = filtered.sort_values("product_name", ascending=True)

    return filtered.reset_index(drop=True)
