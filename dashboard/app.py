from pathlib import Path
import pandas as pd
import streamlit as st

st.set_page_config(page_title="Zippto Night Owl | Unit Economics", page_icon="🦉", layout="wide")
ROOT=Path(__file__).resolve().parent
DATA=ROOT/"data"

@st.cache_data
def load_data():
    orders=pd.read_csv(DATA/"dashboard_orders.csv.gz", compression="gzip", parse_dates=["time_ist","date"])
    store_nights=pd.read_csv(DATA/"store_nights.csv", parse_dates=["date"])
    effects=pd.read_csv(DATA/"experiment_effects.csv")
    weekly=pd.read_csv(DATA/"experiment_weekly.csv")
    economics=pd.read_csv(DATA/"economics_city_band.csv")
    return orders,store_nights,effects,weekly,economics

orders,store_nights,effects,weekly,economics=load_data()
st.title("Zippto | Night Owl")
st.caption("Night delivery launched 28 Sep 2026 | IST | Cleaned delivered orders only")

with st.sidebar:
    st.header("Dashboard filters")
    cities=st.multiselect("City", sorted(orders.city.unique()), default=sorted(orders.city.unique()))
    bands=st.multiselect("Hour band", ["night","day"], default=["night","day"])
    weeks=st.multiselect("Week", sorted(orders.week.unique()), default=sorted(orders.week.unique()))
    groups=st.multiselect("Experiment group", sorted(orders.experiment_group.dropna().unique()), default=sorted(orders.experiment_group.dropna().unique()))

x=orders[orders.city.isin(cities)&orders.band.isin(bands)&orders.week.isin(weeks)&orders.experiment_group.isin(groups)].copy()
if x.empty:
    st.warning("No orders match the selected filters.")
    st.stop()

margin=x.contribution_margin.sum()
night_x=x[x.band.eq("night")]
night_customers=night_x.groupby("customer_key").size()
repeat=(night_customers.ge(2).mean()*100) if len(night_customers) else 0
cols=st.columns(6)
cols[0].metric("Delivered orders", f"{len(x):,}")
cols[1].metric("GMV", f"INR {x.gmv.sum():,.0f}")
cols[2].metric("AOV", f"INR {x.gmv.mean():,.2f}")
cols[3].metric("Contribution margin / order", f"INR {margin/len(x):,.2f}")
cols[4].metric("On-time", f"{x.on_time.mean()*100:.2f}%")
cols[5].metric("Night repeat rate", f"{repeat:.2f}%")

cols=st.columns(2)
with cols[0]:
    st.subheader("Orders by city and hour band")
    st.bar_chart(x.groupby(["city","band"]).size().unstack(fill_value=0))
with cols[1]:
    st.subheader("Weekly GMV")
    st.line_chart(x.groupby("week").gmv.sum())

cols=st.columns(2)
with cols[0]:
    st.subheader("Contribution margin per order by city and band")
    em=x.groupby(["city","band"]).contribution_margin.agg(["sum","count"])
    em["margin_per_order"]=em["sum"]/em["count"]
    st.bar_chart(em["margin_per_order"].unstack(fill_value=0))
with cols[1]:
    st.subheader("Refund rate by hour band")
    rr=x.groupby("band").agg(refund_gmv=("refund_gmv","sum"),gmv=("gmv","sum"))
    rr["refund_rate_pct"]=rr.refund_gmv/rr.gmv*100
    st.bar_chart(rr[["refund_rate_pct"]])

st.subheader("Experiment readout")
st.caption("User-level comparison; all assigned users, including users with zero night orders, are retained in the denominator. 95% confidence intervals and Welch / delta-method p-values.")
st.dataframe(effects, use_container_width=True, hide_index=True)
st.subheader("Weekly novelty trend")
st.line_chart(weekly.set_index("week")[["free_orders_per_user","control_orders_per_user"]])
st.dataframe(weekly, use_container_width=True, hide_index=True)

st.subheader("Order-level drill-down")
st.caption("Customer IDs are hashed in this public output. Contribution margin includes each order's allocated store-night costs.")
show_cols=["order_id","customer_key","city","time_ist","hour","band","week","experiment_group","gmv","refund_gmv","net_gmv","contribution_margin","on_time","promised_minutes","delivered_minutes"]
st.dataframe(x[show_cols].sort_values("time_ist",ascending=False), use_container_width=True, hide_index=True, height=420)
st.caption("Method: Net revenue = 22% x (GMV - discount) + delivery fee. Contribution margin deducts rider cost, packaging and the full night-enabled store cost. Store-night fixed costs are allocated to orders on the same store-night; zero-order store-nights are pooled by city/date and allocated across that city's night orders.")
