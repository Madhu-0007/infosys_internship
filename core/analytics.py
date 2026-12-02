"""
core/analytics.py — ML price prediction, model benchmarking, deal evaluation,
real review sentiment aggregation, discount feed, and product search.
"""
import datetime
import functools
import json
import math
import os
import pickle
import re
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from core.brands import normalize_category
from forecasting import (
    CATEGORICAL_FEATURES,
    COMPARISON_ARTIFACT_PATH,
    MODEL_ARTIFACT_PATH,
    NUMERIC_FEATURES,
    extract_product_features,
    extract_single_product_features,
    summarize_extracted_specs,
    train_and_evaluate,
)


def _safe_float(val: Any, default: Optional[float] = 0.0) -> Optional[float]:
    """Convert value to a finite float, returning default on NaN/None/error."""
    try:
        num = float(val)
        return num if math.isfinite(num) else default
    except (TypeError, ValueError):
        return default


@functools.lru_cache(maxsize=2)
def _load_model_cached(model_path: str, mtime: float):
    with open(model_path, "rb") as f:
        return pickle.load(f)


@functools.lru_cache(maxsize=2)
def _load_comparison_cached(comp_path: str, mtime: float) -> Dict[str, Any]:
    with open(comp_path, "r", encoding="utf-8") as f:
        return json.load(f)


def _ensure_artifacts() -> None:
    if not os.path.exists(MODEL_ARTIFACT_PATH) or not os.path.exists(COMPARISON_ARTIFACT_PATH):
        train_and_evaluate()


def get_model_benchmark() -> Dict[str, Any]:
    """Load CV benchmark comparison across XGBoost and scikit-learn candidates."""
    _ensure_artifacts()
    mtime = os.path.getmtime(COMPARISON_ARTIFACT_PATH)
    return _load_comparison_cached(COMPARISON_ARTIFACT_PATH, mtime)


def _classify_deal(current_price: Optional[float], predicted_price: float) -> Tuple[Optional[float], Optional[float], str, str, str]:
    """Compare listed price against ML fair-market prediction."""
    if current_price is None or not math.isfinite(current_price) or current_price <= 0:
        return (
            None,
            None,
            "PREDICTION ONLY",
            f"ML fair market price estimate is ₹{predicted_price:,.0f}.",
            "#38bdf8",
        )

    delta_amount = round(predicted_price - current_price, 2)
    delta_pct = round((delta_amount / max(predicted_price, 1.0)) * 100.0, 1)

    if delta_pct >= 10.0:
        verdict = "GREAT DEAL"
        explanation = f"Listed {delta_pct:.1f}% (₹{delta_amount:,.0f}) below ML fair value (₹{predicted_price:,.0f})."
        color = "#22c55e"
    elif delta_pct >= 3.0:
        verdict = "GOOD VALUE"
        explanation = f"Listed {delta_pct:.1f}% (₹{delta_amount:,.0f}) below ML fair value (₹{predicted_price:,.0f})."
        color = "#22c55e"
    elif delta_pct > -8.0:
        verdict = "FAIR PRICE"
        explanation = f"Within normal market range of ML fair value (₹{predicted_price:,.0f})."
        color = "#38bdf8"
    else:
        over_pct = abs(delta_pct)
        verdict = "OVERPRICED"
        explanation = f"Listed {over_pct:.1f}% (₹{abs(delta_amount):,.0f}) above ML fair value (₹{predicted_price:,.0f})."
        color = "#ef4444"

    return delta_amount, delta_pct, verdict, explanation, color


def predict_product_price(
    product_name: str,
    category: str,
    current_price: Optional[float] = None,
    source: str = "flipkart",
    rating: Optional[float] = None,
) -> Dict[str, Any]:
    """Predict fair market price (INR) and deal verdict for any product or custom spec input."""
    _ensure_artifacts()
    model = _load_model_cached(MODEL_ARTIFACT_PATH, os.path.getmtime(MODEL_ARTIFACT_PATH))
    bench = get_model_benchmark()

    feats = extract_single_product_features(
        product_name=product_name,
        category=category,
        source=source,
        rating=rating,
    )
    feat_df = pd.DataFrame([feats], columns=CATEGORICAL_FEATURES + NUMERIC_FEATURES)
    pred_raw = float(model.predict(feat_df)[0])
    predicted_price = round(max(pred_raw, 500.0), 2)

    clean_curr = _safe_float(current_price, default=None)
    delta_amt, delta_pct, verdict, explanation, badge_color = _classify_deal(clean_curr, predicted_price)

    return {
        "predicted_price": predicted_price,
        "current_price": clean_curr,
        "delta_amount": delta_amt,
        "delta_pct": delta_pct,
        "deal_verdict": verdict,
        "deal_explanation": explanation,
        "badge_color": badge_color,
        "model_name": bench.get("best_model", "XGBRegressor"),
        "extracted_specs": summarize_extracted_specs(product_name, category),
    }


