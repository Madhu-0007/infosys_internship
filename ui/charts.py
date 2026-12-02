"""
ui/charts.py — Interactive Altair chart builders for Competitor Price Intelligence.
"""
from typing import Optional
import altair as alt
import pandas as pd


def chart_platform_spread(comp_df: pd.DataFrame, top_n: int = 12) -> Optional[alt.Chart]:
    """Dumbbell comparison chart of Flipkart vs Amazon prices for the largest arbitrage gaps."""
    paired = comp_df.dropna(subset=["fk_price", "az_price"]).copy()
    paired = paired[paired["abs_diff"] > 0].sort_values("abs_diff", ascending=False).head(top_n)
    if paired.empty:
        return None

    paired["short_name"] = paired["product_name"].apply(
        lambda s: s if len(s) <= 36 else s[:33].rstrip() + "..."
    )
    order = paired["short_name"].tolist()

    melted = paired.melt(
        id_vars=["short_name", "product_name", "cheaper_store", "abs_diff", "pct_diff"],
        value_vars=["fk_price", "az_price"],
        var_name="platform_key",
        value_name="price",
    )
    melted["Platform"] = melted["platform_key"].map({"fk_price": "Flipkart", "az_price": "Amazon"})

    lines = (
        alt.Chart(paired)
        .mark_rule(color="#475569", strokeWidth=2)
        .encode(
            y=alt.Y("short_name:N", sort=order, title=None),
            x=alt.X("fk_price:Q", title="Price (INR)", axis=alt.Axis(format="~s")),
            x2="az_price:Q",
            tooltip=[
                alt.Tooltip("product_name:N", title="Product"),
                alt.Tooltip("fk_price:Q", title="Flipkart (₹)", format=",.0f"),
                alt.Tooltip("az_price:Q", title="Amazon (₹)", format=",.0f"),
                alt.Tooltip("abs_diff:Q", title="Savings (₹)", format=",.0f"),
                alt.Tooltip("cheaper_store:N", title="Cheaper"),
            ],
        )
    )

    points = (
        alt.Chart(melted)
        .mark_circle(size=90, opacity=0.95)
        .encode(
            y=alt.Y("short_name:N", sort=order, title=None),
            x=alt.X("price:Q", title="Price (INR)", scale=alt.Scale(zero=False)),
            color=alt.Color(
                "Platform:N",
                scale=alt.Scale(domain=["Flipkart", "Amazon"], range=["#38BDF8", "#F59E0B"]),
                legend=alt.Legend(orient="top"),
            ),
            tooltip=[
                alt.Tooltip("product_name:N", title="Product"),
                alt.Tooltip("Platform:N", title="Platform"),
                alt.Tooltip("price:Q", title="Price (₹)", format=",.0f"),
                alt.Tooltip("cheaper_store:N", title="Winner"),
                alt.Tooltip("abs_diff:Q", title="Gap (₹)", format=",.0f"),
            ],
        )
    )

    return (lines + points).properties(height=max(260, len(paired) * 28))


