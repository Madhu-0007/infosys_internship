"""
forecasting.py — Leak-free XGBoost fair-price model training and inference.

Trains a single XGBRegressor pipeline on real scraped product listings across
mobiles, laptops, and home_appliances using intrinsic product metadata, rating,
and parsed hardware/appliance specifications (never mrp or discount).

Usage:
    python forecasting.py
    python forecasting.py --all
    python forecasting.py --category laptops
"""

import argparse
import datetime
import logging
import os
import pickle
import re
import time
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer, TransformedTargetRegressor
from sklearn.impute import SimpleImputer
from sklearn.metrics import (
    mean_absolute_error,
    mean_absolute_percentage_error,
    r2_score,
    root_mean_squared_error,
)
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder
from xgboost import XGBRegressor

from core.appliances import get_appliance_type
from core.brands import extract_brand, normalize_category

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

DATA_DIR = "data"
MODELS_DIR = "models"
MODEL_ARTIFACT_PATH = os.path.join(MODELS_DIR, "xgb_price_model.pkl")

SUPPORTED_CATEGORIES = ("mobiles", "laptops", "home_appliances")

CATEGORICAL_FEATURES = ["category", "source", "brand", "storage_type", "appliance_type"]
NUMERIC_FEATURES = [
    "rating", "ram_gb", "storage_gb", "cpu_tier", "is_perf_cpu", "is_core_ultra",
    "gpu_vram_gb", "rtx_num", "has_dedicated_gpu", "is_chromebook", "is_gaming",
    "is_flagship_laptop", "is_business_laptop", "is_oled", "is_touch_flip", "is_copilot",
    "is_iphone", "is_pro_max", "is_pro_mobile", "is_5g", "is_ultra_mobile",
    "is_lite_mobile", "is_budget_mobile",
    "cap_kg", "cap_lit", "cap_ton", "energy_stars", "screen_inch", "power_watts",
    "is_inverter", "is_front_load", "is_top_load", "is_semi_auto", "is_fully_auto",
    "is_washer_only", "is_double_triple", "is_4k_smart", "is_solo_microwave", "is_convection",
]


def _classify_appliance_for_ml(title: str) -> str:
    """Classify appliance type and rescue truncated Flipkart titles via domain keywords."""
    app_type = get_appliance_type(title)
    if app_type != "Other Appliances":
        return app_type
    t = str(title or "").lower()
    if any(k in t for k in ("ecobubble", "pulsator", "aero dry", "ai wash", "washer only", "washing")):
        return "Washing Machines"
    if any(k in t for k in ("magnetron", "auto cook", "rotisserie", "air fry")):
        return "Microwaves & Ovens"
    if any(k in t for k in ("split inverter", "ton ", "cooling")):
        return "Air Conditioners"
    if any(k in t for k in ("frost free", "side by side", "convertible")):
        return "Refrigerators"
    if any(k in t for k in ("cadr", "hepa", "airshield")):
        return "Air Purifiers"
    return app_type


def canonical_model_group(title: str, category: str) -> str:
    """Group matched platform pairs and phone color variants to prevent CV leakage."""
    t = str(title or "").lower()
    if category == "mobiles":
        t = re.sub(r"\([^,]+,\s*(\d+\s*(?:gb|tb))\)", r"(\1)", t)
    s = re.sub(r"\s+", " ", t).strip()[:60]
    return f"{category}::{s}"