def predict_catalog_prices(df: pd.DataFrame) -> pd.DataFrame:
    """Batch-predict fair market prices and deal signals for a catalog DataFrame."""
    if df is None or df.empty:
        return pd.DataFrame()

    _ensure_artifacts()
    model = _load_model_cached(MODEL_ARTIFACT_PATH, os.path.getmtime(MODEL_ARTIFACT_PATH))

    work = df.copy()
    feat_df = extract_product_features(work)
    preds = np.clip(model.predict(feat_df), 500.0, None)
    work["predicted_price"] = np.round(preds, 2)

    prices = pd.to_numeric(work.get("price"), errors="coerce")
    work["delta_amount"] = np.where(prices > 0, np.round(work["predicted_price"] - prices, 2), np.nan)
    work["delta_pct"] = np.where(
        (prices > 0) & (work["predicted_price"] > 0),
        np.round((work["predicted_price"] - prices) / work["predicted_price"] * 100.0, 1),
        np.nan,
    )
    work["deal_verdict"] = [
        _classify_deal(_safe_float(p, default=None), float(pred))[2]
        for p, pred in zip(prices, work["predicted_price"])
    ]
    return work


def evaluate_deal(
    fk_price: float,
    az_price: Optional[float] = None,
    predicted_price: Optional[float] = None,
    mrp: float = 0.0,
) -> Dict[str, Any]:
    """Evaluate cross-platform arbitrage and ML fair-value buy recommendation."""
    fk_val = _safe_float(fk_price, default=0.0) or 0.0
    az_val = _safe_float(az_price, default=None)
    pred_val = _safe_float(predicted_price, default=None)
    mrp_val = _safe_float(mrp, default=0.0) or 0.0

    if az_val is not None and az_val > 0 and fk_val > 0:
        if az_val < fk_val:
            best_platform, best_price, other_price = "Amazon", az_val, fk_val
        elif fk_val < az_val:
            best_platform, best_price, other_price = "Flipkart", fk_val, az_val
        else:
            best_platform, best_price, other_price = "Tie", fk_val, az_val
        savings = round(other_price - best_price, 2)
        savings_pct = round((savings / max(other_price, 1.0)) * 100.0, 1)
    else:
        best_platform = "Flipkart" if fk_val > 0 else "Amazon"
        best_price = fk_val if fk_val > 0 else (az_val or 0.0)
        savings = 0.0
        savings_pct = 0.0

    _, ml_delta_pct, ml_verdict, ml_expl, ml_color = _classify_deal(
        best_price if best_price > 0 else None,
        pred_val if pred_val and pred_val > 0 else best_price,
    )

    disc_pct = round((mrp_val - best_price) / mrp_val * 100.0, 1) if mrp_val > best_price > 0 else 0.0

    if savings > 0 and pred_val:
        explanation = f"{best_platform} saves ₹{savings:,.0f} ({savings_pct:.1f}%) vs competitor. {ml_expl}"
    elif pred_val:
        explanation = ml_expl
    elif disc_pct >= 15.0:
        explanation = f"{disc_pct:.1f}% off MRP on {best_platform}."
    else:
        explanation = f"Best listed price is ₹{best_price:,.0f} on {best_platform}."

    return {
        "best_platform": best_platform,
        "best_price": round(best_price, 2),
        "savings_vs_competitor": savings,
        "savings_pct": savings_pct,
        "discount_pct": disc_pct,
        "ml_delta_pct": ml_delta_pct,
        "verdict": ml_verdict if pred_val else ("GOOD VALUE" if disc_pct >= 15.0 else "FAIR PRICE"),
        "explanation": explanation,
        "badge_color": ml_color if pred_val else ("#22c55e" if disc_pct >= 15.0 else "#38bdf8"),
    }


@functools.lru_cache(maxsize=8)
def _load_reviews_cached(path: str, mtime: float) -> pd.DataFrame:
    df = pd.read_csv(path)
    df.rename(
        columns={
            "mobilename": "product_name",
            "review_text": "review",
            "reviewtext": "review",
        },
        inplace=True,
    )
    return df


def _canonical_review_model_key(name: str) -> str:
    s = str(name or "").lower()
    s = re.sub(r"\([^)]*\)", "", s)
    s = re.sub(r"\bwith \d+mah.*|\bcharger in the box.*", "", s)
    return re.sub(r"\s+", " ", s).strip()


