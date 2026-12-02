"""
forecasting.py — Real ML fair-price modeling and model benchmarking pipeline.

Trains and benchmarks gradient-boosted and linear/ensemble regression models
(XGBoost vs scikit-learn candidates) on real scraped product listings across
mobiles, laptops, and home_appliances. Strictly leak-free: uses only intrinsic
product attributes, category, platform, rating, and parsed hardware/appliance
specifications (never mrp or discount).

Usage:
    python forecasting.py
    python forecasting.py --all
    python forecasting.py --category laptops
"""

import argparse
import datetime
import json
import logging
import os
import pickle
import re
import time
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from sklearn.base import clone
from sklearn.compose import ColumnTransformer, TransformedTargetRegressor
from sklearn.ensemble import (
    ExtraTreesRegressor,
    GradientBoostingRegressor,
    HistGradientBoostingRegressor,
    RandomForestRegressor,
)
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge
from sklearn.metrics import (
    mean_absolute_error,
    mean_absolute_percentage_error,
    r2_score,
    root_mean_squared_error,
)
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from xgboost import XGBRegressor

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

DATA_DIR = "data"
MODELS_DIR = "models"
MODEL_ARTIFACT_PATH = os.path.join(MODELS_DIR, "best_price_model.pkl")
XGB_ARTIFACT_PATH = os.path.join(MODELS_DIR, "xgboost_price_model.json")
COMPARISON_ARTIFACT_PATH = os.path.join(MODELS_DIR, "model_comparison.json")

SUPPORTED_CATEGORIES = ("mobiles", "laptops", "home_appliances")

_BRAND_CASING = {
    "lg": "LG", "hp": "HP", "asus": "ASUS", "msi": "MSI", "ifb": "IFB",
    "iqoo": "iQOO", "apple": "Apple", "iphone": "Apple", "ipad": "Apple",
    "macbook": "Apple", "samsung": "Samsung", "galaxy": "Samsung",
    "dell": "Dell", "lenovo": "Lenovo", "acer": "Acer", "whirlpool": "Whirlpool",
    "haier": "Haier", "bosch": "Bosch", "godrej": "Godrej", "voltas": "Voltas",
    "daikin": "Daikin", "motorola": "Motorola", "moto": "Motorola",
    "realme": "Realme", "xiaomi": "Xiaomi", "redmi": "Redmi",
    "oneplus": "OnePlus", "vivo": "Vivo", "oppo": "OPPO", "poco": "POCO",
    "philips": "Philips", "primebook": "Primebook", "infinix": "Infinix",
    "honor": "Honor", "cmf": "CMF by Nothing", "nothing": "Nothing",
    "sony": "Sony", "google": "Google", "pixel": "Google",
}

_KNOWN_BRANDS = (
    "apple", "samsung", "lenovo", "asus", "hp", "dell", "acer", "msi",
    "motorola", "moto", "realme", "xiaomi", "redmi", "oneplus", "vivo", "oppo", "poco",
    "whirlpool", "lg", "ifb", "haier", "bosch", "godrej", "philips",
    "primebook", "infinix", "honor", "iqoo", "nothing", "cmf", "google", "pixel",
    "voltas", "daikin", "hitachi", "panasonic", "carrier", "sony", "neopticon", "warnercann",
)

_APPLIANCE_KEYWORDS = (
    ("ac", ("split ac", " ac ", "air conditioner", "inverter ac", "ton ac", "1.5 ton", "1 ton", "2 ton", "window ac")),
    ("fridge", ("refrigerator", "fridge", "double door", "triple door", "single door", "frost free", "direct cool")),
    ("washer", ("washing machine", "front load", "top load", "washer", "dryer", "fully automatic", "semi automatic")),
    ("microwave", ("microwave", "convection", "solo oven", "grill oven", "oven", "tandoor")),
    ("tv", ("television", " tv ", "smart tv", "oled", "qled", "led tv", "4k tv", "8k tv")),
    ("purifier", ("water purifier", "ro purifier", "uv purifier", "purifier")),
)


