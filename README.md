# Zippto Night Owl - Data Analyst (Gen AI) Build

A reproducible analysis of 16 weeks of grocery orders, focusing on the midnight-to-4 AM service launched on 28 September 2026. The public dashboard uses cleaned, de-identified order-level outputs. Raw customer-level source files are intentionally not included in this public submission pack.

## Project contents
- `app.py` - Streamlit dashboard with city, hour-band, week and experiment-group filters, KPIs, experiment readout and order drill-down.
- `data/dashboard_orders.csv.gz` - cleaned since-launch delivered-order data for the dashboard; customer IDs are one-way hashed.
- `data/store_nights.csv` - all enabled store-nights and allocated cost inputs.
- `data/answer_table.csv` - all 12 answers, calculation notes and SQL statements.
- `data/economics_*.csv`, `data/experiment_*.csv` - supporting analysis outputs.
- `sql/zippto_analysis.sql` - DuckDB SQL setup and all 12 answer queries.
- `analysis/build_pipeline.py` - end-to-end cleaning and analysis pipeline.
- `report/Zippto_Night_Owl_Analysis.pdf` - report including the one-page CFO memo.

## Reproduce from source data
1. Download the supplied Zippto v1.1 dataset and extract locally.
2. Place `orders.csv`, `customers.csv`, `stores.csv`, `riders.csv`, `experiment_assignment.csv`, `cost_sheet.json`, and `cost_rider_by_hour.csv` in a local working copy of this project root. Do not commit raw source data or un-hashed customer IDs.
3. Run `python -m pip install -r requirements.txt`.
4. Run `python analysis/build_pipeline.py` from the repository root.
5. Run the SQL in `sql/zippto_analysis.sql` with DuckDB from the repository root to reproduce the answer queries.
6. Run the dashboard with `streamlit run app.py`.

## Deploy the live dashboard
Push this repository to GitHub. In Streamlit Community Cloud, create a new app, select this repository, branch `main`, and file path `app.py`. The app reads only the included `data/` outputs and does not require source raw data. Copy the resulting public app URL into the submission form. Check the URL in an incognito window before submitting.

## Definitions and methodology
- Night is 00:00-03:59 IST; all other times are day. UTC timestamps ending in `Z` are shifted by 330 minutes to IST; app timestamps are already IST.
- Since launch means on or after 28 September 2026 00:00 IST.
- Cleaning deduplicates by `order_id`, normalizes city aliases, excludes test orders, and analyses `DELIVERED` rows only. Refund rows are negative `REFUNDED` records linked to original orders by removing the `-R` suffix.
- Net GMV = GMV minus linked refunded GMV. The supplied cost sheet specifies net revenue as 22% of (GMV - discount) plus delivery fee. Contribution margin follows that formula and deducts rider, packaging and all night-enabled store-night costs.
- Store costs are considered for every enabled store/date from launch through the final order date, including zero-order store-nights. In this dataset there are 896 enabled store-nights and 0 zero-order store-nights; the zero-order allocation logic remains implemented.
- Experiment metrics use all randomized assigned customers as denominators, retaining users with zero night orders. Weekly lift is measured per assigned user. Statistical tests use Welch two-sample tests; AOV uses a user-level delta-method standard error.

## Important interpretation
Free delivery increased night orders per assigned user by 14.85%, but conversion and AOV differences were not statistically significant. The frequency lift weakened across launch weeks and was approximately zero by week 16. Night contribution margin was negative overall and materially worse in the free-delivery group. The report recommends against a blanket free-delivery rollout and supports redesigning the offer and targeting before another test.

## AI use and validation
AI assisted with code scaffolding, query drafting and report structure. All key counts and calculations were checked against raw data counts, unique order IDs, city/date/store-level cost reconciliations and group-level experiment summaries. The initial AI-generated experiment script referenced a pre-adjustment margin field. The current data has zero zero-order enabled store-nights, so this made no numerical difference here; the final code uses the fully loaded margin field and handles zero-order store-nights correctly if they occur.
