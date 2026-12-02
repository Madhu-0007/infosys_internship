"""
product.py — Multi-category e-commerce scraper (Flipkart & Amazon).

Uses undetected-chromedriver (falling back to Selenium Chrome) and
BeautifulSoup4 to scrape real product listings, respects anti-bot/CAPTCHA/PoW
gates immediately, and stores results using the unified schema in
data/{category}_matched_products.csv and data/price_history.csv.

Usage:
    python product.py --category mobiles --pages 2
    python product.py --all --pages 2
"""

import argparse
from datetime import datetime
import logging
import os
import random
import re
import time
from typing import Dict, List, Optional, Tuple
from urllib.parse import parse_qs, quote_plus, urlencode, urlparse, urlunparse

from bs4 import BeautifulSoup
import numpy as np
import pandas as pd
from selenium.common.exceptions import WebDriverException

try:
    import undetected_chromedriver as uc
    USE_UNDETECTED = True
    HAS_WDM = False
except ImportError:
    from selenium import webdriver
    USE_UNDETECTED = False
    try:
        from selenium.webdriver.chrome.service import Service as ChromeService
        from webdriver_manager.chrome import ChromeDriverManager
        HAS_WDM = True
    except ImportError:
        HAS_WDM = False

from config.categories import CATEGORIES, DEFAULT_LISTING_PAGES, DEFAULT_OUTPUT_DIR
import matcher

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

OUTPUT_DIR = os.getenv("OUTPUT_DIR", DEFAULT_OUTPUT_DIR)
PRICE_HISTORY_FILE = os.path.join(OUTPUT_DIR, "price_history.csv")

UNIFIED_COLUMNS = matcher.UNIFIED_COLUMNS
PRICE_HISTORY_COLUMNS = [
    "product_id", "category", "product_name", "source",
    "price", "mrp", "discount", "rating", "url", "scraped_at",
]

MIN_DELAY = 2.0
MAX_DELAY = 6.0
MAX_RETRIES = 3

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:121.0) Gecko/20100101 Firefox/121.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.2 Safari/605.1.15",
]

ACCESSORY_KEYWORDS = (
    "back cover", "flip cover", "phone case", "mobile cover", "tempered glass",
    "screen guard", "screen protector", "usb cable", "data cable", "charging cable",
    "charger adapter", "power bank", "earphones", "headphone", "laptop bag",
    "backpack", "laptop sleeve", "laptop stand", "cooling pad", "keyboard cover",
    "mouse pad", "remote control", "ac cover", "washing machine cover",
    "fridge cover", "refrigerator cover", "stabilizer", "wall mount", "stand only",
    "filter cartridge", "descaler", "dust bag", "spare part", "extension board",
)

ANTI_BOT_MARKERS = (
    "bm-verify",
    "/_sec/verify",
    "triggerinterstitialchallenge",
    "validatecaptcha",
    "enter the characters you see",
    "robot check",
    "verify you are human",
    "cf-turnstile",
)


def random_delay() -> None:
    """Sleep briefly between requests to avoid hammering target servers."""
    time.sleep(random.uniform(MIN_DELAY, MAX_DELAY))


def make_soup(html: str) -> BeautifulSoup:
    """Parse HTML using lxml when installed, falling back to html.parser."""
    try:
        return BeautifulSoup(html, "lxml")
    except Exception:
        return BeautifulSoup(html, "html.parser")


def clean_price(txt: Optional[str]) -> float:
    """Parse currency text like '₹44,990.00' into float, or np.nan if invalid."""
    if not txt or not isinstance(txt, str):
        return np.nan
    match = re.search(r"₹?\s*([\d,]+(?:\.\d{1,2})?)", txt)
    if not match:
        return np.nan
    try:
        val = float(match.group(1).replace(",", ""))
        return round(val, 2) if val > 0 else np.nan
    except ValueError:
        return np.nan