def _normalize_category(cat: Any) -> str:
    norm = re.sub(r"\s+", " ", str(cat or "").lower().strip()).replace(" ", "_").replace("-", "_")
    if norm in ("home_appliances", "homeappliances", "appliances", "appliance", "home_appliance", "home"):
        return "home_appliances"
    if norm in ("mobiles", "mobile", "smartphones", "smartphone", "phones", "phone"):
        return "mobiles"
    if norm in ("laptops", "laptop", "notebooks", "notebook", "computers", "pc"):
        return "laptops"
    if norm in ("all", "all_categories", "all_category", "allcategories", "*"):
        return "all"
    return norm or "mobiles"


def _detect_appliance_type(product_name: str) -> str:
    padded = f" {str(product_name or '').lower()} "
    for slug, keywords in _APPLIANCE_KEYWORDS:
        if any(kw in padded for kw in keywords):
            return slug
    return "other"


CATEGORICAL_FEATURES = ["category", "source", "brand", "storage_type", "appliance_type"]
NUMERIC_FEATURES = [
    "rating", "ram_gb", "storage_gb", "cpu_tier", "is_perf_cpu", "is_core_ultra",
    "gpu_vram_gb", "rtx_num", "has_dedicated_gpu", "is_chromebook", "is_gaming",
    "is_flagship_laptop", "is_business_laptop", "is_oled", "is_touch_flip", "is_copilot",
    "is_iphone", "is_pro_max", "is_pro_mobile", "is_5g", "is_edge_fe", "is_budget_mobile",
    "cap_kg", "cap_lit", "cap_ton", "energy_stars", "is_inverter", "is_front_load",
    "is_top_load", "is_double_triple",
]


def detect_brand(product_name: str) -> str:
    """Extract canonical brand name cleanly from a product title."""
    t = str(product_name or "").lower()
    if "cmf" in t:
        return "CMF by Nothing"
    if "iphone" in t or "macbook" in t or "ipad" in t:
        return "Apple"
    if "galaxy" in t:
        return "Samsung"
    for b in _KNOWN_BRANDS:
        if re.search(rf"\b{re.escape(b)}\b", t):
            return _BRAND_CASING.get(b, b.title())
    words = t.split()
    first = words[0] if words else ""
    return _BRAND_CASING.get(first, first.title() if first else "Unknown Brand")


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
                sub["category"] = sub["category"].fillna(cat).apply(_normalize_category)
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
    df["category"] = df["category"].fillna("mobiles").astype(str).apply(_normalize_category)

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
    cat = _normalize_category(category)
    src = str(source or "flipkart").strip().lower()
    brand = detect_brand(title)

    try:
        rating_val = float(rating) if rating is not None and pd.notna(rating) and float(rating) > 0 else np.nan
    except (TypeError, ValueError):
        rating_val = np.nan

    ram_m = re.search(r"\b(2|3|4|6|8|12|16|24|32|48|64)\s*(?:gb|g)\b", t)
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

    if re.search(r"\b(ultra\s*(?:x?9|9)|core\s*i9|ryzen\s*(?:ai\s*)?9|m4\s*max|m3\s*max)\b", t) or (cat == "laptops" and re.search(r"\bi9\b", t)):
        cpu_tier = 7.0
    elif re.search(r"\b(ultra\s*(?:x?7|7))\b", t):
        cpu_tier = 6.0
    elif re.search(r"\b(core\s*i7|core\s*7|ryzen\s*(?:ai\s*)?7|m3|m4)\b", t) or (cat == "laptops" and re.search(r"\bi7\b", t)):
        cpu_tier = 5.0
    elif re.search(r"\b(ultra\s*(?:x?5|5)|m1|m2)\b", t):
        cpu_tier = 4.5
    elif re.search(r"\b(core\s*i5|core\s*5|ryzen\s*5|snapdragon\s*x|a18\s*pro)\b", t) or (cat == "laptops" and re.search(r"\bi5\b", t)):
        cpu_tier = 4.0
    elif re.search(r"\b(core\s*i3|core\s*3|ryzen\s*3)\b", t) or (cat == "laptops" and re.search(r"\bi3\b", t)):
        cpu_tier = 3.0
    elif re.search(r"\b(pentium|athlon|helio|snapdragon)\b", t):
        cpu_tier = 2.0
    elif re.search(r"\b(celeron|kompanio|mt8183|n4020|n4500|n50|n100|processor\s*n\d+)\b", t):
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
        "chromebook" in t or "chrome os" in t or "prime os" in t or "primebook" in t
    )
    is_gaming = int(
        any(k in t for k in ["gaming", "victus", "nitro", "rog", "zephyrus", "tuf", "omen", "predator", "legion"])
    )
    is_flagship_laptop = int(
        cat == "laptops"
        and any(k in t for k in ["zephyrus", "expertbook ultra", "macbook air", "macbook pro", "omen", "thinkpad", "zenbook"])
    )
    is_business_laptop = int(
        cat == "laptops"
        and any(k in t for k in ["expertbook", "thinkpad", "probook", "latitude", "255 g10", "250 g10"])
    )
    is_oled = int("oled" in t or "amoled" in t)
    is_touch_flip = int("touchscreen" in t or "flip" in t)
    is_copilot = int("copilot" in t or "ai pc" in t)

    is_iphone = int("iphone" in t)
    is_pro_max = int("pro max" in t)
    is_pro_mobile = int(cat == "mobiles" and bool(re.search(r"\bpro\b", t)) and not is_pro_max)
    is_5g = int("5g" in t)
    is_edge_fe = int(cat == "mobiles" and any(k in t for k in ["edge", "fe", "ultra", "reno"]))
    is_budget_mobile = int(cat == "mobiles" and not is_5g and not is_iphone)

    app_type = _detect_appliance_type(title) if cat == "home_appliances" else "none"
    kg_m = re.search(r"\b(\d+(?:\.\d+)?)\s*kg\b", t)
    lit_m = re.search(r"\b(\d+)\s*(?:l|litres?|liter)\b", t)
    ton_m = re.search(r"\b(\d+(?:\.\d+)?)\s*ton\b", t)
    star_m = re.search(r"\b([1-5])\s*star\b", t)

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
        "is_edge_fe": is_edge_fe,
        "is_budget_mobile": is_budget_mobile,
        "cap_kg": float(kg_m.group(1)) if kg_m else np.nan,
        "cap_lit": float(lit_m.group(1)) if lit_m else np.nan,
        "cap_ton": float(ton_m.group(1)) if ton_m else np.nan,
        "energy_stars": float(star_m.group(1)) if star_m else np.nan,
        "is_inverter": int("inverter" in t),
        "is_front_load": int("front load" in t),
        "is_top_load": int("top load" in t),
        "is_double_triple": int("double door" in t or "triple door" in t),
    }


