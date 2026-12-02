"""
pipeline.py — Minimal end-to-end orchestrator for the Competitor Intelligence MVP.

Chains:
  1. Scrape & cross-match Flipkart vs Amazon listings (product.py + matcher.py)
  2. Train & benchmark ML fair-price models (forecasting.py -> models/)
  3. Optional review sentiment classification when OPENAI_API_KEY is configured (sentiment.py)

Usage:
    python pipeline.py --category mobiles
    python pipeline.py --all --pages 2
"""

import argparse
import logging
from typing import Optional

from config.categories import CATEGORIES

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")


def run_pipeline_for_category(category: str, pages: Optional[int] = None) -> None:
    """Run scraping, matching, and optional sentiment for one category."""
    logging.info("Pipeline starting for category: %s", category)

    try:
        import product
        product.main(category=category, pages=pages)
        logging.info("[%s] Scraping & matching complete.", category)
    except Exception as exc:
        logging.error("[%s] Scraping failed: %s", category, exc)

    try:
        import sentiment
        sentiment.main(category=category)
    except Exception as exc:
        logging.warning("[%s] Optional sentiment skipped/failed: %s", category, exc)


def main(
    category: Optional[str] = None,
    all_categories: bool = False,
    pages: Optional[int] = None,
) -> None:
    """Run pipeline for selected category(ies), then retrain ML price prediction models."""
    if all_categories:
        categories = list(CATEGORIES.keys())
    elif category:
        if category not in CATEGORIES:
            logging.error("Unknown category '%s'. Available: %s", category, list(CATEGORIES.keys()))
            return
        categories = [category]
    else:
        categories = ["mobiles"]

    for cat in categories:
        run_pipeline_for_category(cat, pages=pages)

    try:
        import forecasting
        forecasting.main(all_categories=True)
        logging.info("ML model training & benchmarking complete.")
    except Exception as exc:
        logging.error("ML training failed: %s", exc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="E-Commerce Competitor Intelligence Pipeline")
    parser.add_argument(
        "--category", "-c",
        type=str,
        choices=list(CATEGORIES.keys()),
        help="Category to process",
    )
    parser.add_argument(
        "--all", "-a",
        action="store_true",
        dest="all_categories",
        help="Process all configured categories",
    )
    parser.add_argument(
        "--pages", "-p",
        type=int,
        default=None,
        help="Pages to scrape per source",
    )
    args = parser.parse_args()
    main(category=args.category, all_categories=args.all_categories, pages=args.pages)