def parse_rating(txt: Optional[str]) -> float:
    """Parse rating string like '4.4' into float in (0.5, 5.0], else np.nan."""
    if not txt or not isinstance(txt, str):
        return np.nan
    match = re.search(r"(\d+(?:\.\d+)?)", txt)
    if not match:
        return np.nan
    try:
        val = float(match.group(1))
        return round(val, 1) if 0.5 <= val <= 5.0 else np.nan
    except ValueError:
        return np.nan


def parse_discount(txt: Optional[str], price: float, mrp: float) -> float:
    """Parse discount percentage from text or derive from MRP and selling price."""
    if txt and isinstance(txt, str):
        match = re.search(r"(\d+(?:\.\d+)?)\s*%", txt)
        if match:
            val = float(match.group(1))
            if 0 <= val < 100:
                return round(val, 1)
    if pd.notna(mrp) and pd.notna(price) and mrp > price > 0:
        return round((mrp - price) / mrp * 100.0, 1)
    return 0.0 if pd.notna(price) else np.nan


def clean_flipkart_url(href: Optional[str]) -> Optional[str]:
    """Normalize Flipkart URL to canonical product path keeping only pid parameter."""
    if not href:
        return None
    full = f"https://www.flipkart.com{href}" if href.startswith("/") else href
    parsed = urlparse(full)
    qs = parse_qs(parsed.query)
    clean_query = urlencode({"pid": qs["pid"][0]}) if "pid" in qs else ""
    return urlunparse((parsed.scheme, parsed.netloc, parsed.path, "", clean_query, ""))


def is_blocked_response(status_code: int, html: str, has_cards: bool = False) -> bool:
    """Detect HTTP rate limits, CAPTCHAs, or anti-bot PoW gates."""
    if status_code in (403, 429, 503):
        return True
    html_lower = (html or "").lower()
    if any(marker in html_lower for marker in ANTI_BOT_MARKERS):
        return True
    if not has_cards and any(m in html_lower for m in ("g-recaptcha", "hcaptcha")):
        return True
    return False


def _is_relevant_product(title: str, price: float, category: str) -> bool:
    """Filter out cheap accessories and out-of-category noise."""
    if not title or pd.isna(price):
        return False
    min_price = CATEGORIES.get(category, {}).get("min_price", 0)
    if price < min_price:
        return False
    t_lower = title.lower()
    if any(kw in t_lower for kw in ACCESSORY_KEYWORDS):
        return False
    if category == "home_appliances" and any(
        w in t_lower for w in ("5g smartphone", "iphone", "macbook", "gaming laptop")
    ):
        return False
    return True


def create_driver():
    """Create Selenium Chrome driver (matching original browser-based scraper)."""
    user_agent = random.choice(USER_AGENTS)
    if USE_UNDETECTED:
        options = uc.ChromeOptions()
        options.add_argument("--headless=new")
        options.add_argument("--disable-gpu")
        options.add_argument("--no-sandbox")
        options.add_argument("--disable-dev-shm-usage")
        options.add_argument(f"--user-agent={user_agent}")
        return uc.Chrome(options=options)

    options = webdriver.ChromeOptions()
    options.add_argument("--headless=new")
    options.add_argument("--disable-gpu")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument(f"--user-agent={user_agent}")
    options.add_experimental_option("excludeSwitches", ["enable-logging"])
    try:
        return webdriver.Chrome(options=options)
    except Exception as err:
        if HAS_WDM:
            logging.info("Built-in Selenium driver failed (%s), trying ChromeDriverManager...", err)
            return webdriver.Chrome(
                service=ChromeService(ChromeDriverManager().install()),
                options=options,
            )
        raise