def extract_product_features(df: pd.DataFrame) -> pd.DataFrame:
    """Vectorized wrapper extracting feature matrix from product listings DataFrame."""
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
            5.0: "Performance (i7 / Ryzen 7 / M3-M4)",
            6.0: "Pro (Core Ultra 7)",
            7.0: "Flagship (Core Ultra 9 / i9 / Ryzen 9)",
        }
        summary["CPU Tier"] = tier_labels.get(feats["cpu_tier"], str(feats["cpu_tier"]))
    if feats["rtx_num"] > 0:
        summary["GPU"] = f"RTX {int(feats['rtx_num'])} ({int(feats['gpu_vram_gb'])} GB)"
    elif feats["gpu_vram_gb"] > 0:
        summary["GPU VRAM"] = f"{int(feats['gpu_vram_gb'])} GB"
    if feats["is_5g"]:
        summary["Network"] = "5G"
    if pd.notna(feats["cap_kg"]):
        summary["Capacity"] = f"{feats['cap_kg']:g} kg"
    elif pd.notna(feats["cap_lit"]):
        summary["Capacity"] = f"{int(feats['cap_lit'])} L"
    elif pd.notna(feats["cap_ton"]):
        summary["Capacity"] = f"{feats['cap_ton']:g} Ton"
    if pd.notna(feats["energy_stars"]):
        summary["Energy"] = f"{int(feats['energy_stars'])} Star"
    return summary


def _build_preprocessor() -> ColumnTransformer:
    return ColumnTransformer(
        transformers=[
            (
                "num",
                Pipeline([
                    ("imputer", SimpleImputer(strategy="median")),
                    ("scaler", StandardScaler()),
                ]),
                NUMERIC_FEATURES,
            ),
            (
                "cat",
                OneHotEncoder(handle_unknown="ignore", sparse_output=False),
                CATEGORICAL_FEATURES,
            ),
        ]
    )


