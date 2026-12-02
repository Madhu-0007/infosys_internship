"""
sentiment.py — Optional OpenAI batch sentiment classifier for scraped product reviews.

Gracefully skips when OPENAI_API_KEY or review CSVs are absent so importing
or running inside pipeline.py never crashes offline environments.
"""
import argparse
import hashlib
import logging
import os
import re
import time
from typing import List, Optional

import pandas as pd
from dotenv import load_dotenv
from openai import OpenAI
from tqdm import tqdm

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

MODEL = "gpt-4o-mini"
BATCH_SIZE = 20


def _get_openai_client() -> Optional[OpenAI]:
    """Load OpenAI API key lazily; return None if unavailable."""
    load_dotenv(dotenv_path="env/.env")
    load_dotenv()
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return None
    return OpenAI(api_key=api_key)


def _review_dedup_key(df: pd.DataFrame) -> pd.Series:
    """Build stable row keys avoiding collisions on 'Anonymous' user IDs."""
    pid = df["productid"].fillna("").astype(str)
    uid = df["userid"].fillna("").astype(str)
    rev_hash = df["review"].fillna("").astype(str).apply(
        lambda s: hashlib.md5(s.encode("utf-8")).hexdigest()[:8]
    )
    return pid + "_" + uid + "_" + rev_hash


def parse_sentiments(api_output: str, expected_count: int) -> Optional[List[str]]:
    """Parse numbered sentiment labels from API output; return None if malformed."""
    sentiments = re.findall(r"(?im)^\s*\d+\s*[:.]?\s*(Positive|Negative|Neutral)", api_output)
    if len(sentiments) != expected_count:
        logging.warning("Expected %d sentiments, parsed %d; skipping batch.", expected_count, len(sentiments))
        return None
    return [s.capitalize() for s in sentiments]


def get_sentiments_for_batch(client: OpenAI, reviews: List[str], max_retries: int = 2) -> Optional[List[str]]:
    """Classify a batch of reviews via OpenAI; returns None on parse/API failure."""
    reviews_text = "\n".join(f"{i + 1}. {review}" for i, review in enumerate(reviews))
    system_prompt = (
        "Classify each numbered review as 'Positive', 'Negative', or 'Neutral'. "
        "Respond strictly as '1: <Sentiment>', '2: <Sentiment>', etc."
    )
    user_prompt = f"Classify sentiment for these reviews:\n\n{reviews_text}"

    for attempt in range(max_retries):
        try:
            response = client.chat.completions.create(
                model=MODEL,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0,
                seed=42,
            )
            output = (response.choices[0].message.content or "").strip()
            return parse_sentiments(output, len(reviews))
        except Exception as exc:
            err_str = str(exc).lower()
            if "quota" in err_str or "credit" in err_str or "429" in str(exc):
                logging.warning("OpenAI quota exhausted: %s", exc)
                raise
            if attempt < max_retries - 1:
                time.sleep(2)
            else:
                logging.warning("Sentiment batch failed: %s", exc)
                return None
    return None


def main(category: Optional[str] = None) -> None:
    """Run incremental sentiment classification for a category when reviews & API key exist."""
    cat = category or "mobiles"
    input_candidates = [
        os.path.join("data", f"{cat}_reviews.csv"),
        os.path.join("data", f"cleaned_{cat}_reviews.csv"),
    ]
    input_file = next((p for p in input_candidates if os.path.exists(p)), None)
    output_file = os.path.join("data", f"{cat}_reviews_with_sentiment.csv")

    if not input_file:
        logging.info("[%s] No raw review file found; skipping sentiment step.", cat)
        return

    client = _get_openai_client()
    if client is None:
        logging.info("[%s] OPENAI_API_KEY not set; skipping sentiment classification.", cat)
        return

    df = pd.read_csv(input_file)
    if df.empty or "review" not in df.columns:
        logging.info("[%s] Review file empty or missing 'review'; skipping.", cat)
        return

    df.rename(columns={"product_id": "productid", "product_name": "mobilename"}, inplace=True)
    for col in ("productid", "userid"):
        if col not in df.columns:
            df[col] = ""

    if os.path.exists(output_file):
        df_processed = pd.read_csv(output_file)
        if "sentiment" in df_processed.columns:
            df_processed = df_processed[
                df_processed["sentiment"].astype(str).str.lower().isin({"positive", "neutral", "negative"})
            ].copy()
        processed_keys = set(_review_dedup_key(df_processed)) if not df_processed.empty else set()
    else:
        df_processed = pd.DataFrame()
        processed_keys = set()

    df["_dedup_key"] = _review_dedup_key(df)
    unprocessed_df = df[~df["_dedup_key"].isin(processed_keys)].copy()
    if unprocessed_df.empty:
        logging.info("[%s] All reviews already classified.", cat)
        return

    classified_batches = []
    for i in tqdm(range(0, len(unprocessed_df), BATCH_SIZE), desc=f"Sentiment ({cat})"):
        batch_df = unprocessed_df.iloc[i : i + BATCH_SIZE].copy()
        batch_reviews = batch_df["review"].fillna("").astype(str).tolist()
        try:
            sentiments = get_sentiments_for_batch(client, batch_reviews)
        except Exception:
            break
        if sentiments is not None:
            batch_df["sentiment"] = sentiments
            classified_batches.append(batch_df.drop(columns=["_dedup_key"]))

    if not classified_batches:
        logging.info("[%s] No new valid sentiment batches produced.", cat)
        return

    new_df = pd.concat(classified_batches, ignore_index=True)
    final_df = pd.concat([df_processed, new_df], ignore_index=True)
    final_df.to_csv(output_file, index=False, encoding="utf-8-sig")
    logging.info("[%s] Saved %d classified reviews -> %s", cat, len(final_df), output_file)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Optional OpenAI sentiment classifier")
    parser.add_argument("--category", "-c", type=str, default="mobiles")
    args = parser.parse_args()
    main(category=args.category)
