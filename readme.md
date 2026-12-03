# E-Commerce Competitor Price Intelligence (MVP)

An interactive dual-platform (**Flipkart vs Amazon**) competitor intelligence dashboard covering **Mobiles**, **Laptops**, and **Home Appliances**. Tracks scraped listings, compares cross-platform pricing, evaluates deals with a single **XGBoost (`XGBRegressor`)** fair-price model, and surfaces real customer review sentiment.

## Architecture

```
product.py (Selenium Chrome + BS4) + matcher.py
        │
        ▼
data/*_matched_products.csv  &  data/price_history.csv
        │
        ├──► forecasting.py  ──►  models/xgb_price_model.pkl
        │
        └──► dashboard.py (Streamlit + Altair) ◄── core/ + ui/
```

## Project Structure

```
├── config/
│   └── categories.py                    # Per-category Flipkart/Amazon search URLs & CSS selectors
├── core/
│   ├── __init__.py
│   ├── brands.py                        # Brand extraction, canonical casing & category labels
│   ├── appliances.py                    # Appliance taxonomy & hardware/appliance spec extractors
│   ├── data_loader.py                   # Read-only CSV loaders & paired comparison table builder
│   └── analytics.py                     # XGBoost inference, deal evaluation, sentiment & search
├── ui/
│   ├── __init__.py
│   ├── charts.py                        # Altair charts (spread, category averages, history, sentiment)
│   └── components/
│       ├── __init__.py
│       ├── filters.py                   # Search, category, brand/appliance, price & watchlist filters
│       ├── kpis.py                      # 4-card real-data KPI strip
│       ├── catalog.py                   # Paginated product cards & selectable comparison table
│       ├── detail.py                    # Product detail view (arbitrage, XGBoost fair value, history, sentiment)
│       ├── insights.py                  # Market insights & verified discounts tab
│       └── ml_view.py                   # Interactive XGBoost price predictor, metrics & deal scanner
├── data/
│   ├── mobiles_matched_products.csv     # 279 rows
│   ├── laptops_matched_products.csv     # 399 rows
│   ├── home_appliances_matched_products.csv # 380 rows
│   ├── mobiles_reviews_with_sentiment.csv   # 1,007 real review rows
│   └── price_history.csv                # 2,548 append-only price snapshots
├── models/
│   └── xgb_price_model.pkl              # Single persisted XGBRegressor pipeline + CV metrics
├── .streamlit/config.toml               # Native Streamlit dark slate theme
├── product.py                           # Flipkart & Amazon scraper (halts cleanly on PoW/anti-bot gates)
├── matcher.py                           # Cross-platform 1-to-1 product matcher
├── forecasting.py                       # Leak-free XGBoost model training & inference
├── sentiment.py                         # Optional OpenAI review sentiment classifier
├── pipeline.py                          # Minimal end-to-end orchestrator (scrape -> sentiment -> XGBoost)
├── dashboard.py                         # Streamlit dashboard entry point
└── requirements.txt
```

## Setup & Usage

1. **Install dependencies**

   ```bash
   pip install -r requirements.txt
   ```

2. **Train the XGBoost fair-price model**

   ```bash
   python forecasting.py --all
   ```

   Trains a single leak-free `XGBRegressor` pipeline (`objective="reg:absoluteerror"` on `log1p(price)`, inverted via `expm1` at prediction time) using product category, platform, brand, rating, and parsed hardware/appliance specifications without MRP or discount leakage. Evaluated via 5-Fold `GroupKFold` against an out-of-fold **Category + Brand Median baseline**, reporting **Median APE**, **MAPE**, **MAE**, **R²**, and per-price-bucket error breakdowns saved in `models/xgb_price_model.pkl`.

3. **Launch the dashboard**

   ```bash
   streamlit run dashboard.py
   ```

   Three interactive views:
   - **Catalog**: Paginated product cards & row-selectable table with product detail inspection, watchlist, and buy/search links.
   - **Market insights**: Platform price spread dumbbell chart, brand/appliance averages, platform win counts, and verified MRP discounts.
   - **ML price predictor**: Custom or catalog-prefilled fair-price estimator, deal verdict evaluator, trained XGBoost CV metrics, and top undervalued listings.

4. **Run scraping pipeline (optional)**

   ```bash
   python pipeline.py --all --pages 2
   ```

   Scrapes Flipkart & Amazon (halting gracefully if a site presents an anti-bot/PoW gate), updates `data/*_matched_products.csv` & `data/price_history.csv`, optionally classifies reviews when `OPENAI_API_KEY` is set, and retrains `models/xgb_price_model.pkl`.

## License

MIT License. See [LICENSE](LICENSE).