def load_training_data(data_dir: str = DATA_DIR) -> pd.DataFrame:
    """Load real matched product listings across supported categories."""
    frames: List[pd.DataFrame] = []
    for cat in SUPPORTED_CATEGORIES:
        fp = os.path.join(data_dir, f"{cat}_matched_products.csv")
        if os.path.exists(fp):
            sub = pd.read_csv(fp)
            if "category" not in sub.columns or sub["category"].isna().all():
                sub["category"] = cat
            else:
                sub["category"] = sub["category"].fillna(cat).apply(normalize_category)
            frames.append(sub)

    if not frames:
        hist_fp = os.path.join(data_dir, "price_history.csv")
        if os.path.exists(hist_fp):
            frames.append(pd.read_csv(hist_fp))

    if not frames:
        raise FileNotFoundError(f"No product datasets found in '{data_dir}'.")

    df = pd.concat(frames, ignore_index=True)

    # Exclude synthetic MATCH_LIVE_* placeholder entries if present
    if "matched_id" in df.columns:
        df = df[~df["matched_id"].astype(str).str.startswith("MATCH_LIVE")].copy()

    df["price"] = pd.to_numeric(df["price"], errors="coerce")
    df = df.dropna(subset=["price", "product_name"]).copy()
    df = df[df["price"] > 0].copy()

    if "scraped_at" in df.columns:
        df["_scraped_ts"] = pd.to_datetime(df["scraped_at"], errors="coerce")
        df = df.sort_values("_scraped_ts")
        df = df.drop(columns=["_scraped_ts"])

    if "source" not in df.columns:
        df["source"] = "flipkart"
    df["source"] = df["source"].fillna("flipkart").astype(str).str.strip().str.lower()
    df["category"] = df["category"].fillna("mobiles").astype(str).apply(normalize_category)

    dedup_cols = [c for c in ("source", "product_name") if c in df.columns]
    if dedup_cols:
        df = df.drop_duplicates(subset=dedup_cols, keep="last")

    return df.reset_index(drop=True)


