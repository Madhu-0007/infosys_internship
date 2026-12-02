"""
ui/components/catalog.py — Paginated product cards and interactive comparison table.
"""
from typing import Dict
import pandas as pd
import streamlit as st

from core.data_loader import make_amazon_search_url

CARDS_PER_PAGE = 12


def _toggle_watchlist(row_key: str) -> None:
    wl = st.session_state.setdefault("watchlist", set())
    if row_key in wl:
        wl.remove(row_key)
    else:
        wl.add(row_key)


def _select_product(row_key: str) -> None:
    st.session_state["selected_row_key"] = row_key


def _format_price(val: object) -> str:
    if val is None or pd.isna(val) or float(val) <= 0:
        return "—"
    return f"₹{float(val):,.0f}"


def _format_platform_meta(disc: object, rating: object) -> str:
    parts = []
    if disc is not None and pd.notna(disc) and float(disc) > 0:
        parts.append(f"{float(disc):.0f}% off")
    if rating is not None and pd.notna(rating) and float(rating) > 0:
        parts.append(f"★ {float(rating):.1f}")
    return " · ".join(parts) if parts else "No rating"


def _render_product_card(row: Dict) -> None:
    row_key = str(row["row_key"])
    pname = str(row["product_name"])
    brand = str(row["brand"])
    cat_lbl = str(row["category_label"])
    specs = str(row.get("specs_text") or "")
    fk_price = row.get("fk_price")
    az_price = row.get("az_price")
    cheaper = str(row.get("cheaper_store") or "")
    abs_diff = float(row.get("abs_diff") or 0.0)
    pct_diff = float(row.get("pct_diff") or 0.0)
    fk_url = str(row.get("fk_url") or "")
    az_search_url = make_amazon_search_url(pname, str(row.get("az_url") or ""))
    has_az_price = pd.notna(az_price) and float(az_price) > 0
    is_starred = row_key in st.session_state.get("watchlist", set())

    with st.container(border=True, height="stretch"):
        # Top badge + watchlist row
        with st.container(horizontal=True, horizontal_alignment="distribute", vertical_alignment="center"):
            if cheaper == "Amazon" and abs_diff > 0:
                winner_badge = f":green-badge[Amazon -₹{abs_diff:,.0f}]"
            elif cheaper == "Flipkart" and abs_diff > 0:
                winner_badge = f":green-badge[Flipkart -₹{abs_diff:,.0f}]"
            elif cheaper == "Parity":
                winner_badge = ":orange-badge[Parity]"
            else:
                winner_badge = ":gray-badge[Flipkart]"
            st.markdown(f":blue-badge[{brand}] :gray-badge[{cat_lbl}] {winner_badge}")
            st.button(
                "Saved" if is_starred else "Save",
                icon=":material/star:" if is_starred else ":material/star_border:",
                key=f"star_{row_key}",
                type="tertiary",
                on_click=_toggle_watchlist,
                args=(row_key,),
            )

        # Product title & extracted specs
        short_title = pname if len(pname) <= 68 else pname[:65].rstrip() + "..."
        st.markdown(f"**{short_title}**", help=pname if len(pname) > 68 else None)
        if specs:
            st.caption(specs)

        # Dual-platform prices
        c_fk, c_az = st.columns(2)
        with c_fk:
            with st.container(border=True):
                st.caption("Flipkart" + (" · Cheaper" if cheaper == "Flipkart" else ""))
                st.markdown(f"**{_format_price(fk_price)}**")
                st.caption(_format_platform_meta(row.get("fk_discount"), row.get("fk_rating")))

        with c_az:
            with st.container(border=True):
                st.caption("Amazon" + (" · Cheaper" if cheaper == "Amazon" else ""))
                st.markdown(f"**{_format_price(az_price)}**")
                st.caption(
                    _format_platform_meta(row.get("az_discount"), row.get("az_rating"))
                    if has_az_price
                    else "Not paired"
                )

        if pd.notna(fk_price) and has_az_price and abs_diff > 0:
            st.caption(f"{cheaper} saves ₹{abs_diff:,.0f} ({pct_diff:.1f}%)")
        elif cheaper == "Parity":
            st.caption("Identical price on both platforms")
        else:
            st.caption("Single-platform listing · Search Amazon to compare")

        # Actions row
        with st.container(horizontal=True):
            if fk_url.startswith("http"):
                st.link_button("Flipkart", fk_url, icon=":material/open_in_new:")
            st.link_button(
                "Amazon" if has_az_price else "Search Amazon",
                az_search_url,
                icon=":material/open_in_new:",
            )
            st.button(
                "Inspect",
                key=f"inspect_{row_key}",
                icon=":material/analytics:",
                on_click=_select_product,
                args=(row_key,),
            )