def fetch_page(driver, url: str) -> Tuple[Optional[str], bool]:
    """Load URL in Selenium Chrome with retries. Returns (html, is_blocked)."""
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            driver.get(url)
            random_delay()
            html = driver.page_source or ""
            has_cards = ('data-id="' in html) or ("s-search-result" in html)
            if is_blocked_response(200, html, has_cards=has_cards):
                return html, True
            if html:
                return html, False
        except WebDriverException as err:
            wait_time = 2 ** attempt + random.uniform(0, 1)
            logging.warning(
                "Page load failed (attempt %d/%d) for %s: %s. Retrying in %.1fs...",
                attempt, MAX_RETRIES, url, err, wait_time,
            )
            time.sleep(wait_time)
    return None, False


def _find_first(card, selector: dict, fallback_tag: Optional[str], fallback_pattern: str):
    """Find element using primary selector config, falling back to regex class search."""
    el = card.find(selector["tag"], selector["attrs"]) if selector else None
    if el is not None:
        return el
    if fallback_tag:
        return card.find(fallback_tag, class_=re.compile(fallback_pattern))
    return card.find(class_=re.compile(fallback_pattern))


def parse_flipkart_html(html: str, category: str, scraped_at: str) -> List[Dict]:
    """Extract product dicts from a Flipkart search page HTML."""
    sel = CATEGORIES[category]["listing_selectors"]
    soup = make_soup(html)
    cards = soup.find_all(
        sel["product_container"]["tag"], sel["product_container"]["attrs"]
    )
    if not cards:
        cards = soup.find_all("div", attrs={"data-id": True})

    rows = []
    for card in cards:
        title_el = (
            _find_first(card, sel["title"], None, r"^(RG5Slk|KzDlHZ|_4rR01T|s1Q9rs)$")
            or card.find("a", class_=re.compile(r"^(pIpigb|wjcEIp|VJA3rP)$"))
            or card.find("a", attrs={"title": True})
        )
        if not title_el:
            continue
        title = (title_el.get("title") or title_el.get_text(" ", strip=True)).strip()

        price_el = _find_first(card, sel["price"], None, r"^(hZ3P6w|Nx9bqj|_30jeq3)")
        price = clean_price(price_el.get_text(" ", strip=True)) if price_el else np.nan
        if not _is_relevant_product(title, price, category):
            continue

        mrp_el = _find_first(card, sel["mrp"], None, r"^(kRYCnD|yRaY8j|_3I9_wc)")
        mrp = clean_price(mrp_el.get_text(" ", strip=True)) if mrp_el else np.nan
        if pd.notna(mrp) and mrp < price:
            mrp = np.nan

        disc_el = _find_first(card, sel["discount"], None, r"^(HQe8jr|UkUFwK|_3Ay6Sb)")
        discount = parse_discount(disc_el.get_text(" ", strip=True) if disc_el else None, price, mrp)

        rating_el = _find_first(card, sel["rating"], None, r"^(MKiFS6|CjyrHS|XQDdHH|_3LWZlK|Wphh3L)")
        rating = parse_rating(rating_el.get_text(" ", strip=True) if rating_el else None)

        link_el = (
            _find_first(card, sel["link"], "a", r"^(k7wcnx|pIpigb|CGtC98|VJA3rP)$")
            or card.find("a", href=re.compile(r"/p/"))
        )
        url_val = clean_flipkart_url(link_el.get("href")) if link_el and link_el.get("href") else None

        pid = card.get("data-id")
        if not pid and url_val:
            pid_match = re.search(r"pid=([A-Za-z0-9]+)", url_val)
            pid = pid_match.group(1) if pid_match else None
        if not pid:
            continue

        rows.append({
            "matched_id": f"FK_{pid}",
            "product_id": pid,
            "category": category,
            "product_name": title,
            "source": "flipkart",
            "price": price,
            "mrp": mrp,
            "discount": discount,
            "rating": rating,
            "url": url_val,
            "scraped_at": scraped_at,
        })
    return rows