def _get_candidate_models() -> Tuple[Dict[str, Any], List[str]]:
    """Build candidate estimators and track optional uninstalled libraries."""
    candidates: Dict[str, Any] = {
        "XGBRegressor": XGBRegressor(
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
        ),
        "RandomForestRegressor": RandomForestRegressor(
            n_estimators=300,
            max_depth=16,
            min_samples_leaf=1,
            random_state=42,
            n_jobs=-1,
        ),
        "ExtraTreesRegressor": ExtraTreesRegressor(
            n_estimators=300,
            max_depth=16,
            min_samples_leaf=1,
            random_state=42,
            n_jobs=-1,
        ),
        "HistGradientBoostingRegressor": HistGradientBoostingRegressor(
            max_iter=220,
            max_depth=5,
            learning_rate=0.05,
            min_samples_leaf=2,
            l2_regularization=0.3,
            random_state=42,
        ),
        "GradientBoostingRegressor": GradientBoostingRegressor(
            n_estimators=240,
            max_depth=3,
            learning_rate=0.05,
            subsample=0.85,
            min_samples_leaf=2,
            random_state=42,
        ),
        "Ridge": Ridge(alpha=5.0),
    }

    unavailable: List[str] = []
    try:
        from lightgbm import LGBMRegressor
        candidates["LGBMRegressor"] = LGBMRegressor(
            n_estimators=220, max_depth=4, learning_rate=0.05, random_state=42, verbose=-1
        )
    except ImportError:
        unavailable.append("lightgbm")

    try:
        from catboost import CatBoostRegressor
        candidates["CatBoostRegressor"] = CatBoostRegressor(
            iterations=250, depth=4, learning_rate=0.05, random_seed=42, verbose=0
        )
    except ImportError:
        unavailable.append("catboost")

    return candidates, unavailable


