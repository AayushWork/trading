import sys, warnings, json; warnings.filterwarnings("ignore"); sys.path.insert(0,".")
import pandas as pd, numpy as np
from pathlib import Path
from src.backtest.rotation_backtest import rotation_backtest
from src.backtest.sepa_backtest import sepa_backtest
from src.strategies.sepa import *
mem=pd.read_csv("/tmp/study/membership.csv",parse_dates=["valid_from","valid_to"]); mem=mem[mem.index_name=="Nifty 500"]
feed={}
for s in sorted(set(mem.symbol)):
    for d in ("data_cache","/tmp/study/pitcache"):
        f=Path(d)/f"{s}_historical.csv"
        if f.exists():
            df=pd.read_csv(f,index_col=0,parse_dates=True); df.columns=[c.lower() for c in df.columns]; feed[s]=df.loc["2012-01-01":]; break
P=build_ohlcv_panels(feed)
members=membership_mask(P["close"].index,P["close"].columns,mem)
universe=members & liquidity_mask(P["close"],P["volume"])
nifty=pd.read_csv("data_cache/^NSEI_historical.csv",index_col=0,parse_dates=True); nifty.columns=[c.lower() for c in nifty.columns]
ncl=nifty["close"].reindex(P["close"].index).ffill()
reg={"stage2":market_regime(ncl,"stage2"),"sma200":market_regime(ncl,"sma200")}
print("symbols",len(feed),"regime on %:",{k:round(v.loc["2018":].mean()*100) for k,v in reg.items()},flush=True)
tmpl=trend_template(P["close"],P["high"],P["low"])
rs=rs_rating(P["close"],universe)
sig_c=sepa_signals(P,universe,70,True); sig_l=sepa_signals(P,universe,70,False)
print("signal-days since 2018: contraction",int(sig_c["signal"].loc["2018":].sum().sum()),"loose",int(sig_l["signal"].loc["2018":].sum().sum()),flush=True)
def stats(r,eq=None):
    eq=r["equity_curve"] if eq is None else eq; yr=eq.groupby(eq.index.year).last().pct_change().dropna()
    return dict(cagr=r["cagr_pct"],at=r["cagr_after_tax_pct"],mdd=r["max_drawdown_pct"],worst_yr=round(float(yr.min())*100,1) if len(yr) else None)
out=[]
def rec(start,name,r,extra=None):
    d=dict(start=start[:4],name=name,**stats(r)); 
    if extra: d.update({k:r[k] for k in extra})
    print(d,flush=True); out.append(d)
for start in ("2018-01-01","2021-01-01","2023-01-01"):
    ts=pd.Timestamp(start)
    n=ncl.loc[ts:]; yrs=(n.index[-1]-n.index[0]).days/365.25
    eqn=n/n.iloc[0]; rec(start,"Nifty50 price",dict(equity_curve=eqn,cagr_pct=round(((n.iloc[-1]/n.iloc[0])**(1/yrs)-1)*100,2),cagr_after_tax_pct=float('nan'),max_drawdown_pct=round(float((eqn/eqn.cummax()-1).min())*100,2)))
    for N in (10,20):
        rec(start,f"Rotation N={N}",rotation_backtest(feed,ts,top_n=N,capital=1e6,membership=mem))
        rec(start,f"Rotation N={N} + trend template",rotation_backtest(feed,ts,top_n=N,capital=1e6,membership=mem,eligible=tmpl))
        rec(start,f"Rotation N={N} + regime(stage2)",rotation_backtest(feed,ts,top_n=N,capital=1e6,membership=mem,regime=reg["stage2"]))
        rec(start,f"Rotation N={N} + template + regime",rotation_backtest(feed,ts,top_n=N,capital=1e6,membership=mem,eligible=tmpl,regime=reg["stage2"]))
    ex=["trades","win_rate_pct","avg_win_pct","avg_loss_pct","avg_invested_pct"]
    rec(start,"SEPA strict (primary)",sepa_backtest(P,sig_c,ts,reg["stage2"]),ex)
    rec(start,"SEPA loose (no contraction rule)",sepa_backtest(P,sig_l,ts,reg["stage2"]),ex)
    rec(start,"SEPA strict, no regime",sepa_backtest(P,sig_c,ts,None),ex)
    rec(start,"SEPA loose, no regime",sepa_backtest(P,sig_l,ts,None),ex)
    rec(start,"SEPA loose, 4 pos, risk 2.5%",sepa_backtest(P,sig_l,ts,reg["stage2"],risk_pct=0.025,max_positions=4),ex)
    rec(start,"SEPA loose, 10 pos, risk 1%",sepa_backtest(P,sig_l,ts,reg["stage2"],risk_pct=0.01,max_positions=10,max_position_pct=0.15),ex)
    rec(start,"SEPA loose, stop 10%",sepa_backtest(P,sig_l,ts,reg["stage2"],stop_pct=0.10),ex)
    rec(start,"SEPA loose, stop 5%",sepa_backtest(P,sig_l,ts,reg["stage2"],stop_pct=0.05),ex)
json.dump(out,open("/tmp/study/compare.json","w"),default=str)
