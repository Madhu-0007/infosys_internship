"""
matcher.py — Cross-competitor product matching engine (Flipkart vs Amazon).

Matches products across Flipkart and Amazon using brand validation,
hardware/appliance specification extraction, and optimal greedy bipartite
scoring on normalized title tokens.
"""

import argparse
import logging
import os
import re

import pandas as pd

KNOWN_BRANDS = [
    "apple", "samsung", "lenovo", "asus", "hp", "dell", "acer", "msi",
    "motorola", "realme", "xiaomi", "redmi", "oneplus", "vivo", "oppo", "poco",
    "whirlpool", "lg", "ifb", "haier", "bosch", "godrej", "philips",
    "primebook", "infinix", "honor", "iqoo", "voltas", "daikin", "sony",
    "google", "nothing", "cmf", "panasonic", "hitachi", "carrier", "midea",
    "havells", "bajaj", "crompton", "kent", "aquaguard", "eureka", "dyson",
    "thomson", "tcl", "hisense", "nokia", "lava", "tecno", "chuwi",
    "avita", "zebronics", "gigabyte", "marq",
]

BRAND_ALIASES = {
    "iphone": "apple",
    "ipad": "apple",
    "macbook": "apple",
    "galaxy": "samsung",
    "moto": "motorola",
    "pixel": "google",
}

UNIFIED_COLUMNS = [
    "matched_id", "product_id", "category", "product_name",
    "source", "price", "mrp", "discount", "rating", "url", "scraped_at",
]

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")


