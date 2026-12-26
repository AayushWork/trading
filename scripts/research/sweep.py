import sys, warnings; warnings.filterwarnings("ignore"); sys.path.insert(0,".")
import pandas as pd, json
from pathlib import Path
from src.backtest.rotation_backtest import rotation_backtest
mem=pd.read_csv("/tmp/study/membership.csv",parse_dates=["valid_from","valid_to"]); mem=mem[mem.index_name=="Nifty 500"]
feed={}
for s in sorted(set(mem.symbol)):
    for d in ("data_cache","/tmp/study/pitcache"):
        f=Path(d)/f"{s}_historical.csv"
        if f.exists():
            df=pd.read_csv(f,index_col=0,parse_dates=True); df.columns=[c.lower() for c in df.columns]; feed[s]=df.loc["2012-01-01":]; break
cur=set(pd.read_csv("data_cache/nifty500_constituents.csv")["Symbol"])
out=[]
for start in ("2018-01-01","2021-01-01","2023-01-01"):
    for label,f,m in (("PIT",feed,mem),("current",{s:d for s,d in feed.items() if s in cur},None)):
        for n in (3,5,8,10,12,15,20):
            r=rotation_backtest(f,pd.Timestamp(start),top_n=n,capital=1_000_000,membership=m)
            eq=r["equity_curve"]; yr=eq.groupby(eq.index.year).last().pct_change().dropna()
            row=dict(start=start[:4],univ=label,n=n,cagr=r["cagr_pct"],at=r["cagr_after_tax_pct"],mdd=r["max_drawdown_pct"],turn=r["turnover_per_year"],worst_yr=round(float(yr.min())*100,1) if len(yr) else None)
            print(row,flush=True); out.append(row)
json.dump(out,open("/tmp/study/sweep.json","w"))