def _render_cards_grid(filtered_df: pd.DataFrame) -> None:
    total = len(filtered_df)
    total_pages = max(1, (total + CARDS_PER_PAGE - 1) // CARDS_PER_PAGE)

    grid_slot = st.container()
    page = 1
    if total_pages > 1:
        with st.container(horizontal=True, horizontal_alignment="right", vertical_alignment="center"):
            st.caption(f"Page size: {CARDS_PER_PAGE}")
            page = st.pagination(total_pages, key=f"catalog_page_{total_pages}", persist_state="page")

    page = min(max(1, page), total_pages)
    start = (page - 1) * CARDS_PER_PAGE
    end = start + CARDS_PER_PAGE
    page_rows = filtered_df.iloc[start:end].to_dict("records")

    with grid_slot:
        for idx in range(0, len(page_rows), 3):
            chunk = page_rows[idx : idx + 3]
            cols = st.columns(3)
            for c_idx, row in enumerate(chunk):
                with cols[c_idx]:
                    _render_product_card(row)


def _render_table_view(filtered_df: pd.DataFrame) -> None:
    table_df = filtered_df.copy()
    table_df["discount_ratio"] = (table_df["best_discount"].fillna(0.0) / 100.0).clip(0.0, 1.0)
    table_df["az_link"] = [
        make_amazon_search_url(n, u) if pd.notna(p) else ""
        for n, u, p in zip(table_df["product_name"], table_df["az_url"], table_df["az_price"])
    ]

    selection = st.dataframe(
        table_df,
        hide_index=True,
        on_select="rerun",
        selection_mode="single-row",
        key="catalog_table",
        column_order=[
            "product_name",
            "brand",
            "category_label",
            "fk_price",
            "az_price",
            "abs_diff",
            "cheaper_store",
            "discount_ratio",
            "fk_url",
            "az_link",
        ],
        column_config={
            "product_name": st.column_config.TextColumn("Product (select row to inspect)", width="large"),
            "brand": st.column_config.TextColumn("Brand", width="small"),
            "category_label": st.column_config.TextColumn("Category", width="small"),
            "fk_price": st.column_config.NumberColumn("Flipkart", format="₹%,.0f"),
            "az_price": st.column_config.NumberColumn("Amazon", format="₹%,.0f"),
            "abs_diff": st.column_config.NumberColumn("Savings", format="₹%,.0f"),
            "cheaper_store": st.column_config.TextColumn("Cheaper store", width="small"),
            "discount_ratio": st.column_config.ProgressColumn("Max discount", min_value=0.0, max_value=1.0, format="percent"),
            "fk_url": st.column_config.LinkColumn("Flipkart", display_text="Open"),
            "az_link": st.column_config.LinkColumn("Amazon", display_text="Open"),
        },
    )

    if selection.selection.rows:
        sel_idx = selection.selection.rows[0]
        if 0 <= sel_idx < len(table_df):
            sel_row = table_df.iloc[sel_idx]
            sel_key = str(sel_row["row_key"])
            with st.container(border=True):
                c1, c2 = st.columns([3, 1.2], vertical_alignment="center")
                with c1:
                    st.markdown(f"**{sel_row['product_name']}**")
                    st.caption(
                        f"Flipkart: {_format_price(sel_row['fk_price'])} · "
                        f"Amazon: {_format_price(sel_row['az_price'])} · "
                        f"Best: {sel_row['cheaper_store']}"
                    )
                with c2:
                    st.button(
                        "Inspect product detail",
                        type="primary",
                        icon=":material/analytics:",
                        key=f"tbl_inspect_{sel_key}",
                        on_click=_select_product,
                        args=(sel_key,),
                        width="stretch",
                    )


def render_catalog(filtered_df: pd.DataFrame) -> None:
    """Renders the interactive product catalog in Card or Table mode."""
    if filtered_df.empty:
        st.info("No products match the active filters. Try clearing your search or adjusting filters.")
        return

    with st.container(horizontal=True, horizontal_alignment="distribute", vertical_alignment="center"):
        st.markdown(f"**Showing {len(filtered_df):,} products**")
        view_mode = st.segmented_control(
            "View mode",
            options=[":material/grid_view: Cards", ":material/table: Table"],
            default=":material/grid_view: Cards",
            label_visibility="collapsed",
            key="catalog_view_mode",
            persist_state="page",
        )

    if view_mode and "Table" in view_mode:
        _render_table_view(filtered_df)
    else:
        _render_cards_grid(filtered_df)