def extract_single_product_features(
    product_name: str,
    category: str,
    source: str = "flipkart",
    rating: Optional[float] = None,
) -> Dict[str, Any]:
    """Extract leak-free structured features from product metadata and title."""
    title = str(product_name or "")
    t = title.lower()
    cat = normalize_category(category) or "mobiles"
    src = str(source or "flipkart").strip().lower()
    brand = extract_brand(title)
    t_nocolor = re.sub(r"\([^)]*\)", " ", t) if cat == "mobiles" else t

    try:
        rating_val = float(rating) if rating is not None and pd.notna(rating) and float(rating) > 0 else np.nan
    except (TypeError, ValueError):
        rating_val = np.nan

    ram_m = re.search(r"\b(2|3|4|6|8|12|16|24|32|36|48|64)\s*(?:gb|g)\b", t)
    ram_gb = float(ram_m.group(1)) if ram_m else np.nan

    tb_m = re.search(r"\b(1|2|4)\s*(?:tb|t)\b", t)
    gb_matches = [int(x) for x in re.findall(r"\b(32|64|128|256|512)\s*(?:gb|g)\b", t)]
    if tb_m:
        storage_gb = float(tb_m.group(1)) * 1024.0
    elif gb_matches:
        storage_gb = float(max(gb_matches))
    else:
        storage_gb = np.nan

    if pd.notna(ram_gb) and pd.notna(storage_gb) and ram_gb >= 64 and storage_gb == ram_gb:
        ram_gb = np.nan

    storage_type = (
        "ssd" if "ssd" in t else "emmc" if "emmc" in t else "ufs" if "ufs" in t else "none"
    )

    if re.search(r"\b(ultra\s*(?:x?9|9)|core\s*i9|ryzen\s*(?:ai\s*)?9|m[3-6]\s*max|m6)\b", t) or (
        cat == "laptops" and re.search(r"\bi9\b", t)
    ):
        cpu_tier = 7.0
    elif re.search(r"\b(ultra\s*(?:x?7|7)|m[3-6]\s*pro)\b", t):
        cpu_tier = 6.0
    elif re.search(r"\b(core\s*i7|core\s*7|ryzen\s*(?:ai\s*)?7|m3|m4|m5)\b", t) or (
        cat == "laptops" and re.search(r"\bi7\b", t)
    ):
        cpu_tier = 5.0
    elif re.search(r"\b(ultra\s*(?:x?5|5)|m1|m2)\b", t):
        cpu_tier = 4.5
    elif re.search(r"\b(core\s*i5|core\s*5|ryzen\s*5|snapdragon\s*x|a18\s*pro)\b", t) or (
        cat == "laptops" and re.search(r"\bi5\b", t)
    ):
        cpu_tier = 4.0
    elif re.search(r"\b(core\s*i3|core\s*3|ryzen\s*3)\b", t) or (
        cat == "laptops" and re.search(r"\bi3\b", t)
    ):
        cpu_tier = 3.0
    elif re.search(r"\b(pentium|athlon|helio|snapdragon)\b", t):
        cpu_tier = 2.0
    elif re.search(r"\b(celeron|kompanio|mt81\d+|n4020|n4500|n50|n100|processor\s*n\d+)\b", t):
        cpu_tier = 1.0
    else:
        cpu_tier = 0.0

    is_perf_cpu = int(bool(re.search(r"\b\d{3,4}(?:h|hx|hs)\b|\b(?:210|240|358|386)\s*h\b", t)))
    is_core_ultra = int("core ultra" in t or "ultra x" in t)

    vram_m = re.search(r"\b(\d+)\s*gb\s*graphics\b", t)
    rtx_m = re.search(r"\brtx\s*(\d{4})\b", t)
    rtx_num = float(rtx_m.group(1)) if rtx_m else 0.0
    if vram_m:
        gpu_vram_gb = float(vram_m.group(1))
    elif rtx_num >= 4080:
        gpu_vram_gb = 12.0
    elif rtx_num >= 4060 or rtx_num == 5050:
        gpu_vram_gb = 8.0
    elif rtx_num in (4050, 3060):
        gpu_vram_gb = 6.0
    elif rtx_num in (2050, 3050) or "geforce" in t or "gtx" in t:
        gpu_vram_gb = 4.0
    else:
        gpu_vram_gb = 0.0
    has_dedicated_gpu = int(gpu_vram_gb > 0 or rtx_num > 0 or "geforce" in t)

    is_chromebook = int(
        "chromebook" in t or "chrome os" in t or "prime os" in t or "primebook" in t or "jiobook" in t
    )
    is_gaming = int(
        any(k in t for k in ("gaming", "victus", "nitro", "rog", "zephyrus", "tuf", "omen", "predator", "legion", "loq"))
    )
    is_flagship_laptop = int(
        cat == "laptops"
        and any(k in t for k in ("zephyrus", "expertbook ultra", "macbook air", "macbook pro", "omen", "thinkpad", "zenbook", "proled"))
    )
    is_business_laptop = int(
        cat == "laptops"
        and any(k in t for k in ("expertbook", "thinkpad", "probook", "latitude", "255 g10", "250 g10"))
    )
    is_oled = int("oled" in t or "amoled" in t or "proled" in t or "mini led" in t or "qled" in t)
    is_touch_flip = int("touchscreen" in t or "flip" in t)
    is_copilot = int("copilot" in t or "ai pc" in t)

    is_iphone = int("iphone" in t_nocolor)
    is_pro_max = int("pro max" in t_nocolor or "iphone duo" in t_nocolor)
    is_pro_mobile = int(cat == "mobiles" and bool(re.search(r"\bpro\b", t_nocolor)) and not is_pro_max)
    is_5g = int("5g" in t)
    is_ultra_mobile = int(cat == "mobiles" and bool(re.search(r"\b(ultra|fold|flip|edge|fe)\b", t_nocolor)))
    is_lite_mobile = int(
        cat == "mobiles"
        and bool(re.search(r"\b(lite|ce\s*\d*|c\d{2}|a1\d|m1\d|f\d{2}|g\d{2}|p\dx|t\dx|k\d{2}x)\b", t_nocolor))
    )
    is_budget_mobile = int(cat == "mobiles" and not is_5g and not is_iphone)

    app_type = _classify_appliance_for_ml(title) if cat == "home_appliances" else "none"
    kg_m = re.search(r"\b(\d+(?:\.\d+)?)\s*kg\b", t)
    lit_m = re.search(r"\b(\d+)\s*(?:l|litres?|liters?)\b", t)
    ton_m = re.search(r"\b(\d+(?:\.\d+)?)\s*ton\b", t)
    star_m = re.search(r"\b([1-5])\s*star\b", t)
    inch_m = re.search(r"\b(\d{2}(?:\.\d+)?)\s*(?:inch|\")\b", t)
    watt_m = re.search(r"\b(\d{3,4})\s*(?:w|watt|watts)\b", t)

    return {
        "category": cat,
        "source": src,
        "brand": brand,
        "storage_type": storage_type,
        "appliance_type": app_type,
        "rating": rating_val,
        "ram_gb": ram_gb,
        "storage_gb": storage_gb,
        "cpu_tier": cpu_tier,
        "is_perf_cpu": is_perf_cpu,
        "is_core_ultra": is_core_ultra,
        "gpu_vram_gb": gpu_vram_gb,
        "rtx_num": rtx_num,
        "has_dedicated_gpu": has_dedicated_gpu,
        "is_chromebook": is_chromebook,
        "is_gaming": is_gaming,
        "is_flagship_laptop": is_flagship_laptop,
        "is_business_laptop": is_business_laptop,
        "is_oled": is_oled,
        "is_touch_flip": is_touch_flip,
        "is_copilot": is_copilot,
        "is_iphone": is_iphone,
        "is_pro_max": is_pro_max,
        "is_pro_mobile": is_pro_mobile,
        "is_5g": is_5g,
        "is_ultra_mobile": is_ultra_mobile,
        "is_lite_mobile": is_lite_mobile,
        "is_budget_mobile": is_budget_mobile,
        "cap_kg": float(kg_m.group(1)) if kg_m else np.nan,
        "cap_lit": float(lit_m.group(1)) if lit_m else np.nan,
        "cap_ton": float(ton_m.group(1)) if ton_m else np.nan,
        "energy_stars": float(star_m.group(1)) if star_m else np.nan,
        "screen_inch": float(inch_m.group(1)) if inch_m else np.nan,
        "power_watts": float(watt_m.group(1)) if watt_m else np.nan,
        "is_inverter": int("inverter" in t),
        "is_front_load": int("front load" in t),
        "is_top_load": int("top load" in t),
        "is_semi_auto": int("semi automatic" in t),
        "is_fully_auto": int("fully automatic" in t),
        "is_washer_only": int("washer only" in t),
        "is_double_triple": int("double door" in t or "triple door" in t or "side by side" in t),
        "is_4k_smart": int("4k" in t or "ultra hd" in t),
        "is_solo_microwave": int("solo" in t),
        "is_convection": int("convection" in t),
    }