def clean_text(text: str) -> str:
    """Normalize product title by lowercasing and stripping boilerplate noise."""
    if not isinstance(text, str):
        return ""
    text = text.lower()
    text = re.sub(
        r"\b(intel|amd|nvidia|graphics|laptop|notebook|thin and light|smartchoice|with|for|in|and)\b",
        " ",
        text,
    )
    text = re.sub(r"[^\w\s.]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def extract_brand(title: str) -> str:
    """Detect canonical lowercase brand name from product title."""
    if not isinstance(title, str) or not title.strip():
        return "unknown"
    title_lower = title.lower()
    for brand in KNOWN_BRANDS:
        if re.search(rf"\b{re.escape(brand)}\b", title_lower):
            return brand
    for alias, canonical in BRAND_ALIASES.items():
        if re.search(rf"\b{re.escape(alias)}\b", title_lower):
            return canonical
    words = re.findall(r"[a-z]{2,}", title_lower)
    return words[0] if words else "unknown"


def extract_specs(title: str) -> dict:
    """Extract key hardware and home-appliance specifications from a product title."""
    t = str(title).lower()
    specs = {}

    # Storage first (1tb/2tb/4tb or 32/64/128/256/512 gb)
    tb = re.search(r"\b([124])\s*(?:tb|t)\b", t)
    storage_gb = re.search(r"\b(32|64|128|256|512)\s*(?:gb|g)\b", t)
    if tb:
        specs["storage"] = f"{tb.group(1)}tb"
    elif storage_gb:
        specs["storage"] = f"{storage_gb.group(1)}gb"

    # Explicit RAM (paired with ddr/ram or followed by '/<storage>')
    ram = re.search(
        r"\b(4|6|8|12|16|24|32|48|64)\s*(?:gb|g)\s*(?:ddr\d\w*|lpddr\d\w*|ram)\b", t
    ) or re.search(
        r"\b(4|6|8|12|16|24|32)\s*(?:gb|g)\s*/\s*(?:32|64|128|256|512|[124]\s*tb)", t
    )
    if ram:
        specs["ram"] = f"{ram.group(1)}gb"

    # Processor family & model
    cpu = re.search(
        r"\b(i3|i5|i7|i9|core\s*[3579]|core\s*ultra\s*[579]|ryzen\s*[3579]|"
        r"celeron|pentium|m[1-4]|kompanio|snapdragon)\b",
        t,
    )
    if cpu:
        specs["cpu"] = re.sub(r"\s+", "", cpu.group(1))

    cpu_model = re.search(r"\b([157]\d{3}[a-z]|n\d{3,4}|[12]\d{2}[uhv])\b", t)
    if cpu_model:
        specs["cpu_model"] = cpu_model.group(1)

    # Home-appliance specs
    cap_kg = re.search(r"\b(\d+(?:\.\d+)?)\s*(?:kg)\b", t)
    cap_l = re.search(r"\b(\d{2,4})\s*(?:l|litres?|liters?)\b", t)
    cap_ton = re.search(r"\b(\d+(?:\.\d+)?)\s*(?:ton)\b", t)
    if cap_kg:
        specs["capacity"] = f"{cap_kg.group(1)}kg"
    elif cap_l:
        specs["capacity"] = f"{cap_l.group(1)}l"
    elif cap_ton:
        specs["capacity"] = f"{cap_ton.group(1)}ton"

    star = re.search(r"\b([1-5])\s*star\b", t)
    if star:
        specs["star"] = f"{star.group(1)}star"

    appliance_type = re.search(
        r"\b(front load|top load|semi automatic|fully automatic|"
        r"single door|double door|triple door|side by side|"
        r"split|window|convection|solo|grill)\b",
        t,
    )
    if appliance_type:
        specs["appliance_type"] = appliance_type.group(1)

    return specs


def compute_match_score(title_a: str, title_b: str) -> float:
    """Compute matching confidence between two product titles (0.0 to 1.0)."""
    brand_a = extract_brand(title_a)
    brand_b = extract_brand(title_b)
    if brand_a != "unknown" and brand_b != "unknown" and brand_a != brand_b:
        return 0.0

    specs_a = extract_specs(title_a)
    specs_b = extract_specs(title_b)

    # Hard gates on incompatible specifications
    for key in ("cpu_model", "cpu", "capacity", "appliance_type"):
        if key in specs_a and key in specs_b and specs_a[key] != specs_b[key]:
            return 0.0

    for key in ("storage", "ram", "star"):
        if key in specs_a and key in specs_b and specs_a[key] != specs_b[key]:
            return 0.2

    tokens_a = set(clean_text(title_a).split())
    tokens_b = set(clean_text(title_b).split())
    if not tokens_a or not tokens_b:
        return 0.0

    score = (2.0 * len(tokens_a & tokens_b)) / (len(tokens_a) + len(tokens_b))

    if specs_a.get("cpu_model") and specs_a.get("cpu_model") == specs_b.get("cpu_model"):
        score = min(1.0, score + 0.3)
    if specs_a.get("cpu") and specs_a.get("cpu") == specs_b.get("cpu"):
        score = min(1.0, score + 0.15)
    if specs_a.get("storage") and specs_a.get("storage") == specs_b.get("storage"):
        score = min(1.0, score + 0.1)
    if specs_a.get("capacity") and specs_a.get("capacity") == specs_b.get("capacity"):
        score = min(1.0, score + 0.15)

    return score


def _normalize_row(row: dict, source: str, matched_id: str) -> dict:
    """Normalize a product dict to the unified dataset schema."""
    return {
        "matched_id": matched_id,
        "product_id": row.get("product_id") or row.get("productid"),
        "category": row.get("category"),
        "product_name": row.get("product_name") or row.get("mobilename") or "",
        "source": source,
        "price": row.get("price") if "price" in row else row.get("sellingprice"),
        "mrp": row.get("mrp"),
        "discount": row.get("discount") if "discount" in row else row.get("discountoffering"),
        "rating": row.get("rating"),
        "url": row.get("url"),
        "scraped_at": row.get("scraped_at"),
    }


def match_competitors(
    flipkart_df: pd.DataFrame,
    amazon_df: pd.DataFrame,
    min_threshold: float = 0.50,
) -> pd.DataFrame:
    """Pair Flipkart and Amazon products using best-score 1-to-1 matching."""
    if flipkart_df.empty or amazon_df.empty:
        logging.warning("One or both competitor datasets are empty. Cannot perform cross-matching.")
        return pd.DataFrame(columns=UNIFIED_COLUMNS)

    fk_records = flipkart_df.to_dict("records")
    az_records = amazon_df.to_dict("records")

    candidates = []
    for i, fk_row in enumerate(fk_records):
        fk_title = str(fk_row.get("product_name") or fk_row.get("mobilename") or "")
        for j, az_row in enumerate(az_records):
            az_title = str(az_row.get("product_name") or az_row.get("mobilename") or "")
            score = compute_match_score(fk_title, az_title)
            if score >= min_threshold:
                candidates.append((score, i, j))

    candidates.sort(key=lambda item: item[0], reverse=True)

    used_fk = set()
    used_az = set()
    matched_rows = []
    pair_num = 0

    for _score, i, j in candidates:
        if i in used_fk or j in used_az:
            continue
        used_fk.add(i)
        used_az.add(j)
        pair_num += 1
        matched_id = f"MATCH_{pair_num:04d}"
        matched_rows.append(_normalize_row(fk_records[i], "flipkart", matched_id))
        matched_rows.append(_normalize_row(az_records[j], "amazon", matched_id))

    if not matched_rows:
        logging.warning(
            f"No matching products found between Flipkart ({len(fk_records)}) "
            f"and Amazon ({len(az_records)}) at threshold {min_threshold}."
        )
        return pd.DataFrame(columns=UNIFIED_COLUMNS)

    matched_df = pd.DataFrame(matched_rows, columns=UNIFIED_COLUMNS)
    logging.info(f"Matched {pair_num} products across Flipkart & Amazon.")
    return matched_df


def filter_and_save_matched(
    category: str, output_dir: str = "data", data_dir: str = "data"
) -> pd.DataFrame:
    """Load scraped Flipkart and Amazon CSVs, match them, and save matched dataset."""
    fk_file = os.path.join(output_dir, f"{category}_flipkart_products.csv")
    if not os.path.exists(fk_file):
        fk_file = os.path.join(output_dir, f"{category}_products.csv")
    az_file = os.path.join(output_dir, f"{category}_amazon_products.csv")

    if not os.path.exists(fk_file) or not os.path.exists(az_file):
        logging.warning(f"Missing competitor files for '{category}' ({fk_file} or {az_file}).")
        return pd.DataFrame(columns=UNIFIED_COLUMNS)

    fk_df = pd.read_csv(fk_file)
    az_df = pd.read_csv(az_file)
    matched_df = match_competitors(fk_df, az_df)
    if not matched_df.empty:
        os.makedirs(data_dir, exist_ok=True)
        out_path = os.path.join(data_dir, f"{category}_matched_products.csv")
        matched_df.to_csv(out_path, index=False, encoding="utf-8-sig")
        logging.info(f"Saved matched dual-competitor products: {out_path}")
    return matched_df


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Cross-competitor product matcher")
    parser.add_argument("--category", "-c", type=str, default="laptops")
    args = parser.parse_args()
    filter_and_save_matched(args.category)
