"""
ui/components/insights.py — Interactive market comparison charts and verified discount leaderboard.
"""
import pandas as pd
import streamlit as st

from ui.charts import (
    chart_group_average_prices,
    chart_platform_spread,
    chart_price_distribution,
    chart_winner_by_category,
)


def render_market_insights(filtered_df: pd.DataFrame) -> None:
    """Renders interactive market comparison charts and top verified discounts."""
    if filtered_df.empty:
        st.info("Adjust filters to view market insights.")
        return

    spread_chart = chart_platform_spread(filtered_df, top_n=12)
    if spread_chart is not None:
        with st.container(border=True):
            st.subheader("Top Flipkart vs Amazon price gaps")
            st.caption("Products with the largest absolute price spread across platforms.")
            st.altair_chart(spread_chart)

    c_left, c_right = st.columns(2)
    is_appliances = (filtered_df["category"] == "home_appliances").all()
    group_col = "appliance_type" if is_appliances else "brand"
    label = "Appliance type" if is_appliances else "Brand"

    with c_left:
        with st.container(border=True):
            st.subheader(f"Average price by {label.lower()}")
            grp_chart = chart_group_average_prices(filtered_df, group_col=group_col, top_n=10)
            if grp_chart is not None:
                st.altair_chart(grp_chart)
            else:
                st.info("Not enough pricing data to group.")

    with c_right:
        with st.container(border=True):
            win_chart = chart_winner_by_category(filtered_df)
            if win_chart is not None:
                st.subheader("Price wins by category")
                st.altair_chart(win_chart)
            else:
                st.subheader(f"Listing volume by {label.lower()}")
                dist_chart = chart_price_distribution(filtered_df, group_col=group_col, top_n=10)
                if dist_chart is not None:
                    st.altair_chart(dist_chart)
                else:
                    st.info("No grouped listings available.")

    with st.container(border=True):
        st.subheader("Top verified discounts")
        st.caption("Ranked by highest verified discount off MRP across Flipkart and Amazon.")
        disc_rows = []
        for r in filtered_df.to_dict("records"):
            for plat, p_col, m_col, d_col in [
                ("Flipkart", "fk_price", "fk_mrp", "fk_discount"),
                ("Amazon", "az_price", "az_mrp", "az_discount"),
            ]:
                price = r.get(p_col)
                mrp = r.get(m_col)
                disc = r.get(d_col) or 0.0
                if pd.notna(price) and price > 0 and pd.notna(mrp) and mrp > price:
                    pct = (mrp - price) / mrp * 100.0
                    if pct >= 5.0:
                        disc_rows.append(
                            {
                                "Product": r["product_name"],
                                "Category": r["category_label"],
                                "Platform": plat,
                                "MRP": mrp,
                                "Price": price,
                                "Discount": pct / 100.0,
                                "Savings": mrp - price,
                            }
                        )
                elif pd.notna(price) and price > 0 and disc >= 5.0:
                    disc_rows.append(
                        {
                            "Product": r["product_name"],
                            "Category": r["category_label"],
                            "Platform": plat,
                            "MRP": mrp,
                            "Price": price,
                            "Discount": disc / 100.0,
                            "Savings": None,
                        }
                    )

        if disc_rows:
            disc_df = (
                pd.DataFrame(disc_rows)
                .sort_values("Discount", ascending=False)
                .head(15)
            )
            st.dataframe(
                disc_df,
                hide_index=True,
                column_config={
                    "Product": st.column_config.TextColumn("Product", width="large"),
                    "MRP": st.column_config.NumberColumn("MRP", format="₹%,.0f"),
                    "Price": st.column_config.NumberColumn("Selling price", format="₹%,.0f"),
                    "Discount": st.column_config.NumberColumn("Discount", format="percent"),
                    "Savings": st.column_config.NumberColumn("Off MRP", format="₹%,.0f"),
                },
            )
        else:
            st.info("No verified discounts >= 5% in the current selection.")
