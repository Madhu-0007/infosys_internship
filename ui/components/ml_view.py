"""
ui/components/ml_view.py — Interactive ML price predictor, deal evaluator, and model benchmark view.
"""
import pandas as pd
import streamlit as st

import core.analytics as analytics
from core.brands import category_label
from ui.charts import chart_ml_benchmark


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
    """Renders interactive ML price prediction, deal evaluation, and model benchmark comparison."""
    if not hasattr(analytics, "get_model_benchmark") or not hasattr(analytics, "predict_product_price"):
        st.info("ML pricing module is not available yet. Run `forecasting.py --all` to train and export models.")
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

    # 2. Model Benchmark Comparison
    bench = analytics.get_model_benchmark()
    with st.container(border=True):
        st.subheader("Model benchmark: XGBoost vs alternative models")
        best_m = bench.get("best_metrics") or {}
        if best_m:
            b1, b2, b3, b4 = st.columns(4)
            with b1:
                st.metric("Selected model", str(bench.get("best_model", "—")), border=True)
            with b2:
                st.metric("MAPE", f"{float(best_m.get('mape', 0)):.2f}%", border=True)
            with b3:
                st.metric("MAE", f"₹{float(best_m.get('mae', 0)):,.0f}", border=True)
            with b4:
                st.metric("R² score", f"{float(best_m.get('r2', 0)):.4f}", border=True)

            comp_rows = bench.get("comparison") or []
            if comp_rows:
                bench_df = pd.DataFrame(comp_rows)
                c_chart, c_tbl = st.columns([1.1, 1.3], vertical_alignment="top")
                with c_chart:
                    metric_choice = st.segmented_control(
                        "Chart metric",
                        options=["mape", "mae", "rmse", "r2"],
                        default="mape",
                        format_func=lambda m: {"mape": "MAPE %", "mae": "MAE (₹)", "rmse": "RMSE (₹)", "r2": "R²"}[m],
                        key="ml_bench_metric",
                    )
                    m_chart = chart_ml_benchmark(bench_df, metric_col=metric_choice or "mape")
                    if m_chart is not None:
                        st.altair_chart(m_chart)

                with c_tbl:
                    st.dataframe(
                        bench_df,
                        hide_index=True,
                        column_config={
                            "model": st.column_config.TextColumn("Model"),
                            "mae": st.column_config.NumberColumn("MAE", format="₹%,.0f"),
                            "rmse": st.column_config.NumberColumn("RMSE", format="₹%,.0f"),
                            "mape": st.column_config.NumberColumn("MAPE", format="%.2f%%"),
                            "r2": st.column_config.NumberColumn("R²", format="%.4f"),
                            "fit_time_s": st.column_config.NumberColumn("Fit time", format="%.3fs"),
                            "is_best": st.column_config.CheckboxColumn("Best"),
                        },
                    )

            meta_parts = []
            if bench.get("cv_strategy"):
                meta_parts.append(f"CV: {bench['cv_strategy']}")
            if bench.get("n_samples"):
                meta_parts.append(f"Samples: {bench['n_samples']}")
            if bench.get("n_unique_models"):
                meta_parts.append(f"Unique models: {bench['n_unique_models']}")
            if meta_parts:
                st.caption(" · ".join(meta_parts))
            if bench.get("notes"):
                st.info(str(bench["notes"]), icon=":material/info:")
        else:
            st.info("No benchmark summary found. Run `python forecasting.py --all` to benchmark candidate models.")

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