def scrape_listings(
    category: str, pages: int = DEFAULT_LISTING_PAGES, driver=None
) -> Tuple[List[Dict], bool]:
    """Scrape Flipkart product listings across configured queries for a category."""
    config = CATEGORIES[category]
    queries = config.get("search_queries") or [category]
    scraped_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    own_driver = driver is None
    driver = driver or create_driver()

    seen_pids = set()
    rows = []
    blocked = False

    try:
        for query in queries:
            if blocked:
                break
            for page in range(1, pages + 1):
                url = f"https://www.flipkart.com/search?q={quote_plus(query)}&page={page}"
                logging.info(f"[{category}] Flipkart '{query}' page {page}")
                html, is_blk = fetch_page(driver, url)
                if is_blk:
                    logging.warning(f"[{category}] Flipkart anti-bot gate detected — stopping.")
                    blocked = True
                    break
                if not html:
                    continue

                page_rows = parse_flipkart_html(html, category, scraped_at)
                if not page_rows:
                    break
                for row in page_rows:
                    if row["product_id"] not in seen_pids:
                        seen_pids.add(row["product_id"])
                        rows.append(row)
    finally:
        if own_driver and driver is not None:
            driver.quit()

    logging.info(f"[{category}] Scraped {len(rows)} unique Flipkart products.")
    return rows, blocked


def parse_amazon_html(html: str, category: str, scraped_at: str) -> List[Dict]:
    """Extract product dicts from an Amazon.in search page HTML."""
    sel = CATEGORIES[category]["amazon_selectors"]
    soup = make_soup(html)
    cards = soup.find_all(
        sel["product_container"]["tag"], sel["product_container"]["attrs"]
    )
    rows = []

    for card in cards:
        asin = (card.get("data-asin") or "").strip()
        if not asin:
            continue

        h2 = card.find(sel["title"]["tag"], sel["title"]["attrs"])
        title_el = (h2.find("span") if h2 else None) or card.find("span", class_=re.compile(r"a-text-normal"))
        title = title_el.get_text(" ", strip=True) if title_el else ""

        price_box = card.find(sel["price"]["tag"], sel["price"]["attrs"])
        price_el = (price_box.find("span", class_="a-offscreen") if price_box else None) or card.find("span", class_="a-price-whole")
        price = clean_price(price_el.get_text(" ", strip=True)) if price_el else np.nan
        if not _is_relevant_product(title, price, category):
            continue

        mrp_box = card.find(sel["mrp"]["tag"], sel["mrp"]["attrs"])
        mrp_el = (mrp_box.find("span", class_="a-offscreen") if mrp_box else None) or mrp_box
        mrp = clean_price(mrp_el.get_text(" ", strip=True)) if mrp_el else np.nan
        if pd.notna(mrp) and mrp < price:
            mrp = np.nan

        discount = parse_discount(None, price, mrp)

        rating_el = card.find(sel["rating"]["tag"], sel["rating"]["attrs"])
        rating = parse_rating(rating_el.get_text(" ", strip=True) if rating_el else None)

        link_el = (h2.find("a") if h2 else None) or card.find(sel["link"]["tag"], sel["link"]["attrs"])
        href = link_el.get("href") if link_el else None
        url_val = f"https://www.amazon.in{href}" if href and href.startswith("/") else href

        rows.append({
            "matched_id": f"AZ_{asin}",
            "product_id": asin,
            "category": category,
            "product_name": title,
            "source": "amazon",
            "price": price,
            "mrp": mrp,
            "discount": discount,
            "rating": rating,
            "url": url_val,
            "scraped_at": scraped_at,
        })
    return rows


