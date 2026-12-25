from pathlib import Path
import pandas as pd
import numpy as np
import json, hashlib, textwrap, shutil, zipfile, math
from scipy import stats

BASE=Path(__file__).resolve().parents[1]
OUT=BASE
(OUT/'analysis').mkdir(parents=True,exist_ok=True)
(OUT/'sql').mkdir(exist_ok=True)
(OUT/'dashboard').mkdir(exist_ok=True)
(OUT/'report').mkdir(exist_ok=True)
(OUT/'data').mkdir(exist_ok=True)

# Load source files
raw=pd.read_csv(BASE/'orders.csv')
stores=pd.read_csv(BASE/'stores.csv')
riders=pd.read_csv(BASE/'cost_rider_by_hour.csv')
assignment=pd.read_csv(BASE/'experiment_assignment.csv')
customers=pd.read_csv(BASE/'customers.csv')
cost=json.loads((BASE/'cost_sheet.json').read_text())

CITY_MAP={
    'bangalore':'Bengaluru','blr':'Bengaluru','bengaluru':'Bengaluru',
    'mumbai':'Mumbai','bombay':'Mumbai',
    'gurgaon':'Gurugram','gurugram':'Gurugram',
    'hyd':'Hyderabad','hyderabad':'Hyderabad'
}
LAUNCH=pd.Timestamp('2026-09-28 00:00:00')
DATA_START=pd.Timestamp('2026-08-03 00:00:00')
STORE_COST=float(cost['night_store_cost_per_store_per_night_inr'])
PACKAGING=float(cost['packaging_cost_per_order'])
GM=float(cost['gross_margin_on_goods'])

# Data-quality evidence on raw rows
raw_utc=raw['created_at'].astype(str).str.endswith('Z',na=False)
raw_city_norm=raw['city'].astype(str).str.strip().str.lower().map(CITY_MAP)
raw_unique=raw.drop_duplicates('order_id').copy()
raw_dedup_utc=raw_unique['created_at'].astype(str).str.endswith('Z',na=False)
raw_unique_city_norm=raw_unique['city'].astype(str).str.strip().str.lower().map(CITY_MAP)
raw_test=int(raw['is_test'].astype(bool).sum())

# One row per order_id. The repeated IDs have identical business fields after IST conversion;
# differences are source-system formatting/city casing, so keeping the first is safe.
dedup=raw.drop_duplicates('order_id',keep='first').copy()
dedup['is_utc']=dedup['created_at'].astype(str).str.endswith('Z',na=False)
parsed=pd.to_datetime(dedup['created_at'].astype(str).str.replace('Z','',regex=False),format='mixed',errors='raise')
dedup['time_ist']=parsed+pd.to_timedelta(dedup['is_utc'].astype(int)*330,unit='m')
dedup['city_original']=dedup['city']
dedup['city']=dedup['city'].astype(str).str.strip().str.lower().map(CITY_MAP)
if dedup['city'].isna().any():
    raise ValueError('Unmapped city values found: '+str(raw.loc[dedup['city'].isna(),'city'].unique()))
# Exclude test rows; only delivered records enter order-level analysis.
not_test=dedup.loc[~dedup['is_test'].astype(bool)].copy()
refund_rows=not_test.loc[not_test['status'].eq('REFUNDED')].copy()
refund_rows['parent_order_id']=refund_rows['order_id'].astype(str).str.replace(r'-R$','',regex=True)
refunds=(refund_rows.assign(refunded_gmv=refund_rows['gmv'].abs())
         .groupby('parent_order_id',as_index=True)['refunded_gmv'].sum())
