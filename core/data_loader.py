"""
core/data_loader.py — Read-only dataset loader, normalization, and Flipkart-vs-Amazon pairing.
"""
from pathlib import Path
from typing import List, Optional
import logging
import urllib.parse

import numpy as np
import pandas as pd

from core.brands import category_label, extract_brand, normalize_category, normalize_str
from core.appliances import get_appliance_type, extract_generic_specs

logger = logging.getLogger("CompetitorTracker")

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
PRICE_HISTORY_FILE = DATA_DIR / "price_history.csv"
ALL_SUPPORTED_CATEGORIES: List[str] = ["mobiles", "laptops", "home_appliances"]

_UNIFIED_COLS = [
    "matched_id",
    "product_id",
    "category",
    "product_name",
    "source",
    "price",
    "mrp",
    "discount",
    "rating",
    "url",
    "scraped_at",
]


def make_amazon_search_url(product_name: str, existing_url: str = "") -> str:
    """
    Returns an Amazon India URL: preserves valid scraped amazon.in links,
    otherwise builds a working Amazon India search URL.
    """
    url_str = str(existing_url or "").strip()
    if url_str.startswith("https://www.amazon.in/") and ("/s?k=" in url_str or "/dp/" in url_str):
        return url_str
    clean_pname = str(product_name or "").strip()
    encoded_query = urllib.parse.quote_plus(clean_pname)
    return f"https://www.amazon.in/s?k={encoded_query}&ref=nb_sb_noss"


def _normalize_market_df(df: pd.DataFrame, default_cat: str) -> pd.DataFrame:
    """Standardizes schema and numeric columns honestly without fabricating values."""
    if df.empty:
        return pd.DataFrame(columns=_UNIFIED_COLS)

    out = df.copy()
    out.rename(
        columns={
            "mobilename": "product_name",
            "sellingprice": "price",
            "discountoffering": "discount",
            "productid": "product_id",
        },
        inplace=True,
    )

    for col in _UNIFIED_COLS:
        if col not in out.columns:
            out[col] = np.nan

    out["product_name"] = out["product_name"].fillna("").astype(str).str.strip()
    out = out[out["product_name"] != ""].copy()

    out["source"] = out["source"].fillna("flipkart").astype(str).str.strip().str.lower()
    out["category"] = (
        out["category"]
        .fillna(default_cat)
        .apply(lambda c: normalize_category(c) or default_cat)
    )

    for num_col in ["price", "mrp", "discount", "rating"]:
        out[num_col] = pd.to_numeric(out[num_col], errors="coerce")

    # Compute missing discount from valid MRP & price; do NOT fabricate fake 1.25x MRPs
    valid_mrp_mask = out["mrp"].notna() & out["price"].notna() & (out["mrp"] > out["price"]) & (out["price"] > 0)
    missing_disc_mask = out["discount"].isna() | (out["discount"] <= 0)
    fill_disc = valid_mrp_mask & missing_disc_mask
    out.loc[fill_disc, "discount"] = (
        (out.loc[fill_disc, "mrp"] - out.loc[fill_disc, "price"]) / out.loc[fill_disc, "mrp"] * 100.0
    ).round(1)

    # Treat rating <= 0 as unrated (NaN) rather than displaying 0.0 stars
    out.loc[out["rating"] <= 0, "rating"] = np.nan

    # Normalize Amazon URLs in-memory without touching CSV files on disk
    az_mask = out["source"] == "amazon"
    if az_mask.any():
        out.loc[az_mask, "url"] = [
            make_amazon_search_url(pname, url)
            for pname, url in zip(out.loc[az_mask, "product_name"], out.loc[az_mask, "url"])
        ]

    return out[_UNIFIED_COLS].reset_index(drop=True)


def load_market_data(category: str = "all") -> pd.DataFrame:
    """Loads normalized matched Flipkart & Amazon product rows for one or all categories."""
    norm_cat = normalize_category(category)
    categories_to_load = ALL_SUPPORTED_CATEGORIES if norm_cat == "all" else [norm_cat]

    frames: List[pd.DataFrame] = []
    for cat in categories_to_load:
        fp = DATA_DIR / f"{cat}_matched_products.csv"
        if not fp.exists():
            continue
        try:
            raw_df = pd.read_csv(fp)
            frames.append(_normalize_market_df(raw_df, default_cat=cat))
        except Exception as exc:
            logger.error("Failed loading %s: %s", fp, exc)

    if not frames:
        return pd.DataFrame(columns=_UNIFIED_COLS)
    return pd.concat(frames, ignore_index=True)