def train_and_evaluate(
    data_dir: str = DATA_DIR,
    models_dir: str = MODELS_DIR,
) -> Dict[str, Any]:
    """Train, cross-validate, benchmark, and persist the best price prediction model."""
    df = load_training_data(data_dir=data_dir)
    X = extract_product_features(df)
    y = df["price"].values.astype(float)
    groups = np.array(
        [canonical_model_group(r["product_name"], r["category"]) for _, r in df.iterrows()]
    )
    n_unique_models = int(len(set(groups)))
    n_splits = min(5, max(2, n_unique_models))
    cv_label = f"{n_splits}-Fold GroupKFold (by canonical model)"

    candidates, unavailable = _get_candidate_models()
    gkf = GroupKFold(n_splits=n_splits)

    comparison: List[Dict[str, Any]] = []
    for name, base_est in candidates.items():
        oof_preds = np.zeros(len(df), dtype=float)
        t0 = time.perf_counter()
        for tr_idx, va_idx in gkf.split(X, y, groups):
            pipe = Pipeline([
                ("prep", _build_preprocessor()),
                (
                    "reg",
                    TransformedTargetRegressor(
                        regressor=clone(base_est),
                        func=np.log1p,
                        inverse_func=np.expm1,
                    ),
                ),
            ])
            pipe.fit(X.iloc[tr_idx], y[tr_idx])
            oof_preds[va_idx] = np.clip(pipe.predict(X.iloc[va_idx]), 500.0, None)
        elapsed = round(time.perf_counter() - t0, 3)

        comparison.append({
            "model": name,
            "mae": round(float(mean_absolute_error(y, oof_preds)), 2),
            "rmse": round(float(root_mean_squared_error(y, oof_preds)), 2),
            "mape": round(float(mean_absolute_percentage_error(y, oof_preds) * 100.0), 2),
            "r2": round(float(r2_score(y, oof_preds)), 4),
            "fit_time_s": elapsed,
            "is_best": False,
        })

    # Rank primarily by lowest CV MAPE% (aligns across ₹6k phones to ₹495k laptops), then MAE, then R²
    comparison.sort(key=lambda row: (row["mape"], row["mae"], -row["r2"]))
    best_row = comparison[0]
    best_row["is_best"] = True
    best_name = best_row["model"]

    # Fit winning pipeline on full dataset
    best_pipeline = Pipeline([
        ("prep", _build_preprocessor()),
        (
            "reg",
            TransformedTargetRegressor(
                regressor=clone(candidates[best_name]),
                func=np.log1p,
                inverse_func=np.expm1,
            ),
        ),
    ])
    best_pipeline.fit(X, y)

    os.makedirs(models_dir, exist_ok=True)
    model_path = os.path.join(models_dir, "best_price_model.pkl")
    with open(model_path, "wb") as f:
        pickle.dump(best_pipeline, f)

    # Also export native XGBoost JSON if XGBRegressor is the winner (clean portable artifact)
    saved_files = [model_path.replace("\\", "/")]
    if best_name == "XGBRegressor":
        xgb_path = os.path.join(models_dir, "xgboost_price_model.json")
        best_pipeline.named_steps["reg"].regressor_.get_booster().save_model(xgb_path)
        saved_files.append(xgb_path.replace("\\", "/"))

    best_r2_row = max(comparison, key=lambda r: r["r2"])
    notes = (
        f"{best_name} achieved the lowest cross-validated MAPE ({best_row['mape']}%) "
        f"and MAE (₹{best_row['mae']:,.0f}) under leak-free {cv_label}."
    )
    if best_r2_row["model"] != best_name:
        notes += (
            f" Note: {best_r2_row['model']} achieved the highest R² ({best_r2_row['r2']}) "
            f"and lowest RMSE (₹{best_r2_row['rmse']:,.0f}) due to smooth log-linear extrapolation on ultra-high-end laptops."
        )

    metadata: Dict[str, Any] = {
        "best_model": best_name,
        "best_metrics": best_row,
        "comparison": comparison,
        "n_samples": int(len(df)),
        "n_unique_models": n_unique_models,
        "cv_strategy": cv_label,
        "target": "price (log1p transformed)",
        "features_used": CATEGORICAL_FEATURES + NUMERIC_FEATURES,
        "categorical_features": CATEGORICAL_FEATURES,
        "numeric_features": NUMERIC_FEATURES,
        "categories": sorted(df["category"].unique().tolist()),
        "optional_models_unavailable": unavailable,
        "saved_files": saved_files,
        "notes": notes,
        "trained_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
    }

    comp_path = os.path.join(models_dir, "model_comparison.json")
    with open(comp_path, "w", encoding="utf-8") as f:
        json.dump(metadata, f, indent=2)
    saved_files.append(comp_path)

    logging.info(f"Trained & saved best model ({best_name}) -> {model_path}")
    return metadata


def load_trained_model(models_dir: str = MODELS_DIR):
    """Load persisted model pipeline, training first if missing."""
    model_path = os.path.join(models_dir, "best_price_model.pkl")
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
    """Predict fair market price (INR) for a single product using the trained ML model."""
    model = load_trained_model(models_dir=models_dir)
    feat_df = pd.DataFrame(
        [extract_single_product_features(product_name, category, source=source, rating=rating)],
        columns=CATEGORICAL_FEATURES + NUMERIC_FEATURES,
    )
    pred = float(model.predict(feat_df)[0])
    return round(max(pred, 500.0), 2)


def main(category: Optional[str] = None, all_categories: bool = False) -> Dict[str, Any]:
    """Entry point for CLI and pipeline.py integration."""
    if category:
        logging.info(f"Training unified multi-category ML pricing model (triggered for '{category}')...")
    else:
        logging.info("Training unified multi-category ML pricing model...")

    summary = train_and_evaluate()
    logging.info("Model Benchmark (%s, n=%d, unique_models=%d):",
                 summary["cv_strategy"], summary["n_samples"], summary["n_unique_models"])
    for row in summary["comparison"]:
        marker = " [BEST]" if row["is_best"] else ""
        logging.info(
            "  %-30s MAE=₹%9.1f  RMSE=₹%9.1f  MAPE=%5.2f%%  R2=%.4f%s",
            row["model"], row["mae"], row["rmse"], row["mape"], row["r2"], marker,
        )
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Train and benchmark ML price prediction models")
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