def _clean_snippet(text: Any) -> str:
    s = str(text or "").strip()
    s = re.sub(r"^\.{2,}\s*", "", s).strip()
    return s[:140]


def get_sentiment_summary(product_name: str, category: str) -> Optional[Dict[str, Any]]:
    """
    Aggregate real review sentiment for a product from *_reviews_with_sentiment.csv.
    Returns None when no real product-matched reviews exist (never fabricates scores).
    """
    if not product_name or not str(product_name).strip():
        return None

    cat_slug = normalize_category(category)
    candidate_files = [
        os.path.join("data", f"{cat_slug}_reviews_with_sentiment.csv"),
    ]
    if cat_slug == "mobiles":
        candidate_files.append(os.path.join("data", "reviews_with_sentiment.csv"))

    reviews_df: Optional[pd.DataFrame] = None
    for rf in candidate_files:
        if os.path.exists(rf):
            try:
                loaded = _load_reviews_cached(rf, os.path.getmtime(rf))
                if "sentiment" in loaded.columns and "review" in loaded.columns:
                    valid_sent = loaded["sentiment"].astype(str).str.strip().str.lower()
                    valid_rows = loaded[valid_sent.isin(["positive", "neutral", "negative"])]
                    # Skip legacy all-Neutral fallback file if real multi-class labels exist elsewhere
                    if not valid_rows.empty and valid_sent[valid_sent.isin(["positive", "neutral", "negative"])].nunique() >= 2:
                        reviews_df = valid_rows.copy()
                        break
                    elif reviews_df is None and not valid_rows.empty:
                        reviews_df = valid_rows.copy()
            except Exception:
                continue

    if reviews_df is None or reviews_df.empty or "product_name" not in reviews_df.columns:
        return None

    p_clean = str(product_name).strip().lower()
    names_lower = reviews_df["product_name"].fillna("").astype(str).str.strip().str.lower()

    # 1. Exact listing title match
    matched = reviews_df[names_lower == p_clean]
    match_scope = "exact_listing"

    # 2. Canonical model family match (e.g. matches color/storage variants of exact model)
    if matched.empty:
        target_key = _canonical_review_model_key(p_clean)
        if target_key:
            model_keys = names_lower.apply(_canonical_review_model_key)
            matched = reviews_df[model_keys == target_key]
            match_scope = "model_family"

    if matched.empty:
        return None

    sent_norm = matched["sentiment"].astype(str).str.strip().str.lower()
    counts = sent_norm.value_counts()
    total = int(len(matched))
    pos_pct = round(int(counts.get("positive", 0)) / total * 100)
    neg_pct = round(int(counts.get("negative", 0)) / total * 100)
    neu_pct = max(0, 100 - pos_pct - neg_pct)

    def _top_snippets(frame: pd.DataFrame, limit: int = 3) -> List[str]:
        if frame.empty:
            return []
        s_col = frame["sentiment"].astype(str).str.strip().str.lower()
        ordered = pd.concat([
            frame[s_col == "positive"],
            frame[s_col == "neutral"],
            frame[s_col == "negative"],
        ])
        out: List[str] = []
        seen = set()
        for raw in ordered["review"].dropna():
            cleaned = _clean_snippet(raw)
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                out.append(cleaned)
            if len(out) >= limit:
                break
        return out

    if "source" in matched.columns:
        src_norm = matched["source"].fillna("").astype(str).str.strip().str.lower()
        fk_snippets = _top_snippets(matched[src_norm == "flipkart"])
        az_snippets = _top_snippets(matched[src_norm == "amazon"])
    else:
        fk_snippets = _top_snippets(matched)
        az_snippets = []

    return {
        "positive": pos_pct,
        "neutral": neu_pct,
        "negative": neg_pct,
        "total_reviews": total,
        "overall_score": round(pos_pct / 100.0, 2),
        "fk_snippets": fk_snippets,
        "az_snippets": az_snippets,
        "match_scope": match_scope,
    }