def extract_product_features(df: pd.DataFrame) -> pd.DataFrame:
    """Extract feature matrix from a product listings DataFrame."""
    records = [
        extract_single_product_features(
            product_name=row.get("product_name", ""),
            category=row.get("category", "mobiles"),
            source=row.get("source", "flipkart"),
            rating=row.get("rating", None),
        )
        for _, row in df.iterrows()
    ]
    return pd.DataFrame(records, columns=CATEGORICAL_FEATURES + NUMERIC_FEATURES)


def summarize_extracted_specs(product_name: str, category: str) -> Dict[str, Any]:
    """Return a clean human-readable summary of parsed specs for UI display."""
    feats = extract_single_product_features(product_name, category)
    summary: Dict[str, Any] = {"Brand": feats["brand"]}
    if feats["appliance_type"] != "none":
        summary["Appliance"] = feats["appliance_type"]
    if pd.notna(feats["ram_gb"]):
        summary["RAM"] = f"{int(feats['ram_gb'])} GB"
    if pd.notna(feats["storage_gb"]):
        gb = int(feats["storage_gb"])
        summary["Storage"] = f"{gb // 1024} TB" if gb >= 1024 else f"{gb} GB"
    if feats["cpu_tier"] > 0:
        tier_labels = {
            1.0: "Entry (Celeron/Kompanio)",
            2.0: "Budget (Pentium/Athlon/Snapdragon)",
            3.0: "Mainstream (i3 / Ryzen 3)",
            4.0: "Mid-Range (i5 / Ryzen 5)",
            4.5: "Upper-Mid (Core Ultra 5 / M1-M2)",
            5.0: "Performance (i7 / Ryzen 7 / M3-M5)",
            6.0: "Pro (Core Ultra 7 / M-Pro)",
            7.0: "Flagship (Core Ultra 9 / i9 / M-Max)",
        }
        summary["CPU Tier"] = tier_labels.get(feats["cpu_tier"], str(feats["cpu_tier"]))
    if feats["rtx_num"] > 0:
        summary["GPU"] = f"RTX {int(feats['rtx_num'])} ({int(feats['gpu_vram_gb'])} GB)"
    elif feats["gpu_vram_gb"] > 0:
        summary["GPU VRAM"] = f"{int(feats['gpu_vram_gb'])} GB"
    if feats["is_5g"]:
        summary["Network"] = "5G"
    if pd.notna(feats["screen_inch"]):
        summary["Display"] = f"{feats['screen_inch']:g} inch"
    if feats["is_4k_smart"]:
        summary["Resolution"] = "4K Ultra HD"
    if pd.notna(feats["cap_kg"]):
        summary["Capacity"] = f"{feats['cap_kg']:g} kg"
    elif pd.notna(feats["cap_lit"]):
        summary["Capacity"] = f"{int(feats['cap_lit'])} L"
    elif pd.notna(feats["cap_ton"]):
        summary["Capacity"] = f"{feats['cap_ton']:g} Ton"
    if pd.notna(feats["energy_stars"]):
        summary["Energy"] = f"{int(feats['energy_stars'])} Star"
    if pd.notna(feats["power_watts"]):
        summary["Power"] = f"{int(feats['power_watts'])} W"
    return summary