def build_comparison_table(market_df: pd.DataFrame) -> pd.DataFrame:
    """
    Pairs Flipkart and Amazon rows in O(N) into one clean row per product for UI comparison.
    Handles missing Amazon rows and missing prices honestly as NaN.
    """
    cols = [
        "row_key",
        "matched_id",
        "product_name",
        "category",
        "category_label",
        "brand",
        "appliance_type",
        "specs_dict",
        "specs_text",
        "fk_product_id",
        "az_product_id",
        "fk_price",
        "az_price",
        "fk_mrp",
        "az_mrp",
        "fk_discount",
        "az_discount",
        "fk_rating",
        "az_rating",
        "price_diff",
        "abs_diff",
        "pct_diff",
        "cheaper_store",
        "best_price",
        "best_discount",
        "fk_url",
        "az_url",
        "scraped_at",
    ]
    if market_df.empty:
        return pd.DataFrame(columns=cols)

    fk_df = market_df[market_df["source"] == "flipkart"].copy()
    az_df = market_df[market_df["source"] == "amazon"].copy()

    # Build fast lookup maps for Amazon rows by (category, matched_id) and normalized name
    az_records = az_df.to_dict("records")
    az_by_match = {}
    az_by_name = {}
    for az_idx, az_row in enumerate(az_records):
        az_row["_az_idx"] = az_idx
        m_id = str(az_row.get("matched_id") or "").strip()
        cat = str(az_row.get("category") or "").strip()
        if m_id and m_id.lower() != "nan":
            az_by_match.setdefault((cat, m_id), az_row)
            az_by_match.setdefault(("", m_id), az_row)
        p_norm = normalize_str(az_row.get("product_name", ""))
        if p_norm:
            az_by_name.setdefault((cat, p_norm), az_row)

    used_az = set()
    rows = []

    def _build_pair_row(idx: int, fk_row: Optional[dict], az_row: Optional[dict]) -> Optional[dict]:
        base = fk_row if fk_row is not None else az_row
        if base is None:
            return None
        p_name = str(base["product_name"])
        cat = str(base["category"])
        m_id = str(base.get("matched_id") or "").strip()
        if not m_id or m_id.lower() == "nan":
            m_id = f"ROW_{idx:04d}"

        fk_price = (
            float(fk_row["price"])
            if fk_row is not None and pd.notna(fk_row["price"]) and fk_row["price"] > 0
            else np.nan
        )
        az_price = (
            float(az_row["price"])
            if az_row is not None and pd.notna(az_row["price"]) and az_row["price"] > 0
            else np.nan
        )

        fk_mrp = (
            float(fk_row["mrp"])
            if fk_row is not None and pd.notna(fk_row["mrp"]) and fk_row["mrp"] > 0
            else np.nan
        )
        az_mrp = (
            float(az_row["mrp"])
            if az_row is not None and pd.notna(az_row["mrp"]) and az_row["mrp"] > 0
            else np.nan
        )
        fk_disc = float(fk_row["discount"]) if fk_row is not None and pd.notna(fk_row["discount"]) else 0.0
        az_disc = float(az_row["discount"]) if az_row is not None and pd.notna(az_row["discount"]) else 0.0
        fk_rat = float(fk_row["rating"]) if fk_row is not None and pd.notna(fk_row["rating"]) else np.nan
        az_rat = float(az_row["rating"]) if az_row is not None and pd.notna(az_row["rating"]) else np.nan

        if pd.notna(fk_price) and pd.notna(az_price):
            price_diff = fk_price - az_price
            abs_diff = abs(price_diff)
            higher = max(fk_price, az_price)
            pct_diff = (abs_diff / higher * 100.0) if higher > 0 else 0.0
            if price_diff > 0:
                cheaper_store = "Amazon"
            elif price_diff < 0:
                cheaper_store = "Flipkart"
            else:
                cheaper_store = "Parity"
            best_price = min(fk_price, az_price)
        elif pd.notna(fk_price):
            price_diff = np.nan
            abs_diff = 0.0
            pct_diff = 0.0
            cheaper_store = "Flipkart only"
            best_price = fk_price
        elif pd.notna(az_price):
            price_diff = np.nan
            abs_diff = 0.0
            pct_diff = 0.0
            cheaper_store = "Amazon only"
            best_price = az_price
        else:
            return None

        specs_dict = extract_generic_specs(p_name, category_hint=cat)
        specs_text = " · ".join(f"{k}: {v}" for k, v in specs_dict.items())
        brand = extract_brand(p_name)
        atype = get_appliance_type(p_name) if cat == "home_appliances" else ""

        return {
            "row_key": f"{cat}_{m_id}_{idx}",
            "matched_id": m_id,
            "product_name": p_name,
            "category": cat,
            "category_label": category_label(cat),
            "brand": brand,
            "appliance_type": atype,
            "specs_dict": specs_dict,
            "specs_text": specs_text,
            "fk_product_id": str(fk_row.get("product_id") or "") if fk_row is not None else "",
            "az_product_id": str(az_row.get("product_id") or "") if az_row is not None else "",
            "fk_price": fk_price,
            "az_price": az_price,
            "fk_mrp": fk_mrp,
            "az_mrp": az_mrp,
            "fk_discount": fk_disc,
            "az_discount": az_disc,
            "fk_rating": fk_rat,
            "az_rating": az_rat,
            "price_diff": price_diff,
            "abs_diff": abs_diff,
            "pct_diff": round(pct_diff, 1),
            "cheaper_store": cheaper_store,
            "best_price": best_price,
            "best_discount": max(fk_disc, az_disc),
            "fk_url": str(fk_row.get("url") or "").strip() if fk_row is not None else "",
            "az_url": str(az_row.get("url") or "").strip() if az_row is not None else "",
            "scraped_at": str(base.get("scraped_at") or "").strip(),
        }

    for idx, fk_row in enumerate(fk_df.to_dict("records")):
        p_name = str(fk_row["product_name"])
        cat = str(fk_row["category"])
        m_id = str(fk_row.get("matched_id") or "").strip()

        az_row = None
        if m_id and m_id.lower() != "nan":
            az_row = az_by_match.get((cat, m_id))
            if az_row is None:
                az_row = az_by_match.get(("", m_id))
        if az_row is None:
            az_row = az_by_name.get((cat, normalize_str(p_name)))

        if az_row is not None:
            if az_row["_az_idx"] in used_az:
                az_row = None
            else:
                used_az.add(az_row["_az_idx"])

        row = _build_pair_row(idx, fk_row, az_row)
        if row is not None:
            rows.append(row)

    offset = len(fk_df)
    for az_idx, az_row in enumerate(az_records):
        if az_idx not in used_az:
            row = _build_pair_row(offset + az_idx, None, az_row)
            if row is not None:
                rows.append(row)

    if not rows:
        return pd.DataFrame(columns=cols)
    return pd.DataFrame(rows)