refund_unmatched=int((~refund_rows['parent_order_id'].isin(not_test.loc[not_test.status.eq('DELIVERED'),'order_id'])).sum())
orders=not_test.loc[not_test['status'].eq('DELIVERED')].copy()
orders['refund_gmv']=orders['order_id'].map(refunds).fillna(0.0)
orders['net_gmv']=orders['gmv']-orders['refund_gmv']
orders['date']=orders['time_ist'].dt.normalize()
orders['hour']=orders['time_ist'].dt.hour
orders['band']=np.where(orders['hour'].between(0,3),'night','day')
orders['week']=((orders['date']-DATA_START).dt.days//7)+1
orders['on_time']=orders['delivered_minutes'].le(orders['promised_minutes'])

# Launch period analysis base
s=orders.loc[orders['time_ist'].ge(LAUNCH)].copy()
s['net_revenue']=GM*(s['gmv']-s['discount'])+s['delivery_fee']
s=s.merge(riders.rename(columns={'rider_cost_per_order':'rider_cost'}),left_on='hour',right_on='hour',how='left',validate='many_to_one')
if s['rider_cost'].isna().any(): raise ValueError('Missing rider cost for an hour')
s['packaging_cost']=PACKAGING
s['margin_before_store']=s['net_revenue']-s['rider_cost']-s['packaging_cost']
s=s.merge(assignment[['customer_id','experiment_group']],on='customer_id',how='left',validate='many_to_one')
if s['experiment_group'].isna().any(): raise ValueError('Unassigned customer in post-launch orders')

# Store-night cost accounting: include every night-enabled store for every date from launch to final data date.
store_dates=pd.date_range(LAUNCH.normalize(),s['date'].max(),freq='D')
night_store_ids=stores.loc[stores['night_enabled'].astype(bool),'store_id'].tolist()
store_nights=pd.MultiIndex.from_product([night_store_ids,store_dates],names=['store_id','date']).to_frame(index=False)
store_nights=store_nights.merge(stores[['store_id','city']],on='store_id',how='left',validate='many_to_one')
store_night_orders=(s.loc[s['band'].eq('night')].groupby(['store_id','date']).size().rename('night_orders'))
store_nights=store_nights.join(store_night_orders,on=['store_id','date'])
store_nights['night_orders']=store_nights['night_orders'].fillna(0).astype(int)
store_nights['store_cost']=STORE_COST
store_nights['empty_store_night']=store_nights['night_orders'].eq(0)
# Active store-night cost is divided among orders in that same store-night.
active_alloc=(store_nights.loc[~store_nights.empty_store_night]
              .assign(active_cost_per_order=lambda x:x.store_cost/x.night_orders)
              .set_index(['store_id','date'])['active_cost_per_order'])
# Empty store-night costs are pooled by city/date and spread over that city's night orders on that date.
empty_by_city_date=(store_nights.loc[store_nights.empty_store_night]
                    .groupby(['city','date'])['store_cost'].sum().rename('empty_store_cost'))
city_night_order_counts=(s.loc[s.band.eq('night')].groupby(['city','date']).size().rename('city_night_orders'))
s['active_store_cost_per_order']=0.0
night_mask=s['band'].eq('night')
idx=pd.MultiIndex.from_frame(s.loc[night_mask,['store_id','date']])
s.loc[night_mask,'active_store_cost_per_order']=idx.map(active_alloc).astype(float)
s['empty_store_cost_city_date']=0.0
s.loc[night_mask,'empty_store_cost_city_date']=pd.MultiIndex.from_frame(s.loc[night_mask,['city','date']]).map(empty_by_city_date).fillna(0.0).astype(float)
s['city_night_orders']=0
s.loc[night_mask,'city_night_orders']=pd.MultiIndex.from_frame(s.loc[night_mask,['city','date']]).map(city_night_order_counts).astype(int)
s['empty_store_cost_per_order']=np.where(night_mask,s['empty_store_cost_city_date']/s['city_night_orders'].replace(0,np.nan),0.0)
s['empty_store_cost_per_order']=s['empty_store_cost_per_order'].fillna(0.0)
s['store_cost_per_order']=s['active_store_cost_per_order']+s['empty_store_cost_per_order']
s['contribution_margin']=s['margin_before_store']-s['store_cost_per_order']

# Core answer computations
night=s.loc[s.band.eq('night')].copy(); day=s.loc[s.band.eq('day')].copy()
city_net=s.groupby('city').agg(gmv=('gmv','sum'),refund_gmv=('refund_gmv','sum'),net_gmv=('net_gmv','sum'),orders=('order_id','size')).sort_values('net_gmv',ascending=False)
band_econ=s.groupby('band').agg(orders=('order_id','size'),gmv=('gmv','sum'),refund_gmv=('refund_gmv','sum'),net_gmv=('net_gmv','sum'),revenue=('net_revenue','sum'),rider_cost=('rider_cost','sum'),packaging_cost=('packaging_cost','sum'),store_cost=('store_cost_per_order','sum'),contribution_margin=('contribution_margin','sum'),on_time_rate=('on_time','mean')).reset_index()
band_econ['aov']=band_econ['gmv']/band_econ['orders']
band_econ['margin_per_order']=band_econ['contribution_margin']/band_econ['orders']
band_econ['refund_rate']=band_econ['refund_gmv']/band_econ['gmv']
city_band=s.groupby(['city','band']).agg(orders=('order_id','size'),gmv=('gmv','sum'),refund_gmv=('refund_gmv','sum'),net_gmv=('net_gmv','sum'),revenue=('net_revenue','sum'),rider_cost=('rider_cost','sum'),packaging_cost=('packaging_cost','sum'),store_cost=('store_cost_per_order','sum'),contribution_margin=('contribution_margin','sum'),on_time_rate=('on_time','mean')).reset_index()
city_band['aov']=city_band['gmv']/city_band['orders']
city_band['margin_per_order']=city_band['contribution_margin']/city_band['orders']
city_band['refund_rate']=city_band['refund_gmv']/city_band['gmv']
city_hour=s.groupby(['city','band','hour']).agg(orders=('order_id','size'),gmv=('gmv','sum'),net_gmv=('net_gmv','sum'),revenue=('net_revenue','sum'),rider_cost=('rider_cost','sum'),packaging_cost=('packaging_cost','sum'),store_cost=('store_cost_per_order','sum'),contribution_margin=('contribution_margin','sum'),on_time_rate=('on_time','mean')).reset_index()
city_hour['margin_per_order']=city_hour['contribution_margin']/city_hour['orders']

night_customers=night.groupby('customer_id').size()
night_repeat_pct=100*night_customers.ge(2).mean()
night_share_pct=100*len(night)/len(s)
refund_rates=s.groupby('band').apply(lambda x:x.refund_gmv.sum()/x.gmv.sum(),include_groups=False)
q12=assignment[['customer_id','experiment_group']].copy()
night_user_orders=night.groupby('customer_id').agg(night_orders=('order_id','size'),night_gmv=('gmv','sum'),night_margin=('contribution_margin','sum'))
q12=q12.merge(night_user_orders,on='customer_id',how='left')
q12[['night_orders','night_gmv','night_margin']]=q12[['night_orders','night_gmv','night_margin']].fillna(0)
q12['converted']=q12.night_orders.gt(0).astype(int)
exp_summary=q12.groupby('experiment_group').agg(assigned_users=('customer_id','size'),converted_users=('converted','sum'),conversion=('converted','mean'),night_orders=('night_orders','sum'),orders_per_assigned_user=('night_orders','mean'),night_gmv=('night_gmv','sum'),contribution_margin=('night_margin','sum'),margin_per_assigned_user=('night_margin','mean')).reset_index()
exp_summary['aov']=exp_summary.night_gmv/exp_summary.night_orders
exp_summary['margin_per_night_order']=exp_summary.contribution_margin/exp_summary.night_orders

# Statistical functions at user level, with all assigned users (including zero-order users).
def welch(a,b):
    a=np.asarray(a,dtype=float);b=np.asarray(b,dtype=float)
    d=a.mean()-b.mean(); se=np.sqrt(a.var(ddof=1)/len(a)+b.var(ddof=1)/len(b))
    p=stats.ttest_ind(a,b,equal_var=False).pvalue
    return d,se,p,d-1.96*se,d+1.96*se

def experiment_metrics(users):
    f=users.loc[users.experiment_group.eq('free_delivery')]
    c=users.loc[users.experiment_group.eq('control')]
    rows=[]
    for metric,col in [('conversion','converted'),('night_orders_per_assigned_user','night_orders'),('margin_per_assigned_user','night_margin')]:
        d,se,p,lo,hi=welch(f[col],c[col])
        rows.append({'metric':metric,'free_delivery':f[col].mean(),'control':c[col].mean(),'difference':d,'lift_pct':(100*d/c[col].mean() if c[col].mean()!=0 else np.nan),'ci95_low_difference':lo,'ci95_high_difference':hi,'p_value':p})
    # AOV is a ratio metric. Delta-method standard errors over all randomized users.
    def ratio(g):
        orders=g.night_orders.to_numpy(dtype=float);gmv=g.night_gmv.to_numpy(dtype=float)
        r=gmv.sum()/orders.sum()
        influence=(gmv-r*orders)/orders.mean()
        return r,influence.var(ddof=1)/len(g)
    rf,vf=ratio(f);rc,vc=ratio(c); diff=rf-rc;se=np.sqrt(vf+vc)
    rows.append({'metric':'night_aov','free_delivery':rf,'control':rc,'difference':diff,'lift_pct':100*diff/rc,'ci95_low_difference':diff-1.96*se,'ci95_high_difference':diff+1.96*se,'p_value':2*stats.norm.sf(abs(diff/se)) if se>0 else np.nan})
    return pd.DataFrame(rows)

exp_effects=experiment_metrics(q12)
# Weekly novelty analysis: use all assigned users as denominator in each launch week.
weekly_rows=[]
for wk,week_orders in night.groupby('week'):
    u=assignment[['customer_id','experiment_group']].merge(
        week_orders.groupby('customer_id').size().rename('night_orders'),left_on='customer_id',right_index=True,how='left')
    u['night_orders']=u['night_orders'].fillna(0)
    f=u[u.experiment_group.eq('free_delivery')].night_orders
    c=u[u.experiment_group.eq('control')].night_orders
    diff,se,p,lo,hi=welch(f,c)
    weekly_rows.append({'week':int(wk),'free_orders_per_user':f.mean(),'control_orders_per_user':c.mean(),'difference':diff,'lift_pct':100*diff/c.mean() if c.mean()!=0 else np.nan,'ci95_low_difference':lo,'ci95_high_difference':hi,'p_value':p,'night_orders_total':len(week_orders)})
weekly_effects=pd.DataFrame(weekly_rows)

# Randomisation checks: city mix and pre-period customer ordering behaviour.
pre=orders.loc[orders.time_ist.lt(LAUNCH)].groupby('customer_id').agg(pre_orders=('order_id','size'),pre_gmv=('gmv','sum'))
rand=assignment.merge(customers[['customer_id','city','signup_date']],on='customer_id',how='left',validate='one_to_one')
rand=rand.merge(pre,on='customer_id',how='left')
rand[['pre_orders','pre_gmv']]=rand[['pre_orders','pre_gmv']].fillna(0)
city_ct=pd.crosstab(rand['city'],rand['experiment_group'])
city_chi=stats.chi2_contingency(city_ct)
rand_rows=[]
for metric in ['pre_orders','pre_gmv']:
    f=rand.loc[rand.experiment_group.eq('free_delivery'),metric]
    c=rand.loc[rand.experiment_group.eq('control'),metric]
    d,se,p,lo,hi=welch(f,c)
    rand_rows.append({'balance_check':metric,'free_delivery_mean':f.mean(),'control_mean':c.mean(),'difference':d,'ci95_low_difference':lo,'ci95_high_difference':hi,'p_value':p})
rand_checks=pd.DataFrame(rand_rows)

# Data-quality table with counts before and after each correction.
quality={
 'raw_rows':int(len(raw)),
 'duplicate_order_rows_removed':int(raw.order_id.duplicated().sum()),
 'rows_after_deduplication':int(len(dedup)),
 'test_rows_raw':int(raw_test),
 'test_rows_after_deduplication':int(dedup.is_test.astype(bool).sum()),
 'rows_after_test_exclusion':int(len(not_test)),
 'city_rows_normalized_raw':int((raw['city']!=raw_city_norm).sum()),
 'city_rows_normalized_after_dedup':int((dedup['city_original']!=raw_unique_city_norm).sum()),
 'utc_timestamp_rows_raw':int(raw_utc.sum()),
 'utc_timestamp_rows_after_dedup':int(raw_dedup_utc.sum()),
 'utc_timestamps_converted_to_ist':int(dedup.is_utc.sum()),
 'refund_rows_after_dedup_and_test_exclusion':int(len(refund_rows)),
 'refund_rows_unmatched_to_delivered_order':refund_unmatched,
 'delivered_orders_after_cleaning':int(len(orders)),
 'cancelled_rows_excluded':int(not_test.status.eq('CANCELLED').sum()),
 'delivered_rows_since_launch':int(len(s)),
 'orders_since_launch':int(len(s)),
 'night_orders_since_launch':int(len(night)),
 'day_orders_since_launch':int(len(day)),
 'store_nights_included_since_launch':int(len(store_nights)),
 'empty_store_nights_included_since_launch':int(store_nights.empty_store_night.sum()),
 'total_night_store_cost_included_inr':float(store_nights.store_cost.sum()),
 'unmapped_city_rows_after_normalization':int(dedup.city.isna().sum()),
}

# SQL snippets for each question will be in a separate file, with query IDs mirrored in answer table.
# Export outputs.
for name,df in {
 'city_net_gmv.csv':city_net.reset_index(),
 'economics_band.csv':band_econ,
 'economics_city_band.csv':city_band,
 'economics_city_hour.csv':city_hour,
 'store_nights.csv':store_nights,
 'experiment_summary.csv':exp_summary,
 'experiment_effects.csv':exp_effects,
 'experiment_weekly.csv':weekly_effects,
 'randomisation_checks.csv':rand_checks,
}.items(): df.to_csv(OUT/'data'/name,index=False)

# Sanitised order-level data for Streamlit; hashed customer key, no raw customer IDs.
public=s.copy()
public['customer_key']=public['customer_id'].astype(str).map(lambda x:hashlib.sha256(x.encode()).hexdigest()[:16])
keep=['order_id','customer_key','city','time_ist','date','hour','band','week','experiment_group','gmv','discount','delivery_fee','net_gmv','refund_gmv','net_revenue','rider_cost','packaging_cost','active_store_cost_per_order','empty_store_cost_per_order','store_cost_per_order','contribution_margin','on_time','promised_minutes','delivered_minutes']
public[keep].to_csv(OUT/'data'/'dashboard_orders.csv.gz',index=False,compression='gzip')
# Store nights data, only operational aggregates and no customer fields.
store_nights.to_csv(OUT/'data'/'store_nights.csv',index=False)
(OUT/'data'/'quality_summary.json').write_text(json.dumps(quality,indent=2))

# Answers and human-readable query mapping.
q2lines='; '.join([f"{city}: INR {v:,.2f}" for city,v in city_net.net_gmv.items()])
night_e=band_econ.set_index('band').loc['night']; day_e=band_econ.set_index('band').loc['day']
q7=city_band.loc[city_band.band.eq('night')].sort_values('margin_per_order').iloc[0]
rep_customers=int(len(night_customers));repeat_customers=int(night_customers.ge(2).sum())
exp_lookup=exp_summary.set_index('experiment_group')
free=exp_lookup.loc['free_delivery'];control=exp_lookup.loc['control']
lift=100*(free.orders_per_assigned_user/control.orders_per_assigned_user-1)
answers=[
 (1,'Delivered orders after cleaning (all 16 weeks)',f"{len(orders):,}",'Q1','COUNT(*) from cleaned delivered-order table, all weeks.'),
 (2,'Net GMV by city since launch (ranked)',q2lines,'Q2','SUM(GMV - linked refunded GMV) grouped by canonical city, descending.'),
 (3,'Night-order share since launch',f"{night_share_pct:.2f}% ({len(night):,} of {len(s):,})",'Q3','Night delivered orders 00:00-03:59 IST divided by all delivered orders since launch.'),
 (4,'Average GMV / AOV: night vs day',f"Night INR {night_e.aov:,.2f}; Day INR {day_e.aov:,.2f}",'Q4','AVG(GMV) by IST hour band since launch.'),
 (5,'On-time delivery: night vs day',f"Night {night_e.on_time_rate*100:.2f}%; Day {day_e.on_time_rate*100:.2f}%",'Q5','AVG(delivered_minutes <= promised_minutes) by IST hour band.'),
 (6,'Contribution margin per order: night vs day',f"Night INR {night_e.margin_per_order:,.2f}; Day INR {day_e.margin_per_order:,.2f}",'Q6','SUM(22%*(GMV-discount)+delivery fee-rider-packaging-store cost) / delivered orders; includes every enabled store-night.'),
 (7,'City with most negative night contribution margin / order',f"{q7.city}: INR {q7.margin_per_order:,.2f} per night order",'Q7','City-night total contribution margin divided by city-night delivered orders; ranked ascending.'),
 (8,'Night repeat rate',f"{night_repeat_pct:.2f}% ({repeat_customers:,} of {rep_customers:,} night customers)",'Q8','Customers with 2+ night orders / customers with at least 1 night order.'),
 (9,'Refunded GMV as % of GMV: night vs day',f"Night {night_e.refund_rate*100:.2f}%; Day {day_e.refund_rate*100:.2f}%",'Q9','SUM(linked refunded GMV) / SUM(GMV), by IST hour band.'),
 (10,'Duplicate order rows removed',f"{quality['duplicate_order_rows_removed']:,}",'Q10','COUNT of repeated order_id rows after the first occurrence in raw orders.'),
 (11,'Raw rows stamped in UTC',f"{quality['utc_timestamp_rows_raw']:,}",'Q11','COUNT raw created_at values ending in Z, before cleaning.'),
 (12,'Night orders per assigned user: free delivery vs control',f"Free {free.orders_per_assigned_user:.3f}; Control {control.orders_per_assigned_user:.3f}; Lift {lift:.2f}%",'Q12','Total night orders in each randomized group / all users assigned to that group; includes zero-order users.'),
]
ans_df=pd.DataFrame(answers,columns=['Question','Business question','Answer','SQL query ID','Query / calculation'])
query_map={
 'Q1':'SELECT COUNT(*) FROM delivered_orders;',
 'Q2':'SELECT city, SUM(net_gmv) AS net_gmv FROM since_launch GROUP BY city ORDER BY net_gmv DESC;',
 'Q3':"SELECT 100.0 * COUNT(*) FILTER (WHERE hour_band='night') / COUNT(*) FROM since_launch;",
 'Q4':'SELECT hour_band, AVG(gmv) AS aov FROM since_launch GROUP BY hour_band;',
 'Q5':'SELECT hour_band, 100.0*AVG(CASE WHEN on_time THEN 1.0 ELSE 0.0 END) FROM since_launch GROUP BY hour_band;',
 'Q6':'SELECT hour_band, SUM(contribution_margin)/COUNT(*) FROM economics_orders GROUP BY hour_band;',
 'Q7':"SELECT city, SUM(contribution_margin)/COUNT(*) AS margin_per_order FROM economics_orders WHERE hour_band='night' GROUP BY city ORDER BY margin_per_order LIMIT 1;",
 'Q8':"WITH c AS (SELECT customer_id, COUNT(*) n FROM since_launch WHERE hour_band='night' GROUP BY 1) SELECT 100.0*COUNT(*) FILTER (WHERE n>=2)/COUNT(*) FROM c;",
 'Q9':'SELECT hour_band, 100.0*SUM(refund_gmv)/SUM(gmv) FROM since_launch GROUP BY hour_band;',
 'Q10':'SELECT COUNT(*)-COUNT(DISTINCT order_id) FROM raw_orders;',
 'Q11':"SELECT COUNT(*) FILTER (WHERE RIGHT(created_at,1)='Z') FROM raw_orders;",
 'Q12':"WITH u AS (SELECT a.customer_id,a.experiment_group,COUNT(s.order_id) n FROM raw_assignment a LEFT JOIN since_launch s ON s.customer_id=a.customer_id AND s.hour_band='night' GROUP BY 1,2), g AS (SELECT experiment_group,COUNT(*) assigned_users,SUM(n) night_orders,AVG(n) night_orders_per_assigned_user FROM u GROUP BY 1) SELECT g.*,100.0*(f.night_orders_per_assigned_user/c.night_orders_per_assigned_user-1) AS lift_pct FROM g CROSS JOIN (SELECT night_orders_per_assigned_user FROM g WHERE experiment_group='free_delivery') f CROSS JOIN (SELECT night_orders_per_assigned_user FROM g WHERE experiment_group='control') c;"
}
ans_df['SQL Query']=ans_df['SQL query ID'].map(query_map)
ans_df.to_csv(OUT/'data'/'answer_table.csv',index=False)

# Save a clean machine-readable full summary.
summary={
 'quality':quality,
 'answers':{str(r[0]):{'question':r[1],'answer':r[2],'query_id':r[3],'calculation':r[4]} for r in answers},
 'night_share_pct':night_share_pct,
 'night_customers':rep_customers,
 'night_repeat_customers':repeat_customers,
 'experiment_lift_pct':lift,
 'experiment':exp_summary.to_dict(orient='records'),
 'experiment_effects':exp_effects.to_dict(orient='records'),
}
(OUT/'data'/'project_summary.json').write_text(json.dumps(summary,indent=2,default=float))

# User-facing concise results for debugging.
print('QUALITY',json.dumps(quality,indent=2))
print('\nANSWERS')
print(ans_df.to_string(index=False))
print('\nCITY BAND')
print(city_band[['city','band','orders','margin_per_order','store_cost','refund_rate']].to_string(index=False))
print('\nEXPERIMENT SUMMARY')
print(exp_summary.to_string(index=False))
print('\nEXPERIMENT EFFECTS')
print(exp_effects.to_string(index=False))
print('\nWEEKLY')
print(weekly_effects.to_string(index=False))
print('\nRANDOM')
print('City group randomization chi-square p=',city_chi.pvalue)
print(rand_checks.to_string(index=False))
