"""
config/categories.py — Per-category scraping configuration for Flipkart & Amazon.
"""

FLIPKART_LISTING_SELECTORS = {
    "product_container": {"tag": "div", "attrs": {"data-id": True}},
    "title": {"tag": "div", "attrs": {"class": "RG5Slk"}},
    "price": {"tag": "div", "attrs": {"class": "hZ3P6w"}},
    "mrp": {"tag": "div", "attrs": {"class": "kRYCnD"}},
    "discount": {"tag": "div", "attrs": {"class": "HQe8jr"}},
    "rating": {"tag": "div", "attrs": {"class": "MKiFS6"}},
    "link": {"tag": "a", "attrs": {"class": "k7wcnx"}},
}

AMAZON_LISTING_SELECTORS = {
    "product_container": {"tag": "div", "attrs": {"data-component-type": "s-search-result"}},
    "title": {"tag": "h2", "attrs": {}},
    "price": {"tag": "span", "attrs": {"class": "a-price"}},
    "mrp": {"tag": "span", "attrs": {"class": "a-text-price"}},
    "rating": {"tag": "span", "attrs": {"class": "a-icon-alt"}},
    "link": {"tag": "a", "attrs": {"class": "a-link-normal"}},
}

CATEGORIES = {
    "mobiles": {
        "search_url_template": "https://www.flipkart.com/search?q=mobiles&page={}",
        "search_queries": [
            "5g smartphones",
            "apple iphone",
            "samsung galaxy 5g phone",
            "oneplus mobile phone",
        ],
        "amazon_search_url_template": "https://www.amazon.in/s?k=mobiles&page={}",
        "listing_selectors": FLIPKART_LISTING_SELECTORS,
        "amazon_selectors": AMAZON_LISTING_SELECTORS,
        "min_price": 4000,
    },
    "laptops": {
        "search_url_template": "https://www.flipkart.com/search?q=laptops&page={}",
        "search_queries": [
            "laptops",
            "gaming laptops",
            "apple macbook",
            "lenovo hp dell laptops",
        ],
        "amazon_search_url_template": "https://www.amazon.in/s?k=laptops&page={}",
        "listing_selectors": FLIPKART_LISTING_SELECTORS,
        "amazon_selectors": AMAZON_LISTING_SELECTORS,
        "min_price": 12000,
    },
    "home_appliances": {
        "search_url_template": "https://www.flipkart.com/search?q=washing+machine&page={}",
        "search_queries": [
            "washing machine",
            "refrigerator",
            "split ac",
            "microwave oven",
            "smart tv",
            "water purifier",
            "air purifier",
            "vacuum cleaner",
        ],
        "amazon_search_url_template": "https://www.amazon.in/s?k=home+appliances&page={}",
        "listing_selectors": FLIPKART_LISTING_SELECTORS,
        "amazon_selectors": AMAZON_LISTING_SELECTORS,
        "min_price": 2000,
    },
}

DEFAULT_LISTING_PAGES = 3
DEFAULT_REVIEW_PAGES = 2
DEFAULT_OUTPUT_DIR = "data"
