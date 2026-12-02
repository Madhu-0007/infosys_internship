"""
ui/components/detail.py — Product detail inspection with arbitrage savings, ML valuation, history, and sentiment.
"""
from typing import Optional
import pandas as pd
import streamlit as st

import core.analytics as analytics
from core.brands import category_label
from core.data_loader import load_price_history, make_amazon_search_url
from ui.charts import chart_price_history, chart_sentiment_breakdown


def _clear_selected() -> None:
    st.session_state["selected_row_key"] = None


def _toggle_watchlist(row_key: str) -> None:
    wl = st.session_state.setdefault("watchlist", set())
    if row_key in wl:
        wl.remove(row_key)
    else:
        wl.add(row_key)


def _verdict_badge(verdict: str) -> str:
    v = verdict.upper()
    if "GREAT" in v:
        return f":green-badge[{v}]"
    if "GOOD" in v:
        return f":blue-badge[{v}]"
    if "FAIR" in v:
        return f":orange-badge[{v}]"
    if "OVERPRICED" in v:
        return f":red-badge[{v}]"
    return f":gray-badge[{v}]"


def render_product_detail(row: dict) -> None:
    """Renders detailed competitor analysis for a single selected product."""
    row_key = str(row["row_key"])
    pname = str(row["product_name"])
    cat = str(row["category"])
    cat_lbl = category_label(cat)
    brand = str(row["brand"])
    atype = str(row.get("appliance_type") or "")
    specs = str(row.get("specs_text") or "")

    fk_price = row.get("fk_price")
    az_price = row.get("az_price")
    fk_mrp = row.get("fk_mrp")
    az_mrp = row.get("az_mrp")
    fk_disc = float(row.get("fk_discount") or 0.0)
    az_disc = float(row.get("az_discount") or 0.0)
    fk_rat = row.get("fk_rating")
    az_rat = row.get("az_rating")
    cheaper = str(row.get("cheaper_store") or "")
    abs_diff = float(row.get("abs_diff") or 0.0)
    pct_diff = float(row.get("pct_diff") or 0.0)

    has_fk = pd.notna(fk_price) and float(fk_price) > 0
    has_az = pd.notna(az_price) and float(az_price) > 0
    fk_url = str(row.get("fk_url") or "")
    az_url = make_amazon_search_url(pname, str(row.get("az_url") or ""))
    is_starred = row_key in st.session_state.get("watchlist", set())

    # Top navigation & actions
    with st.container(horizontal=True, horizontal_alignment="distribute", vertical_alignment="center"):
        st.button(
            "Back to catalog",
            icon=":material/arrow_back:",
            key="btn_back_to_catalog",
            on_click=_clear_selected,
        )
        with st.container(horizontal=True):
            st.button(
                "Saved in watchlist" if is_starred else "Add to watchlist",
                icon=":material/star:" if is_starred else ":material/star_border:",
                key=f"detail_star_{row_key}",
                on_click=_toggle_watchlist,
                args=(row_key,),
            )
            if fk_url.startswith("http"):
                st.link_button("Buy on Flipkart", fk_url, icon=":material/open_in_new:")
            st.link_button(
                "Buy on Amazon" if has_az else "Search on Amazon",
                az_url,
                icon=":material/open_in_new:",
            )

    # Header
    badges = f":blue-badge[{brand}] :gray-badge[{cat_lbl}]"
    if atype:
        badges += f" :violet-badge[{atype}]"
    st.markdown(badges)
    st.subheader(pname)
    if specs:
        st.caption(specs)

    # Arbitrage & Price Metrics
    c1, c2, c3 = st.columns(3)
    with c1:
        fk_delta = f"-{fk_disc:.0f}% vs MRP" if fk_disc > 0 else None
        st.metric(
            "Flipkart price",
            f"₹{float(fk_price):,.0f}" if has_fk else "Unavailable",
            delta=fk_delta,
            delta_color="inverse" if fk_delta else "off",
            border=True,
        )
    with c2:
        az_delta = f"-{az_disc:.0f}% vs MRP" if has_az and az_disc > 0 else None
        st.metric(
            "Amazon price",
            f"₹{float(az_price):,.0f}" if has_az else "Not paired",
            delta=az_delta,
            delta_color="inverse" if az_delta else "off",
            border=True,
        )
    with c3:
        if has_fk and has_az and abs_diff > 0:
            st.metric(
                "Best platform",
                cheaper,
                delta=f"Save ₹{abs_diff:,.0f} ({pct_diff:.1f}% lower)",
                delta_color="normal",
                border=True,
            )
        elif cheaper == "Parity":
            st.metric("Best platform", "Parity", delta="Same price on both stores", delta_color="off", border=True)
        else:
            st.metric("Best platform", cheaper, delta="Single-platform listing", delta_color="off", border=True)

    # ML Fair Price Valuation & Deal Assessment
    best_price = row.get("best_price")
    best_source = "amazon" if cheaper == "Amazon" else "flipkart"
    best_rating: Optional[float] = None
    if best_source == "amazon" and pd.notna(az_rat):
        best_rating = float(az_rat)
    elif pd.notna(fk_rat):
        best_rating = float(fk_rat)
    elif pd.notna(az_rat):
        best_rating = float(az_rat)

    if hasattr(analytics, "predict_product_price") and pd.notna(best_price):
        with st.container(border=True):
            pred = analytics.predict_product_price(
                product_name=pname,
                category=cat,
                current_price=float(best_price),
                source=best_source,
                rating=best_rating,
            )
            with st.container(horizontal=True, horizontal_alignment="distribute", vertical_alignment="center"):
                st.markdown("**ML fair price & deal evaluation**")
                st.markdown(_verdict_badge(pred.get("deal_verdict", "PREDICTION ONLY")))

            m1, m2, m3 = st.columns(3)
            with m1:
                st.metric("Best observed price", f"₹{float(best_price):,.0f}")
            with m2:
                st.metric("ML predicted fair price", f"₹{float(pred['predicted_price']):,.0f}")
            with m3:
                d_pct = pred.get("delta_pct")
                d_amt = pred.get("delta_amount")
                if d_pct is not None and d_amt is not None:
                    d_amt_f = float(d_amt)
                    d_sign = "+" if d_amt_f >= 0 else "-"
                    st.metric(
                        "Price vs fair estimate",
                        f"{d_pct:+.1f}%",
                        delta=f"{d_sign}₹{abs(d_amt_f):,.0f}",
                        delta_color="normal",
                    )
                else:
                    st.metric("Price vs fair estimate", "—")

            st.caption(f"{pred.get('deal_explanation', '')} · Model: `{pred.get('model_name', 'ML')}`")

            if hasattr(analytics, "evaluate_deal") and has_fk:
                active_mrp = float(az_mrp) if (best_source == "amazon" and pd.notna(az_mrp)) else (float(fk_mrp) if pd.notna(fk_mrp) else 0.0)
                deal = analytics.evaluate_deal(
                    fk_price=float(fk_price),
                    az_price=float(az_price) if has_az else None,
                    predicted_price=float(pred["predicted_price"]),
                    mrp=active_mrp,
                )
                if deal.get("explanation"):
                    st.info(deal["explanation"], icon=":material/local_offer:")

    # Observed Price History + Review Sentiment
    c_hist, c_sent = st.columns(2)

    with c_hist:
        with st.container(border=True):
            st.markdown("**Observed price history**")
            pid = str(row.get("fk_product_id") or row.get("az_product_id") or "")
            hist_df = load_price_history(product_id=pid if pid else None, product_name=pname)
            if hist_df.empty and pid:
                hist_df = load_price_history(product_name=pname)

            has_multi_point = (
                not hist_df.empty
                and "source" in hist_df.columns
                and "scraped_at" in hist_df.columns
                and (hist_df.groupby("source")["scraped_at"].nunique() >= 2).any()
            )
            if has_multi_point:
                h_chart = chart_price_history(hist_df)
                if h_chart is not None:
                    st.altair_chart(h_chart)
            elif not hist_df.empty:
                snap_cols = [c for c in ["source", "price", "mrp", "discount", "scraped_at"] if c in hist_df.columns]
                st.dataframe(
                    hist_df[snap_cols],
                    hide_index=True,
                    column_config={
                        "price": st.column_config.NumberColumn("Price", format="₹%,.0f"),
                        "mrp": st.column_config.NumberColumn("MRP", format="₹%,.0f"),
                        "discount": st.column_config.NumberColumn("Discount", format="%.0f%%"),
                        "scraped_at": st.column_config.DatetimeColumn("Observed", format="YYYY-MM-DD HH:mm"),
                    },
                )
                st.caption("Single timestamp recorded so far — additional scrapes will build a trend line.")
            else:
                st.caption(f"Latest snapshot: {row.get('scraped_at') or 'N/A'}")

    with c_sent:
        with st.container(border=True):
            st.markdown("**Customer review sentiment**")
            sent = analytics.get_sentiment_summary(pname, cat) if hasattr(analytics, "get_sentiment_summary") else None
            if sent and "total_reviews" in sent and sent.get("total_reviews", 0) > 0:
                scope_label = "Exact listing" if sent.get("match_scope") == "exact_listing" else "Model family"
                st.caption(f"{sent['total_reviews']} matched reviews ({scope_label}) · {sent['positive']}% positive")
                st.altair_chart(
                    chart_sentiment_breakdown(sent["positive"], sent["neutral"], sent["negative"])
                )
                snippets = sent.get("fk_snippets") or []
                for snip in snippets[:3]:
                    clean_snip = " ".join(str(snip).split())
                    if clean_snip:
                        st.markdown(f"> \"{clean_snip}\"")
                az_snips = sent.get("az_snippets") or []
                if az_snips and az_snips != snippets:
                    for snip in az_snips[:2]:
                        clean_snip = " ".join(str(snip).split())
                        if clean_snip:
                            st.markdown(f"> \"{clean_snip}\"")
            else:
                st.info("No product-matched customer reviews available for this listing yet.")
