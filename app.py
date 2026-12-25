from pathlib import Path
import pandas as pd
import streamlit as st

st.set_page_config(
    page_title="Zippto Night Owl | Unit Economics",
    page_icon="🦉",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Readable, fixed dashboard typography and spacing (no browser zoom required).
st.markdown(
    """
    <style>
      :root {
        --zippto-navy: #0B1F3A;
        --zippto-teal: #0F9F95;
        --zippto-ink: #172B4D;
        --zippto-muted: #52647A;
        --zippto-border: #DCE5EE;
      }
      html, body, [class*="css"] { font-size: 17px !important; }
      .stApp { background: #F5F8FC; color: var(--zippto-ink); }
      [data-testid="stMainBlockContainer"] {
        max-width: 1720px;
        padding-top: 2rem;
        padding-bottom: 3rem;
        padding-left: 2.2rem;
        padding-right: 2.2rem;
      }
      [data-testid="stSidebar"] {
        min-width: 315px;
        max-width: 315px;
      }
      [data-testid="stSidebar"] * { font-size: 16px !important; }
      [data-testid="stSidebar"] h2,
      [data-testid="stSidebar"] h3 { font-size: 21px !important; }
      h1 {
        color: var(--zippto-navy) !important;
        font-size: 2.55rem !important;
        line-height: 1.15 !important;
        font-weight: 800 !important;
        letter-spacing: -0.7px !important;
      }
      h2 {
        color: var(--zippto-navy) !important;
        font-size: 1.75rem !important;
        line-height: 1.25 !important;
        font-weight: 750 !important;
      }
      h3 {
        color: var(--zippto-navy) !important;
        font-size: 1.35rem !important;
        line-height: 1.3 !important;
        font-weight: 700 !important;
      }
      p, label, .stMarkdown, [data-testid="stCaptionContainer"] {
        font-size: 16px !important;
        line-height: 1.55 !important;
      }
      [data-testid="stCaptionContainer"] { color: var(--zippto-muted) !important; }
      [data-testid="stMetric"] {
        background: #FFFFFF;
        border: 1px solid var(--zippto-border);
        border-radius: 16px;
        padding: 20px 20px 18px 20px;
        min-height: 130px;
        box-shadow: 0 3px 12px rgba(11, 31, 58, 0.055);
      }
      [data-testid="stMetricLabel"] p {
        color: var(--zippto-muted) !important;
        font-size: 15px !important;
        font-weight: 650 !important;
      }
      [data-testid="stMetricValue"] {
        color: var(--zippto-navy) !important;
        font-size: 29px !important;
        line-height: 1.2 !important;
        font-weight: 800 !important;
      }
      [data-testid="stMetricDelta"] { font-size: 14px !important; }
      [data-testid="stDataFrame"] { font-size: 15px !important; }
      [data-testid="stDataFrame"] * { font-size: 14px !important; }
      [data-testid="stPlotlyChart"], [data-testid="stVegaLiteChart"] {
        background: #FFFFFF;
        border: 1px solid var(--zippto-border);
        border-radius: 14px;
        padding: 8px;
      }
      div[data-testid="stAlert"] { font-size: 16px !important; }
      .zippto-kicker {
        color: var(--zippto-teal);
        font-size: 13px;
        font-weight: 800;
        letter-spacing: 1.4px;
        text-transform: uppercase;
        margin-bottom: 5px;
      }
      .zippto-note {
        color: var(--zippto-muted);
        font-size: 16px;
        line-height: 1.55;
        margin-top: -7px;
        margin-bottom: 18px;
      }
      hr { border-color: var(--zippto-border) !important; }
      @media (max-width: 900px) {
        [data-testid="stMainBlockContainer"] {
          padding-left: 1rem;
          padding-right: 1rem;
        }
        h1 { font-size: 2rem !important; }
        [data-testid="stMetricValue"] { font-size: 23px !important; }
      }
    </style>
    """,
    unsafe_allow_html=True,
)

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent if (SCRIPT_DIR.parent / "data" / "dashboard_orders.csv.gz").exists() else SCRIPT_DIR
DATA = ROOT / "data"


@st.cache_data
def load_data():
    orders = pd.read_csv(
        DATA / "dashboard_orders.csv.gz",
        compression="gzip",
        parse_dates=["time_ist", "date"],
    )
    store_nights = pd.read_csv(DATA / "store_nights.csv", parse_dates=["date"])
    effects = pd.read_csv(DATA / "experiment_effects.csv")
    weekly = pd.read_csv(DATA / "experiment_weekly.csv")
    economics = pd.read_csv(DATA / "economics_city_band.csv")
    return orders, store_nights, effects, weekly, economics


orders, store_nights, effects, weekly, economics = load_data()

st.markdown('<div class="zippto-kicker">GROCERY DELIVERY · UNIT ECONOMICS</div>', unsafe_allow_html=True)
st.title("Zippto | Night Owl")
st.markdown(
    '<div class="zippto-note">Night delivery launched 28 September 2026 · IST · '
    'Cleaned delivered orders only · Use the filters to explore the results</div>',
    unsafe_allow_html=True,
)

with st.sidebar:
    st.header("Dashboard filters")
    st.caption("Choose one or more values. All KPIs and charts update together.")
    cities = st.multiselect(
        "City", sorted(orders.city.unique()), default=sorted(orders.city.unique())
    )
    bands = st.multiselect("Hour band", ["night", "day"], default=["night", "day"])
    weeks = st.multiselect(
        "Week", sorted(orders.week.unique()), default=sorted(orders.week.unique())
    )
    groups = st.multiselect(
        "Experiment group",
        sorted(orders.experiment_group.dropna().unique()),
        default=sorted(orders.experiment_group.dropna().unique()),
    )

x = orders[
    orders.city.isin(cities)
    & orders.band.isin(bands)
    & orders.week.isin(weeks)
    & orders.experiment_group.isin(groups)
].copy()

if x.empty:
    st.warning("No orders match the selected filters. Select at least one value in each filter.")
    st.stop()

margin = x.contribution_margin.sum()
night_x = x[x.band.eq("night")]
night_customers = night_x.groupby("customer_key").size()
repeat = (night_customers.ge(2).mean() * 100) if len(night_customers) else 0

st.subheader("Key performance indicators")
metric_rows = [
    [
        ("Delivered orders", f"{len(x):,}"),
        ("GMV", f"INR {x.gmv.sum():,.0f}"),
        ("Average order value", f"INR {x.gmv.mean():,.2f}"),
    ],
    [
        ("Contribution margin / order", f"INR {margin / len(x):,.2f}"),
        ("On-time delivery", f"{x.on_time.mean() * 100:.2f}%"),
        ("Night repeat rate", f"{repeat:.2f}%"),
    ],
]
for row in metric_rows:
    metric_cols = st.columns(3, gap="large")
    for col, (label, value) in zip(metric_cols, row):
        col.metric(label, value)

st.divider()
st.subheader("Demand and financial performance")
chart_cols = st.columns(2, gap="large")
with chart_cols[0]:
    st.markdown("### Orders by city and hour band")
    city_band_orders = x.groupby(["city", "band"]).size().unstack(fill_value=0)
    st.bar_chart(city_band_orders, height=410, use_container_width=True)
with chart_cols[1]:
    st.markdown("### Weekly GMV")
    weekly_gmv = x.groupby("week").gmv.sum().sort_index()
    st.line_chart(weekly_gmv, height=410, use_container_width=True)

chart_cols = st.columns(2, gap="large")
with chart_cols[0]:
    st.markdown("### Contribution margin per order by city and band")
    em = x.groupby(["city", "band"]).contribution_margin.agg(["sum", "count"])
    em["margin_per_order"] = em["sum"] / em["count"]
    st.bar_chart(
        em["margin_per_order"].unstack(fill_value=0),
        height=410,
        use_container_width=True,
    )
with chart_cols[1]:
    st.markdown("### Refund rate by hour band")
    rr = x.groupby("band").agg(refund_gmv=("refund_gmv", "sum"), gmv=("gmv", "sum"))
    rr["refund_rate_pct"] = rr.refund_gmv / rr.gmv * 100
    st.bar_chart(rr[["refund_rate_pct"]], height=410, use_container_width=True)

st.divider()
st.subheader("Experiment readout")
st.caption(
    "User-level comparison. All assigned users, including users with zero night orders, "
    "remain in the denominator. Results include 95% confidence intervals and "
    "Welch / delta-method p-values."
)
st.dataframe(effects, use_container_width=True, hide_index=True, height=260)

st.subheader("Weekly novelty trend")
st.line_chart(
    weekly.set_index("week")[["free_orders_per_user", "control_orders_per_user"]],
    height=390,
    use_container_width=True,
)
st.dataframe(weekly, use_container_width=True, hide_index=True, height=250)

st.divider()
st.subheader("Order-level drill-down")
st.caption(
    "Customer IDs are hashed in this public output. Contribution margin includes "
    "each order's allocated store-night costs."
)
show_cols = [
    "order_id", "customer_key", "city", "time_ist", "hour", "band", "week",
    "experiment_group", "gmv", "refund_gmv", "net_gmv", "contribution_margin",
    "on_time", "promised_minutes", "delivered_minutes",
]
st.dataframe(
    x[show_cols].sort_values("time_ist", ascending=False),
    use_container_width=True,
    hide_index=True,
    height=520,
)
st.caption(
    "Method: Net revenue = 22% × (GMV − discount) + delivery fee. Contribution margin "
    "deducts rider cost, packaging and the full night store cost. Store-night fixed costs "
    "are allocated to orders on the same store-night; zero-order store-nights are pooled "
    "by city/date and allocated across that city's night orders."
)
