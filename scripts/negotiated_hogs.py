"""USDA national negotiated carcass-base price, afternoon report.
LM_HG203 / AMS 2513 through 2020; national section of AMS 2675 from 2021.
Exact purchase type: Negotiated (carcass basis). Never substitute live,
formula, net-price, or slaughter data. Suppressed values remain missing.
"""
from __future__ import annotations
import argparse, concurrent.futures, datetime as dt, json, logging, math
from pathlib import Path
import pandas as pd
import requests

LOG=logging.getLogger(__name__)
PURCHASE_TYPE="Negotiated (carcass basis)"
API="https://mpr.datamart.ams.usda.gov/services/v1.1/reports"
COLUMNS=["date","price","head_count","price_low","price_high","price_change","source_slug","published_at"]
def number(value):
    try:
        n=float(str(value).replace(",",""))
        return n if math.isfinite(n) else None
    except (TypeError,ValueError):return None

def parse_rows(payload, slug, start, end):
    if not isinstance(payload,dict) or not isinstance(payload.get("results"),list):
        raise ValueError("Unexpected USDA response schema")
    raw=payload["results"]
    stats=payload.get("stats",{})
    total=stats.get("totalRows:",stats.get("totalRows",len(raw)))
    if int(total)>len(raw):raise ValueError("USDA response truncated")
    rows=[]
    for r in raw:
        if " ".join(str(r.get("purchase_type","")).split())!=PURCHASE_TYPE:continue
        day=dt.datetime.strptime(r["report_date"],"%m/%d/%Y").date()
        if not start<=day<=end:raise ValueError("USDA returned a date outside the requested window")
        price=number(r.get("wtd_avg"))
        if price is not None and price<=0:raise ValueError("Nonpositive carcass-base price")
        rows.append({"date":day.isoformat(),"price":price,"head_count":number(r.get("head_count")),
            "price_low":number(r.get("price_low")),"price_high":number(r.get("price_high")),
            "price_change":number(r.get("price_chg")),"source_slug":slug,
            "published_at":r.get("published_date","")})
    return rows

def fetch_window(start,end):
    slug=2513 if start.year<=2020 else 2675
    section="Barrows/Gilts (producer/packer sold)" if slug==2513 else "National Volume and Price Data"
    r=requests.get(f"{API}/{slug}/{section}",params={"q":f"report_date={start:%m/%d/%Y}:{end:%m/%d/%Y}"},timeout=45)
    r.raise_for_status()
    rows=parse_rows(r.json(),slug,start,end)
    LOG.info("%s..%s: %s national negotiated observations",start,end,len(rows))
    return rows

def refresh(csv_path,today,start_year=2001,offline=False):
    csv_path=Path(csv_path)
    prior=pd.read_csv(csv_path) if csv_path.exists() else pd.DataFrame(columns=COLUMNS)
    if offline:return prior
    start=dt.date(start_year,1,1) if prior.empty else dt.date.fromisoformat(str(prior["date"].max()))-dt.timedelta(days=14)
    windows=[(max(start,dt.date(y,1,1)),min(today,dt.date(y,12,31))) for y in range(start.year,today.year+1)]
    fetched=[]
    errors=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(4,max(1,len(windows)))) as pool:
        pending={pool.submit(fetch_window,a,b):(a,b) for a,b in windows if a<=b}
        for future in concurrent.futures.as_completed(pending):
            try:fetched.extend(future.result())
            except Exception as e:errors.append(f"{pending[future]}: {e}")
    if errors:
        if prior.empty:raise RuntimeError("Incomplete initial history: "+"; ".join(errors))
        LOG.warning("Negotiated hog update failed; keeping dated cache: %s","; ".join(errors))
        return prior
    if not fetched:
        if prior.empty:raise ValueError("No negotiated hog history returned")
        return prior
    frame=pd.DataFrame(fetched,columns=COLUMNS)
    frame["_published"]=pd.to_datetime(frame["published_at"],format="%m/%d/%Y %H:%M:%S",errors="coerce")
    frame=frame.sort_values(["date","_published"]).drop_duplicates("date",keep="last").drop(columns="_published")
    # Refetched dates, including suppressed prices, supersede their older cache entries.
    result=pd.concat([prior[~prior["date"].isin(frame["date"])],frame],ignore_index=True)
    result=result.sort_values("date").reset_index(drop=True)
    csv_path.parent.mkdir(parents=True,exist_ok=True)
    temp=csv_path.with_suffix(".csv.tmp")
    result.to_csv(temp,index=False)
    temp.replace(csv_path)
    return result

def build_block(builder,csv_path,today,ends,offline=False):
    try:frame=refresh(csv_path,today,offline=offline)
    except Exception:
        LOG.exception("Negotiated cash history unavailable")
        return {"kind":"cash","key":"negotiated","contract":"National negotiated cash (PM)","status":"awaiting"}
    usable=frame.dropna(subset=["price"])
    series=pd.Series(usable["price"].astype(float).values,index=pd.to_datetime(usable["date"]))
    block=builder("negotiated","National negotiated cash (PM)","Negotiated cash",series,ends)
    if block.get("status")=="ok":
        latest=usable.iloc[-1]
        block["source"]="USDA LM_HG203 / AMS 2675, national negotiated carcass-base price, afternoon"
        block["unit"]="$/cwt carcass base"
        block["head_count"]=int(latest["head_count"]) if pd.notna(latest["head_count"]) else None
        block["daily_change"]=float(latest["price_change"]) if pd.notna(latest["price_change"]) else None
        block["history_start"]=str(usable["date"].iloc[0])
        block["history_end"]=str(usable["date"].iloc[-1])
        block["n_observations"]=len(usable)
        block["last_report_date"]=str(frame["date"].max())
        block["history_source"]="AMS 2513 through 2020; AMS 2675 national section from 2021; exact negotiated carcass-basis weighted average"
    return block

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv",type=Path,required=True)
    parser.add_argument("--as-of",type=dt.date.fromisoformat,default=dt.date.today())
    parser.add_argument("--start-year",type=int,default=2001)
    args=parser.parse_args()
    logging.basicConfig(level=logging.INFO,format="%(asctime)s %(message)s")
    frame=refresh(args.csv,args.as_of,args.start_year)
    print(json.dumps({"rows":len(frame),"valid_prices":int(frame["price"].notna().sum()),"first":str(frame["date"].min()),"last":str(frame["date"].max()),"latest":frame.iloc[-1].where(pd.notna(frame.iloc[-1]),None).to_dict()},default=str))