def load_price_history(product_id: Optional[str] = None, product_name: Optional[str] = None) -> pd.DataFrame:
    """Loads historical price records from data/price_history.csv without side effects."""
    if not PRICE_HISTORY_FILE.exists():
        return pd.DataFrame()
    try:
        df = pd.read_csv(PRICE_HISTORY_FILE)
    except Exception as exc:
        logger.error("Failed loading price_history.csv: %s", exc)
        return pd.DataFrame()

    df.rename(columns={"productid": "product_id", "mobilename": "product_name"}, inplace=True)
    if "price" in df.columns:
        df["price"] = pd.to_numeric(df["price"], errors="coerce")
    if "scraped_at" in df.columns:
        df["scraped_at"] = pd.to_datetime(df["scraped_at"], errors="coerce")

    if product_id and "product_id" in df.columns:
        df = df[df["product_id"].astype(str) == str(product_id)]
    elif product_name and "product_name" in df.columns:
        df = df[df["product_name"].astype(str) == str(product_name)]
    return df.reset_index(drop=True)


def load_reviews(category: str = "all") -> pd.DataFrame:
    """Loads sentiment-labeled review CSVs if available."""
    norm_cat = normalize_category(category)
    cats = ALL_SUPPORTED_CATEGORIES if norm_cat == "all" else [norm_cat]

    candidate_files: List[Path] = []
    for cat in cats:
        p = DATA_DIR / f"{cat}_reviews_with_sentiment.csv"
        if p.exists():
            candidate_files.append(p)
    generic_p = DATA_DIR / "reviews_with_sentiment.csv"
    if generic_p.exists() and generic_p not in candidate_files:
        candidate_files.append(generic_p)

    frames = []
    for fp in candidate_files:
        try:
            rdf = pd.read_csv(fp)
            rdf.rename(
                columns={
                    "mobilename": "product_name",
                    "productid": "product_id",
                    "review_text": "review",
                    "reviewtext": "review",
                },
                inplace=True,
            )
            frames.append(rdf)
        except Exception:
            continue

    if not frames:
        return pd.DataFrame()
    out = pd.concat(frames, ignore_index=True)
    if "sentiment" in out.columns:
        out["sentiment"] = out["sentiment"].fillna("").astype(str).str.strip()
        out = out[~out["sentiment"].str.lower().isin({"", "parsing error", "nan"})]
    return out.drop_duplicates().reset_index(drop=True)
