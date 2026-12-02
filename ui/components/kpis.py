"""
ui/components/kpis.py — Native Streamlit 4-card KPI strip computed strictly from real data.
"""
import pandas as pd
import streamlit as st


def render_kpi_strip(filtered_df: pd.DataFrame) -> None:
    """Renders 4 native KPI metric cards summarizing the current catalog slice."""
    total = len(filtered_df)
    n_brands = int(filtered_df["brand"].nunique()) if total > 0 else 0
    paired = filtered_df.dropna(subset=["fk_price", "az_price"]) if total > 0 else filtered_df
    n_paired = len(paired)

    az_wins = int((paired["cheaper_store"] == "Amazon").sum()) if n_paired > 0 else 0
    fk_wins = int((paired["cheaper_store"] == "Flipkart").sum()) if n_paired > 0 else 0

    if n_paired == 0:
        leader_val = "Flipkart" if total > 0 else "—"
        leader_delta = "Single-platform listings" if total > 0 else "No listings"
    elif az_wins > fk_wins:
        leader_val = "Amazon"
        leader_delta = f"AZ {az_wins} vs FK {fk_wins}"
    elif fk_wins > az_wins:
        leader_val = "Flipkart"
        leader_delta = f"FK {fk_wins} vs AZ {az_wins}"
    else:
        leader_val = "Even"
        leader_delta = f"AZ {az_wins} · FK {fk_wins}"

    avg_gap = float(paired["abs_diff"].mean()) if n_paired > 0 else 0.0
    max_gap = float(paired["abs_diff"].max()) if n_paired > 0 else 0.0
    max_pct = float(paired["pct_diff"].max()) if n_paired > 0 else 0.0
    avg_best_price = float(filtered_df["best_price"].mean()) if total > 0 else 0.0

    max_disc = float(filtered_df["best_discount"].max()) if total > 0 else 0.0
    avg_disc = float(filtered_df["best_discount"].mean()) if total > 0 else 0.0

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        st.metric(
            "Tracked products",
            f"{total:,}",
            delta=f"{n_brands} brands · {n_paired} paired",
            delta_color="off",
            border=True,
        )
    with c2:
        st.metric(
            "Price leader",
            leader_val,
            delta=leader_delta,
            delta_color="normal" if n_paired > 0 else "off",
            border=True,
        )
    with c3:
        if n_paired > 0:
            st.metric(
                "Avg price gap",
                f"₹{avg_gap:,.0f}",
                delta=f"Max ₹{max_gap:,.0f} ({max_pct:.0f}%)",
                delta_color="normal" if max_gap > 0 else "off",
                border=True,
            )
        else:
            st.metric(
                "Avg listing price",
                f"₹{avg_best_price:,.0f}" if total > 0 else "—",
                delta="No paired Amazon spread" if total > 0 else None,
                delta_color="off",
                border=True,
            )
    with c4:
        st.metric(
            "Top discount",
            f"{max_disc:.0f}%" if total > 0 else "—",
            delta=f"Avg {avg_disc:.1f}% off" if total > 0 else None,
            delta_color="off",
            border=True,
        )
