"""Validate source identity, reported-price mapping, and seasonal expiry statistics."""
import argparse,datetime as dt,json,sys,tempfile
from pathlib import Path
from unittest.mock import patch
import numpy as np
import pandas as pd
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import negotiated_hogs as nh

ap=argparse.ArgumentParser()
ap.add_argument("--csv",type=Path,required=True)
ap.add_argument("--dashboard",type=Path,default=Path(__file__).resolve().parents[1]/"hog_spreads_seasonal.json")
ap.add_argument("--baseline",type=Path)
a=ap.parse_args()
frame=pd.read_csv(a.csv)
assert frame["date"].is_unique and frame["date"].is_monotonic_increasing
assert set(frame["source_slug"])=={2513,2675}
assert (frame.loc[frame.date<"2021-01-01","source_slug"]==2513).all()
assert (frame.loc[frame.date>="2021-01-01","source_slug"]==2675).all()
assert (frame["price"].dropna()>0).all()
d=json.loads(a.dashboard.read_text())
block=d["forward_paths"]["negotiated"]
assert block["status"]=="ok"
assert block["anchor_price"]==float(frame.dropna(subset=["price"]).iloc[-1]["price"])
series=pd.Series(frame["price"].values,index=pd.to_datetime(frame["date"])).dropna()
anchor=dt.date.fromisoformat(block["anchor_date"])
prior_years=list(map(int,block["expiry"]["years"]))
assert len(prior_years)==10
for marker in block["markers"]:
    change=[]
    percent=[]
    for year in prior_years:
        origin=pd.Timestamp(anchor.replace(year=year))
        price=float(series.loc[:origin].iloc[-1])
        end=origin+pd.Timedelta(days=marker["days"])
        delta=float(series.loc[:end].iloc[-1])-price
        change.append(delta)
        percent.append(delta/price*100)
    assert abs(np.median(change)-marker["usd"]["median"])<=0.00051
    assert abs(np.median(percent)-marker["pct"]["median"])<=0.00051
    assert marker["usd"]["n"]==10
    assert abs(block["anchor_price"]+marker["usd"]["median"]-marker["implied_median"])<0.00001
if a.baseline:
    base=json.loads(a.baseline.read_text())
    without=json.loads(a.dashboard.read_text())
    del without["forward_paths"]["negotiated"]
    assert without==base,"Existing data changed"
fixture={"report_date":"12/02/2026","purchase_type":nh.PURCHASE_TYPE,"wtd_avg":"32.22","head_count":"6,093","price_low":"27.00","price_high":"35.00","price_chg":"-1.18"}
other=[{**fixture,"purchase_type":"Negotiated (live basis)","wtd_avg":"99"},
       {**fixture,"purchase_type":"Combined Negotiated/Negotiated Formula (carcass basis)","wtd_avg":"88"}]
payload={"results":[fixture,*other]}
rows=nh.parse_rows(payload,2675,dt.date(2026,12,2),dt.date(2026,12,2))
assert len(rows)==1 and rows[0]["price"]==32.22 and rows[0]["head_count"]==6093
assert nh.parse_rows({"results":[{**fixture,"wtd_avg":None}]},2675,dt.date(2026,12,2),dt.date(2026,12,2))[0]["price"] is None
try:nh.parse_rows({"results":[fixture],"stats":{"totalRows:":2}},2675,dt.date(2026,12,2),dt.date(2026,12,2))
except ValueError:pass
else:raise AssertionError("Truncated response accepted")
with tempfile.TemporaryDirectory() as temp:
    cache=Path(temp)/"test.csv"
    frame.tail(3).to_csv(cache,index=False)
    old=cache.read_bytes()
    with patch.object(nh,"fetch_window",side_effect=RuntimeError("simulated provider outage")):
        nh.refresh(cache,anchor)
    assert cache.read_bytes()==old,"Failed refresh overwrote cache"
print(json.dumps({"status":"PASS","source_rows":len(frame),"valid_prices":int(frame.price.notna().sum()),"history_start":frame.date.min(),"expiry_statistics":len(block["markers"]),"prior_years":prior_years,"existing_data_unchanged":bool(a.baseline),"wrong_purchase_types_excluded":True,"suppression_preserved":True,"cache_failure_fallback":True}))
