import sys, warnings; warnings.filterwarnings("ignore"); sys.path.insert(0,".")
import pandas as pd, numpy as np
from pathlib import Path
from src.strategies.momentum_rotation import build_panels, momentum_scores, plan_rotation, select_targets
mem=pd.read_csv("/tmp/study/membership.csv",parse_dates=["valid_from","valid_to"]); mem=mem[mem.index_name=="Nifty 500"]
feed={}
for s in sorted(set(mem.symbol)):
    for d in ("data_cache","/tmp/study/pitcache"):
        f=Path(d)/f"{s}_historical.csv"
        if f.exists():
            df=pd.read_csv(f,index_col=0,parse_dates=True); df.columns=[c.lower() for c in df.columns]; feed[s]=df.loc["2012-01-01":]; break
close,openp,value=build_panels(feed); scores=momentum_scores(close); idx=close.index

def run(start,top_n,stop,cap=1_000_000,cost=0.0017):
    dates=idx[idx>=pd.Timestamp(start)]
    me=list(pd.Series(dates,index=dates).groupby([dates.year,dates.month]).last()); pos={d:i for i,d in enumerate(idx)}
    cash=cap; sh={}; ent={}; last={}; curve={}; nstop=0
    for k,m in enumerate(me):
        i0=pos[m]
        if i0+1>=len(idx): break
        end=pos[me[k+1]] if k+1<len(me) else len(idx)-1
        live=mem[(mem.valid_from<=m)&(mem.valid_to.isna()|(mem.valid_to>m))]
        tg=list(select_targets(close,value,i0,top_n,set(live.symbol),scores).index)
        o=openp.iloc[i0+1]; px={s:float(o[s]) for s in set(tg)|set(sh) if pd.notna(o.get(s))}
        for s in sh: px.setdefault(s,last.get(s,0.0))
        pl=plan_rotation(tg,dict(sh),px,cash,top_n)
        for s,q in pl["sells"]:
            cash+=q*px[s]*(1-cost); del sh[s]; ent.pop(s,None)
        for s,q,p in pl["buys"]:
            sp=q*p; fee=sp*cost
            if sp+fee>cash:
                q=int(cash/(p*(1+cost)))
                if q<1: continue
                sp=q*p; fee=sp*cost
            cash-=sp+fee; sh[s]=q; ent[s]=p; last[s]=p
        for j in range(i0+1,end+1):
            row=close.iloc[j]
            for s in list(sh):
                if pd.notna(row.get(s)):
                    last[s]=float(row[s])
                    if stop and row[s]<=ent[s]*(1-stop):
                        cash+=sh[s]*row[s]*(1-cost); del sh[s]; ent.pop(s); nstop+=1
            curve[idx[j]]=cash+sum(q*last.get(s,0) for s,q in sh.items())
    eq=pd.Series(curve); yrs=(eq.index[-1]-eq.index[0]).days/365.25
    yr=eq.groupby(eq.index.year).last().pct_change().dropna()
    return round(((eq.iloc[-1]/cap)**(1/yrs)-1)*100,1), round((eq/eq.cummax()-1).min()*100,1), nstop, round(yr.min()*100,1)
for start in ("2018-01-01","2021-01-01"):
    for n in (10,20):
        print(start[:4],"N",n,flush=True)
        for stop in (None,0.15,0.20,0.25,0.30):
            print("   stop",stop,"-> CAGR, maxDD, stops hit, worst year:",run(start,n,stop),flush=True)