def scrape_amazon_listings(
    category: str, pages: int = DEFAULT_LISTING_PAGES, driver=None
) -> Tuple[List[Dict], bool]:
    """Scrape Amazon.in listings; immediately stops if an anti-bot/PoW gate appears."""
    config = CATEGORIES[category]
    url_template = config["amazon_search_url_template"]
    scraped_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    own_driver = driver is None
    driver = driver or create_driver()

    rows = []
    seen_asins = set()
    blocked = False

    try:
        for page in range(1, pages + 1):
            url = url_template.format(page)
            logging.info(f"[{category}] Amazon page {page}")
            html, is_blk = fetch_page(driver, url)
            if is_blk:
                logging.warning(
                    f"[{category}] Amazon anti-bot / PoW challenge detected — "
                    "respecting block and stopping Amazon scraping."
                )
                blocked = True
                break
            if not html:
                continue

            page_rows = parse_amazon_html(html, category, scraped_at)
            if not page_rows:
                break
            for row in page_rows:
                if row["product_id"] not in seen_asins:
                    seen_asins.add(row["product_id"])
                    rows.append(row)
    finally:
        if own_driver and driver is not None:
            driver.quit()

    logging.info(f"[{category}] Scraped {len(rows)} unique Amazon products (blocked={blocked}).")
    return rows, blocked


def _prepare_df(rows: List[Dict]) -> pd.DataFrame:
    """Create normalized DataFrame with unified column order and clean numeric types."""
    if not rows:
        return pd.DataFrame(columns=UNIFIED_COLUMNS)
    df = pd.DataFrame(rows)
    for col in UNIFIED_COLUMNS:
        if col not in df.columns:
            df[col] = np.nan
    for num_col in ("price", "mrp", "discount", "rating"):
        df[num_col] = pd.to_numeric(df[num_col], errors="coerce")
    df.loc[df["rating"] <= 0, "rating"] = np.nan
    return df[UNIFIED_COLUMNS]


def _extract_pid_from_url(url: object) -> Optional[str]:
    """Extract Flipkart pid query parameter from a product URL if present."""
    if not isinstance(url, str):
        return None
    m = re.search(r"pid=([A-Za-z0-9]+)", url)
    return m.group(1) if m else None


def merge_matched_dataset(category: str, new_df: pd.DataFrame, output_dir: str = OUTPUT_DIR) -> pd.DataFrame:
    """Merge new scraped products into data/{category}_matched_products.csv cleanly."""
    os.makedirs(output_dir, exist_ok=True)
    path = os.path.join(output_dir, f"{category}_matched_products.csv")

    if os.path.exists(path):
        existing = pd.read_csv(path)
        for col in UNIFIED_COLUMNS:
            if col not in existing.columns:
                existing[col] = np.nan
        existing = existing[UNIFIED_COLUMNS].copy()
        for num_col in ("price", "mrp", "discount", "rating"):
            existing[num_col] = pd.to_numeric(existing[num_col], errors="coerce")
        existing.loc[existing["rating"] <= 0, "rating"] = np.nan

        if not new_df.empty:
            # Map existing (source, product_id), URL pid, and normalized name -> existing row info
            id_map = {}
            name_map = {}
            for _, row in existing.iterrows():
                src = str(row["source"])
                pid = str(row["product_id"])
                mid = row["matched_id"]
                pname = str(row["product_name"]).strip().lower()
                id_map[(src, pid)] = (pid, mid)
                url_pid = _extract_pid_from_url(row.get("url"))
                if url_pid:
                    id_map[(src, url_pid)] = (pid, mid)
                if pname:
                    name_map[(src, pname)] = (pid, mid)

            new_df = new_df.copy()
            for idx, row in new_df.iterrows():
                src = str(row["source"])
                pid = str(row["product_id"])
                pname = str(row["product_name"]).strip().lower()
                match_info = id_map.get((src, pid)) or name_map.get((src, pname))
                if match_info:
                    orig_pid, orig_mid = match_info
                    new_df.at[idx, "product_id"] = orig_pid
                    if pd.notna(orig_mid):
                        new_df.at[idx, "matched_id"] = orig_mid

            combined = pd.concat([existing, new_df], ignore_index=True)
            combined = combined.drop_duplicates(subset=["source", "product_id"], keep="last")
        else:
            combined = existing
    else:
        combined = new_df

    combined = combined.dropna(subset=["price"])
    combined[UNIFIED_COLUMNS].to_csv(path, index=False, encoding="utf-8-sig")
    logging.info(f"[{category}] Saved {len(combined)} rows -> {path}")
    return combined[UNIFIED_COLUMNS]