def chart_group_average_prices(comp_df: pd.DataFrame, group_col: str = "brand", top_n: int = 10) -> Optional[alt.Chart]:
    """Grouped horizontal bar chart comparing mean Flipkart vs Amazon price (or Flipkart average if single-platform)."""
    if comp_df.empty or group_col not in comp_df.columns:
        return None

    paired = comp_df.dropna(subset=["fk_price", "az_price"]).copy()
    if not paired.empty:
        top_groups = paired[group_col].value_counts().head(top_n).index.tolist()
        sub = paired[paired[group_col].isin(top_groups)]
        agg = sub.groupby(group_col, as_index=False).agg(
            Flipkart=("fk_price", "mean"),
            Amazon=("az_price", "mean"),
            Products=("matched_id", "count"),
        )
        melted = agg.melt(
            id_vars=[group_col, "Products"],
            value_vars=["Flipkart", "Amazon"],
            var_name="Platform",
            value_name="Avg Price",
        )
        return (
            alt.Chart(melted)
            .mark_bar(cornerRadiusEnd=3)
            .encode(
                y=alt.Y(f"{group_col}:N", sort="-x", title=None),
                x=alt.X("Avg Price:Q", title="Average Price (INR)", axis=alt.Axis(format="~s")),
                yOffset="Platform:N",
                color=alt.Color(
                    "Platform:N",
                    scale=alt.Scale(domain=["Flipkart", "Amazon"], range=["#38BDF8", "#F59E0B"]),
                    legend=alt.Legend(orient="top"),
                ),
                tooltip=[
                    alt.Tooltip(f"{group_col}:N", title=group_col.replace("_", " ").title()),
                    alt.Tooltip("Platform:N"),
                    alt.Tooltip("Avg Price:Q", title="Avg Price (₹)", format=",.0f"),
                    alt.Tooltip("Products:Q", title="Matched Items"),
                ],
            )
            .properties(height=max(240, len(top_groups) * 30))
        )

    # Single-platform fallback (e.g. Home Appliances)
    single = comp_df.dropna(subset=["best_price"]).copy()
    if single.empty:
        return None
    top_groups = single[group_col].value_counts().head(top_n).index.tolist()
    sub = single[single[group_col].isin(top_groups)]
    agg = sub.groupby(group_col, as_index=False).agg(
        AvgPrice=("best_price", "mean"),
        Products=("row_key", "count"),
    )
    return (
        alt.Chart(agg)
        .mark_bar(cornerRadiusEnd=3, color="#38BDF8")
        .encode(
            y=alt.Y(f"{group_col}:N", sort="-x", title=None),
            x=alt.X("AvgPrice:Q", title="Average Price (INR)", axis=alt.Axis(format="~s")),
            tooltip=[
                alt.Tooltip(f"{group_col}:N", title=group_col.replace("_", " ").title()),
                alt.Tooltip("AvgPrice:Q", title="Avg Price (₹)", format=",.0f"),
                alt.Tooltip("Products:Q", title="Listings"),
            ],
        )
        .properties(height=max(240, len(top_groups) * 30))
    )


def chart_price_distribution(comp_df: pd.DataFrame, group_col: str = "brand", top_n: int = 10) -> Optional[alt.Chart]:
    """Horizontal bar chart of listing counts by brand or appliance type."""
    if comp_df.empty or group_col not in comp_df.columns:
        return None
    counts = (
        comp_df[comp_df[group_col].astype(str).str.strip() != ""][group_col]
        .value_counts()
        .head(top_n)
        .reset_index()
    )
    counts.columns = [group_col, "Listings"]
    if counts.empty:
        return None
    return (
        alt.Chart(counts)
        .mark_bar(cornerRadiusEnd=3, color="#60A5FA")
        .encode(
            y=alt.Y(f"{group_col}:N", sort="-x", title=None),
            x=alt.X("Listings:Q", title="Tracked Listings"),
            tooltip=[
                alt.Tooltip(f"{group_col}:N", title=group_col.replace("_", " ").title()),
                alt.Tooltip("Listings:Q"),
            ],
        )
        .properties(height=max(240, len(counts) * 28))
    )


def chart_winner_by_category(comp_df: pd.DataFrame) -> Optional[alt.Chart]:
    """Stacked bar chart showing cheaper-platform counts across categories."""
    paired = comp_df[comp_df["cheaper_store"].isin(["Amazon", "Flipkart", "Parity"])].copy()
    if paired.empty:
        return None

    counts = (
        paired.groupby(["category_label", "cheaper_store"], as_index=False)
        .size()
        .rename(columns={"size": "Products", "category_label": "Category", "cheaper_store": "Cheaper Store"})
    )

    return (
        alt.Chart(counts)
        .mark_bar(cornerRadiusEnd=3)
        .encode(
            x=alt.X("Category:N", title=None, axis=alt.Axis(labelAngle=0)),
            y=alt.Y("Products:Q", title="Matched Products"),
            color=alt.Color(
                "Cheaper Store:N",
                scale=alt.Scale(
                    domain=["Amazon", "Flipkart", "Parity"],
                    range=["#F59E0B", "#38BDF8", "#94A3B8"],
                ),
                legend=alt.Legend(orient="top"),
            ),
            tooltip=[
                alt.Tooltip("Category:N"),
                alt.Tooltip("Cheaper Store:N"),
                alt.Tooltip("Products:Q"),
            ],
        )
        .properties(height=280)
    )