def _build_pipeline() -> Pipeline:
    """Build leak-free preprocessing + log-target XGBoost regression pipeline."""
    preprocessor = ColumnTransformer(
        transformers=[
            ("num", SimpleImputer(strategy="median"), NUMERIC_FEATURES),
            ("cat", OneHotEncoder(handle_unknown="ignore", sparse_output=False), CATEGORICAL_FEATURES),
        ]
    )
    xgb = XGBRegressor(
        objective="reg:absoluteerror",
        n_estimators=260,
        max_depth=4,
        learning_rate=0.05,
        subsample=0.85,
        colsample_bytree=0.85,
        reg_alpha=0.1,
        reg_lambda=1.2,
        min_child_weight=1,
        random_state=42,
        verbosity=0,
    )
    return Pipeline([
        ("prep", preprocessor),
        ("reg", TransformedTargetRegressor(regressor=xgb, func=np.log1p, inverse_func=np.expm1)),
    ])


def _compute_bucket_metrics(
    y_true: np.ndarray,
    xgb_pred: np.ndarray,
    base_pred: np.ndarray,
) -> List[Dict[str, Any]]:
    """Compute Median APE, MAPE, and MAE across price tiers."""
    buckets = [
        ("< ₹15k", y_true < 15_000),
        ("₹15k – ₹40k", (y_true >= 15_000) & (y_true < 40_000)),
        ("₹40k – ₹80k", (y_true >= 40_000) & (y_true < 80_000)),
        ("₹80k+", y_true >= 80_000),
    ]
    rows: List[Dict[str, Any]] = []
    for label, mask in buckets:
        n = int(mask.sum())
        if n == 0:
            continue
        yb, xb, bb = y_true[mask], xgb_pred[mask], base_pred[mask]
        x_ape = np.abs(yb - xb) / yb * 100.0
        b_ape = np.abs(yb - bb) / yb * 100.0
        rows.append({
            "bucket": label,
            "n": n,
            "xgb_median_ape": round(float(np.median(x_ape)), 2),
            "xgb_mape": round(float(np.mean(x_ape)), 2),
            "xgb_mae": round(float(np.mean(np.abs(yb - xb))), 0),
            "baseline_median_ape": round(float(np.median(b_ape)), 2),
            "baseline_mape": round(float(np.mean(b_ape)), 2),
        })
    return rows