def append_price_history(df_new: pd.DataFrame, history_path: str = PRICE_HISTORY_FILE) -> None:
    """Safely align columns and append/deduplicate rows in data/price_history.csv."""
    if df_new.empty:
        return
    os.makedirs(os.path.dirname(history_path), exist_ok=True)
    aligned = df_new.copy()
    for col in PRICE_HISTORY_COLUMNS:
        if col not in aligned.columns:
            aligned[col] = np.nan
    aligned = aligned[PRICE_HISTORY_COLUMNS]

    if os.path.exists(history_path):
        old_df = pd.read_csv(history_path)
        for col in PRICE_HISTORY_COLUMNS:
            if col not in old_df.columns:
                old_df[col] = np.nan
        combined = pd.concat([old_df[PRICE_HISTORY_COLUMNS], aligned], ignore_index=True)
    else:
        combined = aligned

    combined = combined.drop_duplicates(subset=["product_id", "source", "scraped_at"], keep="last")
    combined.to_csv(history_path, index=False, encoding="utf-8-sig")
    logging.info(f"Updated {history_path} ({len(combined)} total rows)")


def main(category: Optional[str] = None, all_categories: bool = False, pages: Optional[int] = None) -> Dict[str, Dict]:
    """Run live scraping across Flipkart & Amazon for one or all categories."""
    pages_count = pages or DEFAULT_LISTING_PAGES
    if all_categories:
        categories = list(CATEGORIES.keys())
    elif category:
        if category not in CATEGORIES:
            logging.error(f"Unknown category '{category}'. Available: {list(CATEGORIES.keys())}")
            return {}
        categories = [category]
    else:
        categories = ["mobiles"]

    driver = create_driver()
    amazon_blocked_globally = False
    summary = {}

    try:
        for cat in categories:
            fk_rows, fk_blocked = scrape_listings(cat, pages=pages_count, driver=driver)
            fk_df = _prepare_df(fk_rows)

            if amazon_blocked_globally:
                az_rows, az_blocked = [], True
            else:
                az_rows, az_blocked = scrape_amazon_listings(cat, pages=pages_count, driver=driver)
                if az_blocked:
                    amazon_blocked_globally = True
            az_df = _prepare_df(az_rows)

            matched_df = pd.DataFrame(columns=UNIFIED_COLUMNS)
            if not fk_df.empty and not az_df.empty:
                matched_df = matcher.match_competitors(fk_df, az_df)

            if not matched_df.empty:
                matched_fk_pids = set(matched_df[matched_df["source"] == "flipkart"]["product_id"])
                solo_fk_df = fk_df[~fk_df["product_id"].isin(matched_fk_pids)]
                combined_new = pd.concat([matched_df, solo_fk_df], ignore_index=True)
            else:
                combined_new = fk_df if not fk_df.empty else az_df

            if not combined_new.empty:
                merge_matched_dataset(cat, combined_new, output_dir=OUTPUT_DIR)
                append_price_history(combined_new, history_path=PRICE_HISTORY_FILE)

            summary[cat] = {
                "flipkart_scraped": len(fk_df),
                "amazon_scraped": len(az_df),
                "flipkart_blocked": fk_blocked,
                "amazon_blocked": az_blocked,
            }
    finally:
        if driver is not None:
            driver.quit()

    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Dual-competitor scraper (Flipkart & Amazon)")
    parser.add_argument("--category", "-c", type=str, choices=list(CATEGORIES.keys()))
    parser.add_argument("--all", "-a", action="store_true", dest="all_categories")
    parser.add_argument("--pages", "-p", type=int, default=DEFAULT_LISTING_PAGES)
    args = parser.parse_args()
    main(category=args.category, all_categories=args.all_categories, pages=args.pages)