def compute_price_drop_feed(
    filtered_pairs: List[Tuple[pd.Series, Optional[pd.Series]]],
    selected_category: str = "all",
    top_n: int = 10,
) -> List[Dict[str, Any]]:
    """
    Compute top active markdown / price-drop events across visible product pairs.
    Handles NaN values safely and respects selected_category filtering.
    """
    today = datetime.date.today()
    norm_sel_cat = normalize_category(selected_category) if selected_category else "all"
    events: List[Dict[str, Any]] = []

    def _extract_event(row: Optional[pd.Series], platform: str, p_name: str, row_cat: str) -> None:
        if row is None:
            return
        price_val = _safe_float(row.get("price"), default=None)
        if price_val is None or price_val <= 0:
            return
        mrp_val = _safe_float(row.get("mrp"), default=0.0) or 0.0
        disc_val = _safe_float(row.get("discount"), default=0.0) or 0.0

        if mrp_val > price_val:
            drop_pct = (mrp_val - price_val) / mrp_val * 100.0
        elif disc_val > 0:
            drop_pct = disc_val
        else:
            drop_pct = 0.0

        if drop_pct < 5.0:
            return

        scraped_raw = str(row.get("scraped_at", "")).strip()
        try:
            scraped_date = datetime.datetime.strptime(scraped_raw[:10], "%Y-%m-%d").date()
        except Exception:
            scraped_date = today

        events.append({
            "date": scraped_date.strftime("%Y-%m-%d"),
            "platform": platform,
            "product": p_name,
            "category": row_cat,
            "drop": f"{drop_pct:.1f}%",
            "drop_pct": round(drop_pct, 1),
            "price": f"₹{price_val:,.0f}",
            "price_val": round(price_val, 2),
            "mrp_val": round(mrp_val, 2),
        })

    for fk_row, az_row in filtered_pairs:
        row_cat = normalize_category(fk_row.get("category", "all"))
        if norm_sel_cat != "all" and row_cat != norm_sel_cat:
            continue
        p_name = str(fk_row.get("product_name", "")).strip()
        if not p_name:
            continue
        _extract_event(fk_row, "Flipkart", p_name, row_cat)
        _extract_event(az_row, "Amazon", p_name, row_cat)

    events.sort(key=lambda e: e["drop_pct"], reverse=True)
    seen = set()
    deduped: List[Dict[str, Any]] = []
    for ev in events:
        key = (ev["product"], ev["platform"])
        if key not in seen:
            seen.add(key)
            deduped.append(ev)
        if len(deduped) >= top_n:
            break

    return deduped


def product_matches_query(
    p_name: str, brand_raw: str, brand_norm: str, category: str, query: str
) -> bool:
    """
    Token-based product search with word-boundary-safe synonym expansion and unit normalization.
    """
    if not query or not str(query).strip():
        return True

    q_norm = str(query).lower().strip()
    q_norm = re.sub(r"(\d+)\s*(gb|tb|kg|ton|l|star|rpm|ssd|ram|rom|hz|mp|w)\b", r"\1 \2", q_norm)
    q_clean = re.sub(r"[^a-z0-9\s.]", " ", q_norm)
    tokens = [t.strip() for t in q_clean.split() if t.strip()]
    if not tokens:
        return True

    corpus_raw = f"{p_name or ''} {brand_raw or ''} {brand_norm or ''} {category or ''}".lower()
    corpus_units = re.sub(r"(\d+)\s*(gb|tb|kg|ton|l|star|rpm|ssd|ram|rom|hz|mp|w)\b", r"\1 \2", corpus_raw)

    synonyms: List[str] = []
    if re.search(r"\b(mobile|mobiles|phone|smartphone)\b", corpus_raw):
        synonyms.extend(["phone", "smartphone", "mobile", "handset", "cellphone"])
    if re.search(r"\b(laptop|laptops|notebook|macbook|chromebook)\b", corpus_raw):
        synonyms.extend(["laptop", "notebook", "computer", "pc", "macbook", "chromebook", "ultrabook"])
    if re.search(r"\b(refrigerator|fridge)\b", corpus_raw):
        synonyms.extend(["fridge", "refrigerator", "freezer", "appliance"])
    if re.search(r"\b(washing|washer)\b", corpus_raw):
        synonyms.extend(["washing", "washer", "machine", "laundry", "appliance"])
    if re.search(r"\b(ac|split ac|air conditioner)\b", corpus_raw):
        synonyms.extend(["ac", "air conditioner", "cooler", "split ac", "appliance"])
    if re.search(r"\b(microwave|oven)\b", corpus_raw):
        synonyms.extend(["microwave", "oven", "convection", "tandoor", "appliance"])

    corpus_expanded = f"{corpus_raw} {corpus_units} {' '.join(synonyms)}".lower()
    corpus_clean = re.sub(r"[^a-z0-9\s.]", " ", corpus_expanded)
    corpus_words = set(corpus_clean.split())

    for token in tokens:
        if token in corpus_words:
            continue
        if len(token) >= 3 and (token in corpus_clean or token in corpus_expanded):
            continue
        return False
    return True