def chart_price_history(history_df: pd.DataFrame) -> Optional[alt.Chart]:
    """Plots real timestamped observations from price_history.csv."""
    if history_df.empty or "price" not in history_df.columns or "scraped_at" not in history_df.columns:
        return None
    clean = history_df.dropna(subset=["price", "scraped_at"]).copy()
    if clean.empty:
        return None
    clean["Platform"] = clean["source"].astype(str).str.title()

    return (
        alt.Chart(clean)
        .mark_line(point=True)
        .encode(
            x=alt.X("scraped_at:T", title="Observed Timestamp"),
            y=alt.Y("price:Q", title="Price (INR)", scale=alt.Scale(zero=False)),
            color=alt.Color(
                "Platform:N",
                scale=alt.Scale(domain=["Flipkart", "Amazon"], range=["#38BDF8", "#F59E0B"]),
                legend=alt.Legend(orient="top"),
            ),
            tooltip=[
                alt.Tooltip("Platform:N"),
                alt.Tooltip("scraped_at:T", title="Date"),
                alt.Tooltip("price:Q", title="Price (₹)", format=",.0f"),
            ],
        )
        .properties(height=260)
    )


def chart_sentiment_breakdown(positive: int, neutral: int, negative: int) -> alt.Chart:
    """Clean horizontal bar chart of real review sentiment percentages."""
    df = pd.DataFrame(
        {
            "Sentiment": ["Positive", "Neutral", "Negative"],
            "Share": [positive, neutral, negative],
        }
    )
    return (
        alt.Chart(df)
        .mark_bar(cornerRadiusEnd=4)
        .encode(
            y=alt.Y("Sentiment:N", sort=["Positive", "Neutral", "Negative"], title=None),
            x=alt.X("Share:Q", title="Share (%)", scale=alt.Scale(domain=[0, 100])),
            color=alt.Color(
                "Sentiment:N",
                scale=alt.Scale(
                    domain=["Positive", "Neutral", "Negative"],
                    range=["#22C55E", "#94A3B8", "#EF4444"],
                ),
                legend=None,
            ),
            tooltip=[alt.Tooltip("Sentiment:N"), alt.Tooltip("Share:Q", format=".1f")],
        )
        .properties(height=150)
    )


def chart_ml_benchmark(benchmark_df: pd.DataFrame, metric_col: str = "mape") -> Optional[alt.Chart]:
    """Compares candidate ML models on MAE/RMSE/MAPE/R2, highlighting the winning model."""
    if benchmark_df.empty or "model" not in benchmark_df.columns or metric_col not in benchmark_df.columns:
        return None

    df = benchmark_df.copy()
    ascending = metric_col.lower() != "r2"
    sort_dir = "x" if ascending else "-x"
    df["Status"] = df.get("is_best", False).apply(lambda v: "Selected model" if bool(v) else "Candidate")

    return (
        alt.Chart(df)
        .mark_bar(cornerRadiusEnd=4)
        .encode(
            y=alt.Y("model:N", sort=sort_dir, title=None),
            x=alt.X(f"{metric_col}:Q", title=metric_col.upper()),
            color=alt.Color(
                "Status:N",
                scale=alt.Scale(domain=["Selected model", "Candidate"], range=["#22C55E", "#38BDF8"]),
                legend=alt.Legend(orient="top"),
            ),
            tooltip=[
                alt.Tooltip("model:N", title="Model"),
                alt.Tooltip("mae:Q", title="MAE (₹)", format=",.1f"),
                alt.Tooltip("rmse:Q", title="RMSE (₹)", format=",.1f"),
                alt.Tooltip("mape:Q", title="MAPE (%)", format=".2f"),
                alt.Tooltip("r2:Q", title="R²", format=".4f"),
            ],
        )
        .properties(height=max(220, len(df) * 38))
    )
