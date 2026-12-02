"""
core/brands.py — Brand extraction, canonical casing, and category normalization.
"""
import re
from typing import Any


_CASING_MAP = {
    "lg": "LG",
    "hp": "HP",
    "asus": "ASUS",
    "msi": "MSI",
    "ifb": "IFB",
    "iqoo": "iQOO",
    "apple": "Apple",
    "iphone": "Apple",
    "ipad": "Apple",
    "macbook": "Apple",
    "samsung": "Samsung",
    "galaxy": "Samsung",
    "dell": "Dell",
    "lenovo": "Lenovo",
    "acer": "Acer",
    "whirlpool": "Whirlpool",
    "haier": "Haier",
    "bosch": "Bosch",
    "godrej": "Godrej",
    "voltas": "Voltas",
    "daikin": "Daikin",
    "carrier": "Carrier",
    "hitachi": "Hitachi",
    "panasonic": "Panasonic",
    "havells": "Havells",
    "bajaj": "Bajaj",
    "crompton": "Crompton",
    "usha": "Usha",
    "kent": "Kent",
    "aquaguard": "Aquaguard",
    "motorola": "Motorola",
    "moto": "Motorola",
    "realme": "Realme",
    "xiaomi": "Xiaomi",
    "redmi": "Redmi",
    "oneplus": "OnePlus",
    "vivo": "Vivo",
    "oppo": "OPPO",
    "poco": "POCO",
    "philips": "Philips",
    "primebook": "Primebook",
    "infinix": "Infinix",
    "honor": "Honor",
    "cmf": "CMF by Nothing",
    "nothing": "Nothing",
    "sony": "Sony",
    "google": "Google",
    "pixel": "Google",
    "nokia": "Nokia",
    "neopticon": "Neopticon",
    "warnercann": "WarnerCann",
    "blue star": "Blue Star",
    "bluestar": "Blue Star",
    "lloyd": "Lloyd",
    "tcl": "TCL",
    "hisense": "Hisense",
    "acerpure": "Acerpure",
    "chuwi": "CHUWI",
    "zebronics": "Zebronics",
    "thomson": "Thomson",
    "wings": "Wings",
    "ultimus": "Ultimus",
    "walker": "Walker",
}

_KNOWN_BRAND_TOKENS = sorted(_CASING_MAP.keys(), key=len, reverse=True)

_CATEGORY_LABELS = {
    "all": "All Categories",
    "mobiles": "Mobiles",
    "laptops": "Laptops",
    "home_appliances": "Home Appliances",
}


def normalize_str(s: Any) -> str:
    """Safely lowercases and collapses whitespace in strings."""
    if not isinstance(s, str):
        return ""
    return re.sub(r"\s+", " ", s.lower().strip())


def canonical_brand_name(brand: Any) -> str:
    """Returns clean canonical brand casing (e.g., 'lg' -> 'LG', 'moto' -> 'Motorola')."""
    norm = normalize_str(brand)
    if not norm or norm in {"unknown", "other", "nan", "none"}:
        return "Other"
    if norm in _CASING_MAP:
        return _CASING_MAP[norm]
    return norm.title()


def extract_brand(title: Any) -> str:
    """Extracts the canonical brand name from a product title using word boundaries."""
    t_norm = normalize_str(title)
    if not t_norm:
        return "Other"
    for token in _KNOWN_BRAND_TOKENS:
        if re.search(rf"\b{re.escape(token)}\b", t_norm):
            return _CASING_MAP[token]
    first_word = re.split(r"[\s\-_/,(]+", t_norm)[0]
    if not first_word or first_word.isdigit():
        return "Other"
    return canonical_brand_name(first_word)


def normalize_category(cat: Any) -> str:
    """Normalizes category inputs into canonical slugs: mobiles, laptops, home_appliances, or all."""
    norm = normalize_str(cat).replace(" ", "_").replace("-", "_")
    if norm in {"home_appliances", "homeappliances", "appliances", "appliance", "home_appliance", "home"}:
        return "home_appliances"
    if norm in {"mobiles", "mobile", "smartphones", "smartphone", "phones", "phone"}:
        return "mobiles"
    if norm in {"laptops", "laptop", "notebooks", "notebook", "computers", "pc"}:
        return "laptops"
    if norm in {"all", "all_categories", "all_category", "allcategories", "*"}:
        return "all"
    return norm


def category_label(cat: Any) -> str:
    """Returns human-readable label for a category slug."""
    slug = normalize_category(cat)
    return _CATEGORY_LABELS.get(slug, slug.replace("_", " ").title() or "Unknown")