def train_and_evaluate(
    data_dir: str = DATA_DIR,
    models_dir: str = MODELS_DIR,
) -> Dict[str, Any]:
    """Cross-validate XGBoost (log1p target) vs Category+Brand median baseline, and persist."""
    df = load_training_data(data_dir=data_dir)
    X = extract_product_features(df)
    y = df["price"].values.astype(float)
    groups = np.array(
        [canonical_model_group(r["product_name"], r["category"]) for _, r in df.iterrows()]
    )
    n_unique_models = int(len(set(groups)))
    n_splits = min(5, max(2, n_unique_models))
    cv_label = f"{n_splits}-Fold GroupKFold (by canonical model)"

    cats = X["category"].values
    brands = X["brand"].values

    gkf = GroupKFold(n_splits=n_splits)
    oof_preds = np.zeros(len(df), dtype=float)
    base_oof = np.zeros(len(df), dtype=float)

    t0 = time.perf_counter()
    for tr_idx, va_idx in gkf.split(X, y, groups):
        # Out-of-fold Category + Brand median baseline (fallback: category median -> global median)
        tr_ref = pd.DataFrame({"cat": cats[tr_idx], "brand": brands[tr_idx], "y": y[tr_idx]})
        cb_med = tr_ref.groupby(["cat", "brand"])["y"].median().to_dict()
        c_med = tr_ref.groupby("cat")["y"].median().to_dict()
        g_med = float(np.median(y[tr_idx]))
        base_oof[va_idx] = [
            cb_med.get((cats[i], brands[i]), c_med.get(cats[i], g_med)) for i in va_idx
        ]

        fold_pipe = _build_pipeline()
        fold_pipe.fit(X.iloc[tr_idx], y[tr_idx])
        oof_preds[va_idx] = np.clip(fold_pipe.predict(X.iloc[va_idx]), 500.0, None)
    elapsed = round(time.perf_counter() - t0, 3)

    final_pipeline = _build_pipeline()
    final_pipeline.fit(X, y)

    xgb_ape = np.abs(y - oof_preds) / y * 100.0
    base_ape = np.abs(y - base_oof) / y * 100.0

    xgb_mape = float(mean_absolute_percentage_error(y, oof_preds) * 100.0)
    xgb_med_ape = float(np.median(xgb_ape))
    xgb_mae = float(mean_absolute_error(y, oof_preds))
    xgb_rmse = float(root_mean_squared_error(y, oof_preds))
    xgb_r2 = float(r2_score(y, oof_preds))

    base_mape = float(mean_absolute_percentage_error(y, base_oof) * 100.0)
    base_med_ape = float(np.median(base_ape))
    base_mae = float(mean_absolute_error(y, base_oof))
    base_r2 = float(r2_score(y, base_oof))

    metadata: Dict[str, Any] = {
        "model": "XGBRegressor",
        "mae": round(xgb_mae, 2),
        "rmse": round(xgb_rmse, 2),
        "mape": round(xgb_mape, 2),
        "median_ape": round(xgb_med_ape, 2),
        "r2": round(xgb_r2, 4),
        "baseline_name": "Category + Brand Median",
        "baseline_mae": round(base_mae, 2),
        "baseline_mape": round(base_mape, 2),
        "baseline_median_ape": round(base_med_ape, 2),
        "baseline_r2": round(base_r2, 4),
        "mape_improvement_pct": round((base_mape - xgb_mape) / max(base_mape, 1e-6) * 100.0, 1),
        "median_ape_improvement_pct": round((base_med_ape - xgb_med_ape) / max(base_med_ape, 1e-6) * 100.0, 1),
        "mae_improvement_pct": round((base_mae - xgb_mae) / max(base_mae, 1e-6) * 100.0, 1),
        "price_buckets": _compute_bucket_metrics(y, oof_preds, base_oof),
        "fit_time_s": elapsed,
        "n_samples": int(len(df)),
        "n_unique_models": n_unique_models,
        "cv_strategy": cv_label,
        "target": "log1p(price) -> expm1",
        "features_used": CATEGORICAL_FEATURES + NUMERIC_FEATURES,
        "categories": sorted(df["category"].unique().tolist()),
        "trained_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
    }

    os.makedirs(models_dir, exist_ok=True)
    model_path = os.path.join(models_dir, "xgb_price_model.pkl")
    with open(model_path, "wb") as f:
        pickle.dump({"pipeline": final_pipeline, "metadata": metadata}, f)

    logging.info("Trained & saved XGBRegressor -> %s", model_path)
    return metadata


