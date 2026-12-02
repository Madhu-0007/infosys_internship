"""
core — Domain utilities, normalization, appliance taxonomy, and read-only data loading.
"""
from core.brands import (
    normalize_str,
    normalize_category,
    canonical_brand_name,
    extract_brand,
    category_label,
)
from core.appliances import (
    _APPLIANCE_TYPE_RULES,
    get_appliance_type,
    get_department_name,
    extract_generic_specs,
)
from core.data_loader import (
    DATA_DIR,
    PRICE_HISTORY_FILE,
    ALL_SUPPORTED_CATEGORIES,
    make_amazon_search_url,
    load_market_data,
    build_comparison_table,
    load_price_history,
    load_reviews,
)

__all__ = [
    "normalize_str",
    "normalize_category",
    "canonical_brand_name",
    "extract_brand",
    "category_label",
    "_APPLIANCE_TYPE_RULES",
    "get_appliance_type",
    "get_department_name",
    "extract_generic_specs",
    "DATA_DIR",
    "PRICE_HISTORY_FILE",
    "ALL_SUPPORTED_CATEGORIES",
    "make_amazon_search_url",
    "load_market_data",
    "build_comparison_table",
    "load_price_history",
    "load_reviews",
]
