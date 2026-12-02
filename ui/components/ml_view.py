"""
ui/components/ml_view.py — Interactive XGBoost fair-price predictor, deal evaluator, and metrics view.
"""
import pandas as pd
import streamlit as st

import core.analytics as analytics
from core.brands import category_label


def _verdict_badge(verdict: str) -> str:
    v = str(verdict or "").upper()
    if "GREAT" in v:
        return f":green-badge[{v}]"
    if "GOOD" in v:
        return f":blue-badge[{v}]"
    if "FAIR" in v:
        return f":orange-badge[{v}]"
    if "OVERPRICED" in v:
        return f":red-badge[{v}]"
    return f":gray-badge[{v}]"


def _apply_preset(comp_df: pd.DataFrame) -> None:
    choice = st.session_state.get("ml_preset_product", "Custom input")
    if choice == "Custom input" or comp_df.empty:
        return
    match = comp_df[comp_df["product_name"] == choice]
    if match.empty:
        return
    r = match.iloc[0]
    st.session_state["ml_input_name"] = str(r["product_name"])
    st.session_state["ml_input_cat"] = str(r["category"])
    st.session_state["ml_input_source"] = "amazon" if r["cheaper_store"] == "Amazon" else "flipkart"
    bp = r.get("best_price")
    st.session_state["ml_input_price"] = int(round(float(bp))) if pd.notna(bp) else 0


@st.cache_data(ttl=300, show_spinner=False)
def _score_catalog_cached(market_df: pd.DataFrame) -> pd.DataFrame:
    return analytics.predict_catalog_prices(market_df)