def load_trained_artifact(models_dir: str = MODELS_DIR) -> Dict[str, Any]:
    """Load persisted XGBoost pipeline + metadata, training first if missing."""
    model_path = os.path.join(models_dir, "xgb_price_model.pkl")
    if not os.path.exists(model_path):
        train_and_evaluate(models_dir=models_dir)
    with open(model_path, "rb") as f:
        return pickle.load(f)


def predict_fair_price(
    product_name: str,
    category: str,
    source: str = "flipkart",
    rating: Optional[float] = None,
    models_dir: str = MODELS_DIR,
) -> float:
    """Predict fair market price (INR) for a single product using XGBRegressor."""
    model = load_trained_artifact(models_dir=models_dir)["pipeline"]
    feat_df = pd.DataFrame(
        [extract_single_product_features(product_name, category, source=source, rating=rating)],
        columns=CATEGORICAL_FEATURES + NUMERIC_FEATURES,
    )
    pred = float(model.predict(feat_df)[0])
    return round(max(pred, 500.0), 2)


def main(category: Optional[str] = None, all_categories: bool = False) -> Dict[str, Any]:
    """Entry point for CLI and pipeline.py integration."""
    if category:
        logging.info("Training XGBRegressor pricing model (triggered for '%s')...", category)
    else:
        logging.info("Training XGBRegressor pricing model...")

    meta = train_and_evaluate()
    logging.info(
        "%s (%s, n=%d, unique_models=%d): MedAPE=%.2f%% (%.1f%% better vs baseline %.2f%%) | "
        "MAPE=%.2f%% (%.1f%% better vs %.2f%%) | MAE=₹%.0f | RMSE=₹%.0f | R2=%.4f",
        meta["model"], meta["cv_strategy"], meta["n_samples"], meta["n_unique_models"],
        meta["median_ape"], meta["median_ape_improvement_pct"], meta["baseline_median_ape"],
        meta["mape"], meta["mape_improvement_pct"], meta["baseline_mape"],
        meta["mae"], meta["rmse"], meta["r2"],
    )
    for b in meta.get("price_buckets", []):
        logging.info(
            "  %-12s n=%3d | XGB MedAPE=%5.2f%% MAPE=%5.2f%% MAE=₹%7.0f | Baseline MedAPE=%5.2f%% MAPE=%5.2f%%",
            b["bucket"], b["n"], b["xgb_median_ape"], b["xgb_mape"], b["xgb_mae"],
            b["baseline_median_ape"], b["baseline_mape"],
        )
    return meta


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Train XGBoost fair-price prediction model")
    parser.add_argument(
        "--category", "-c",
        type=str,
        choices=list(SUPPORTED_CATEGORIES),
        help="Optional category trigger (trains unified multi-category model)",
    )
    parser.add_argument(
        "--all", "-a",
        action="store_true",
        dest="all_categories",
        help="Train across all configured categories",
    )
    args = parser.parse_args()
    main(category=args.category, all_categories=args.all_categories)
