import sys, warnings; warnings.filterwarnings("ignore"); sys.path.insert(0,".")
import pandas as pd, numpy as np
from pathlib import Path
from src.backtest.rotation_backtest import rotation_backtest
mem=pd.read_csv("/tmp/study/membership.csv",parse_dates=["valid_from","valid_to"]); mem=mem[mem.index_name=="Nifty 500"]
feed={}
for s in sorted(set(mem.symbol)):
    for d in ("data_cache","/tmp/study/pitcache"):
        f=Path(d)/f"{s}_historical.csv"
        if f.exists():
            df=pd.read_csv(f,index_col=0,parse_dates=True); df.columns=[c.lower() for c in df.columns]; feed[s]=df.loc["2012-01-01":]; break
for N in (10,20):
  for start in ("2018-01-01","2021-01-01"):
    eq=rotation_backtest(feed,pd.Timestamp(start),top_n=N,capital=1e5,membership=mem)["equity_curve"]
    r=eq.pct_change().fillna(0); days=eq.index.to_series().diff().dt.days.fillna(1)
    yrs=(eq.index[-1]-eq.index[0]).days/365.25
    for L in (1,1.5,2,3,5):
        # constant leverage L (daily rebalanced approximation); interest 0.04%/calendar day on the borrowed (L-1) part
        lr=L*r-(L-1)*0.0004*days
        lev=(1+lr).cumprod(); dead=bool((lev<=0.0).any() or (1+lr<=0).any())
        if dead:
            k=int(np.argmax((1+lr<=0).to_numpy())); res="WIPED OUT on "+str(eq.index[k].date())
        else:
            res="final x%.2f  CAGR %.0f%%  maxDD %.0f%%  lowest value Rs %.0f of 1,00,000"%(lev.iloc[-1],((lev.iloc[-1])**(1/yrs)-1)*100,float((lev/lev.cummax()-1).min())*100,float(lev.min())*1e5)
        print(f"N={N} from {start[:4]} leverage {L}x: {res}")
