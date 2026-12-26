import sys, warnings; warnings.filterwarnings("ignore"); sys.path.insert(0,".")
exec(open("scripts/research/compare.py").read().split("def stats")[0])
X=lambda r,k: r[k]
def line(tag,r):
    eq=r["equity_curve"]; yr=eq.groupby(eq.index.year).last().pct_change().dropna()
    print(f"{tag:55s} CAGR {r['cagr_pct']:6.1f} AT {r.get('cagr_after_tax_pct',float('nan')):6.1f} MDD {r['max_drawdown_pct']:6.1f} worstYr {float(yr.min())*100:6.1f} trades {r.get('trades','')} win% {r.get('win_rate_pct','')} avgW {r.get('avg_win_pct','')} inv% {r.get('avg_invested_pct','')}",flush=True)
print("== Grid: strict, regime stage2, exit = trailing stop only (no 50dma, no BE)")
for start in ("2018-01-01","2021-01-01","2023-01-01"):
    for stop in (0.07,0.10):
        for tr in (0.20,0.25,0.30,0.35):
            line(f"{start[:4]} stop{int(stop*100)}% trail{int(tr*100)}%",sepa_backtest(P,sig_c,pd.Timestamp(start),reg["stage2"],stop_pct=stop,trail_pct=tr,trend_exit=False,breakeven_gain=9))
print("\n== OUT-OF-SAMPLE 2014-2017 (never used in design; PIT coverage ~80-87% so more survivor bias)")
ts=pd.Timestamp("2014-01-01"); te=pd.Timestamp("2018-01-01")
def cut(r):
    eq=r["equity_curve"].loc[:te]; r=dict(r); r["equity_curve"]=eq; yrs=(eq.index[-1]-eq.index[0]).days/365.25
    r["cagr_pct"]=round(((eq.iloc[-1]/eq.iloc[0])**(1/yrs)-1)*100,2); r["max_drawdown_pct"]=round(float((eq/eq.cummax()-1).min())*100,2); return r
n=ncl.loc[ts:te]; eqn=n/n.iloc[0]
line("Nifty50 price 2014-2017",dict(equity_curve=eqn,cagr_pct=round(((n.iloc[-1]/n.iloc[0])**(1/((n.index[-1]-n.index[0]).days/365.25))-1)*100,2),max_drawdown_pct=round(float((eqn/eqn.cummax()-1).min())*100,2)))
for N in (10,20): line(f"Rotation N={N} 2014-2017",cut(rotation_backtest(feed,ts,top_n=N,capital=1e6,membership=mem)))
for rg_name,rg in (("regime",reg["stage2"]),("noregime",None)):
    line(f"SEPA strict trail25 {rg_name} 2014-2017",cut(sepa_backtest(P,sig_c,ts,rg,trail_pct=0.25,trend_exit=False,breakeven_gain=9)))
    line(f"SEPA strict default-exit {rg_name} 2014-2017",cut(sepa_backtest(P,sig_c,ts,rg)))
print("\n== Profit concentration (strict, regime, trail25)")
for start in ("2018-01-01","2021-01-01"):
    r=sepa_backtest(P,sig_c,pd.Timestamp(start),reg["stage2"],trail_pct=0.25,trend_exit=False,breakeven_gain=9)
    t=pd.DataFrame(r["trade_log"]).sort_values("ret",ascending=False)
    pos=t[t.ret>0].ret.sum()
    print(start[:4],"trades",len(t),"top5 share of gross winning returns %.0f%%"%(100*t.head(5).ret.sum()/pos),"| top5:",[(a,round(b*100)) for a,b in zip(t.head(5).symbol,t.head(5).ret)],"| CAGR without top 3 trades: n/a (see median):","median trade ret %.1f%%"%(t.ret.median()*100))
