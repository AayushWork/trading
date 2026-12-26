import sys, warnings; warnings.filterwarnings("ignore"); sys.path.insert(0,".")
exec(open("scripts/research/compare.py").read().split("def stats")[0])
CAP=6.5e5
def run(start,L,exit_kind,rg):
    kw=dict(trail_pct=0.25,trend_exit=False,breakeven_gain=9) if exit_kind=="trail25" else {}
    r=sepa_backtest(P,sig_c,pd.Timestamp(start),reg["stage2"] if rg else None,capital=CAP,risk_pct=0.0125*L,max_position_pct=0.25*L,leverage=L,**kw)
    eq=r["equity_curve"]
    if start=="2014-01-01": eq=eq.loc[:"2018-01-01"]
    yrs=(eq.index[-1]-eq.index[0]).days/365.25
    cagr=((eq.iloc[-1]/CAP)**(1/yrs)-1)*100 if eq.iloc[-1]>0 else -100
    mdd=float((eq/eq.cummax()-1).min())*100
    return f"CAGR {cagr:6.1f}  MDD {mdd:6.1f}  lowest Rs {eq.min()/1e5:5.1f} lakh  peak invested {r['avg_invested_pct']:.0f}% avg"
for exit_kind in ("trail25","default"):
    for rg in (True,False):
        print(f"\n=== exits: {exit_kind}, regime filter: {rg}")
        for start in ("2014-01-01","2018-01-01","2021-01-01","2023-01-01"):
            for L in (1,1.5,2,3):
                print(f"  from {start[:4]} {L}x: "+run(start,L,exit_kind,rg),flush=True)