def render_ml_view(comp_df: pd.DataFrame, market_df: pd.DataFrame) -> None:
    """Renders interactive XGBoost price prediction, deal evaluation, and model performance."""
    if not hasattr(analytics, "get_model_metrics") or not hasattr(analytics, "predict_product_price"):
        st.info("ML pricing module is not available yet. Run `python forecasting.py --all` to train the model.")
        return

    # 1. Interactive Price Predictor & Deal Evaluator
    with st.container(border=True):
        st.subheader("Interactive ML price predictor & deal evaluator")
        st.caption(
            "Estimate fair market price from product title/specs using the trained ML model, "
            "and optionally compare against a listing price to evaluate deal quality."
        )

        preset_options = ["Custom input"] + (
            sorted(comp_df["product_name"].dropna().drop_duplicates().tolist())
            if not comp_df.empty
            else []
        )
        st.selectbox(
            "Pre-fill from catalog (optional)",
            options=preset_options,
            key="ml_preset_product",
            on_change=_apply_preset,
            args=(comp_df,),
            persist_state="page",
        )

        st.session_state.setdefault("ml_input_name", "Apple iPhone 16 (Black, 128 GB)")
        st.session_state.setdefault("ml_input_cat", "mobiles")
        st.session_state.setdefault("ml_input_source", "flipkart")
        st.session_state.setdefault("ml_input_price", 69999)

        c1, c2, c3, c4 = st.columns([2.4, 1.1, 1.0, 1.1])
        with c1:
            p_name = st.text_input(
                "Product title & specifications",
                key="ml_input_name",
                placeholder="e.g. HP Victus Intel Core i5 16 GB 512 GB SSD RTX 4050",
                persist_state="page",
            )
        with c2:
            p_cat = st.selectbox(
                "Category",
                options=["mobiles", "laptops", "home_appliances"],
                format_func=category_label,
                key="ml_input_cat",
                persist_state="page",
            )
        with c3:
            p_src = st.selectbox(
                "Platform",
                options=["flipkart", "amazon"],
                format_func=lambda s: s.title(),
                key="ml_input_source",
                persist_state="page",
            )
        with c4:
            p_curr = st.number_input(
                "Listing price (₹, optional)",
                min_value=0,
                step=500,
                key="ml_input_price",
                help="Set > 0 to evaluate whether this price is a good deal vs ML fair estimate.",
                persist_state="page",
            )

        use_rating = st.checkbox("Include product rating in prediction", value=False, key="ml_use_rating")
        p_rating = None
        if use_rating:
            p_rating = st.slider("Rating", min_value=1.0, max_value=5.0, value=4.3, step=0.1, key="ml_input_rating")

        if p_name.strip():
            pred = analytics.predict_product_price(
                product_name=p_name.strip(),
                category=p_cat,
                current_price=float(p_curr) if p_curr > 0 else None,
                source=p_src,
                rating=p_rating,
            )

            with st.container(border=True):
                with st.container(horizontal=True, horizontal_alignment="distribute", vertical_alignment="center"):
                    st.markdown(f"**Prediction result** · Model: `{pred.get('model_name', 'ML')}`")
                    st.markdown(_verdict_badge(pred.get("deal_verdict", "PREDICTION ONLY")))

                r1, r2, r3 = st.columns(3)
                with r1:
                    st.metric("Predicted fair price", f"₹{float(pred['predicted_price']):,.0f}")
                with r2:
                    st.metric("Listing price", f"₹{p_curr:,.0f}" if p_curr > 0 else "—")
                with r3:
                    d_pct = pred.get("delta_pct")
                    d_amt = pred.get("delta_amount")
                    if d_pct is not None and d_amt is not None:
                        d_amt_f = float(d_amt)
                        d_sign = "+" if d_amt_f >= 0 else "-"
                        st.metric(
                            "Difference vs fair price",
                            f"{d_pct:+.1f}%",
                            delta=f"{d_sign}₹{abs(d_amt_f):,.0f}",
                            delta_color="normal",
                        )
                    else:
                        st.metric("Difference vs fair price", "Enter listing price")

                st.write(pred.get("deal_explanation", ""))
                specs = pred.get("extracted_specs") or {}
                if specs:
                    specs_str = " · ".join(f"{k}: {v}" for k, v in specs.items() if v not in (None, "", 0, False))
                    if specs_str:
                        st.caption(f"Extracted features: {specs_str}")
        else:
            st.warning("Enter a product title to generate an ML price prediction.")

    # 2. Trained XGBoost Model Performance vs Baseline
    meta = analytics.get_model_metrics()
    with st.container(border=True):
        st.subheader("XGBoost model performance vs Category+Brand median baseline")
        if meta:
            b1, b2, b3, b4 = st.columns(4)
            with b1:
                med_imp = meta.get("median_ape_improvement_pct")
                st.metric(
                    "Median APE",
                    f"{float(meta.get('median_ape', 0)):.2f}%",
                    delta=f"{med_imp:.1f}% better than baseline" if med_imp is not None else None,
                    delta_color="normal" if med_imp is not None else "off",
                    border=True,
                )
            with b2:
                mape_imp = meta.get("mape_improvement_pct")
                st.metric(
                    "Mean APE (MAPE)",
                    f"{float(meta.get('mape', 0)):.2f}%",
                    delta=f"{mape_imp:.1f}% better than baseline" if mape_imp is not None else None,
                    delta_color="normal" if mape_imp is not None else "off",
                    border=True,
                )
            with b3:
                mae_imp = meta.get("mae_improvement_pct")
                st.metric(
                    "MAE",
                    f"₹{float(meta.get('mae', 0)):,.0f}",
                    delta=f"{mae_imp:.1f}% better than baseline" if mae_imp is not None else None,
                    delta_color="normal" if mae_imp is not None else "off",
                    border=True,
                )
            with b4:
                base_r2 = meta.get("baseline_r2")
                st.metric(
                    "R² score",
                    f"{float(meta.get('r2', 0)):.4f}",
                    delta=f"Baseline R² {base_r2:.2f}" if base_r2 is not None else None,
                    delta_color="off",
                    border=True,
                )

            buckets = meta.get("price_buckets") or []
            if buckets:
                st.caption("Error breakdown by price tier (showing how low-price outliers pull mean MAPE above Median APE):")
                st.dataframe(
                    pd.DataFrame(buckets),
                    hide_index=True,
                    column_config={
                        "bucket": st.column_config.TextColumn("Price bucket"),
                        "n": st.column_config.NumberColumn("Items", format="%d"),
                        "xgb_median_ape": st.column_config.NumberColumn("XGB Median APE", format="%.2f%%"),
                        "xgb_mape": st.column_config.NumberColumn("XGB MAPE", format="%.2f%%"),
                        "xgb_mae": st.column_config.NumberColumn("XGB MAE", format="₹%,.0f"),
                        "baseline_median_ape": st.column_config.NumberColumn("Baseline Med APE", format="%.2f%%"),
                        "baseline_mape": st.column_config.NumberColumn("Baseline MAPE", format="%.2f%%"),
                    },
                )

            meta_parts = [f"Model: {meta.get('model', 'XGBRegressor')}", f"Target: {meta.get('target', 'log1p(price)')}"]
            if meta.get("baseline_mape") is not None:
                meta_parts.append(
                    f"{meta.get('baseline_name', 'Baseline')}: MedAPE {meta.get('baseline_median_ape', 0):.2f}%, "
                    f"MAPE {meta['baseline_mape']:.2f}%"
                )
            if meta.get("cv_strategy"):
                meta_parts.append(f"CV: {meta['cv_strategy']}")
            if meta.get("n_samples"):
                meta_parts.append(f"Samples: {meta['n_samples']} ({meta.get('n_unique_models', '?')} models)")
            st.caption(" · ".join(meta_parts))
        else:
            st.info("No model artifact found. Run `python forecasting.py --all` to train XGBoost.")

    # 3. Batch Catalog Deal Opportunities
    with st.container(border=True):
        st.subheader("ML-detected undervalued listings")
        st.caption("Catalog items priced lowest relative to the trained model's fair price estimate.")
        scored = (
            _score_catalog_cached(market_df)
            if not market_df.empty and hasattr(analytics, "predict_catalog_prices")
            else pd.DataFrame()
        )
        if not scored.empty and "delta_pct" in scored.columns:
            deals = (
                scored[scored["deal_verdict"].isin(["GREAT DEAL", "GOOD VALUE"])]
                .sort_values("delta_pct", ascending=False)
                .head(15)
            )
            if deals.empty:
                deals = scored.sort_values("delta_pct", ascending=False).head(10)
            show_cols = [c for c in ["product_name", "category", "source", "price", "predicted_price", "delta_pct", "deal_verdict"] if c in deals.columns]
            st.dataframe(
                deals[show_cols],
                hide_index=True,
                column_config={
                    "product_name": st.column_config.TextColumn("Product", width="large"),
                    "price": st.column_config.NumberColumn("Actual price", format="₹%,.0f"),
                    "predicted_price": st.column_config.NumberColumn("ML fair price", format="₹%,.0f"),
                    "delta_pct": st.column_config.NumberColumn("Delta vs ML", format="%+.1f%%"),
                    "deal_verdict": st.column_config.TextColumn("Verdict"),
                },
            )
        else:
            st.info("Batch predictions unavailable for the current catalog.")
