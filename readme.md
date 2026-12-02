# E-Commerce Competitor Price Intelligence (MVP)

An interactive dual-platform (**Flipkart vs Amazon**) competitor intelligence dashboard covering **Mobiles**, **Laptops**, and **Home Appliances**. Tracks real scraped prices, compares cross-platform arbitrage, evaluates deals with an **XGBoost vs scikit-learn ML pricing pipeline**, and surfaces real customer review sentiment.

## Architecture

```
product.py (curl_cffi/requests + BS4) + matcher.py
        │
        ▼
data/*_matched_products.csv  &  data/price_history.csv
        │
        ├──► forecasting.py  ──►  models/{best_price_model.pkl, xgboost_price_model.json, model_comparison.json}
        │
        └──► dashboard.py (Streamlit + Altair) ◄── core/{brands,appliances,data_loader,analytics}.py + ui/
```

## Project Structure

```
├── config/
│   └── categories.py                    # Per-category Flipkart/Amazon search URLs & CSS selectors
├── core/
│   ├── __init__.py
│   ├── brands.py                        # Brand extraction, canonical casing, category labels
│   ├── appliances.py                    # Appliance taxonomy & hardware/appliance spec extractors
│   ├── data_loader.py                   # Read-only CSV loaders & paired comparison builder
│   └── analytics.py                     # ML inference, deal evaluator, benchmark loader, sentiment, search
├── ui/
│   ├── charts.py                        # Altair charts (platform spread, group averages, history, sentiment, ML benchmark)
│   └── components/
│       ├── filters.py                   # Search, category, brand/appliance, price & watchlist filters
│       ├── kpis.py                      # 4-card real-data KPI strip
│       ├── catalog.py                   # Paginated product cards & selectable comparison table
│       ├── detail.py                    # Product detail view (arbitrage, ML fair value, history, sentiment)
│       ├── insights.py                  # Market insights & verified discounts tab
│       └── ml_view.py                   # Interactive ML price predictor, model benchmark, deal scanner
├── data/
│   ├── mobiles_matched_products.csv
│   ├── laptops_matched_products.csv
│   ├── home_appliances_matched_products.csv
│   ├── mobiles_reviews_with_sentiment.csv
│   └── price_history.csv
├── models/
│   ├── best_price_model.pkl             # Persisted leak-free ML Pipeline
│   ├── xgboost_price_model.json         # Native XGBoost model artifact
│   └── model_comparison.json            # GroupKFold CV benchmark metrics across candidate models
├── .streamlit/config.toml               # Native Streamlit dark slate theme
├── product.py                           # Flipkart & Amazon scraper (respects anti-bot/PoW blocks)
├── matcher.py                           # Cross-platform 1-to-1 product matcher
├── forecasting.py                       # Leak-free ML training & benchmarking (XGBoost vs sklearn)
├── sentiment.py                         # Optional OpenAI review sentiment classifier
├── pipeline.py                          # Minimal end-to-end orchestrator
├── dashboard.py                         # Streamlit dashboard entry point
└── requirements.txt
```

## Setup & Usage

1. **Install dependencies**

   ```bash
   pip install -r requirements.txt
   ```

2. **Train & benchmark ML models**

   ```bash
   python forecasting.py --all
   ```

   Trains and evaluates `XGBRegressor`, `RandomForestRegressor`, `ExtraTreesRegressor`, `HistGradientBoostingRegressor`, `GradientBoostingRegressor`, and `Ridge` via leak-free 5-fold `GroupKFold` (grouped by canonical product model, using product specs/category/brand/platform/rating without MRP or discount leakage) and saves the best model and benchmark summary under `models/`.

3. **Launch the dashboard**

   ```bash
   streamlit run dashboard.py
   ```

   Includes three views:
   - **Catalog**: Paginated product cards & interactive comparison table with detailed product inspection.
   - **Market insights**: Arbitrage spread dumbbell chart, brand/appliance price averages, platform win counts, and verified discounts.
   - **ML price predictor**: Interactive custom/preset fair-price predictor, deal evaluator, model comparison chart/table, and undervalued listing scanner.

4. **Run scraping pipeline (optional)**

   ```bash
   python pipeline.py --all --pages 2
   ```

## License

MIT License. See [LICENSE](LICENSE).
