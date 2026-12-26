import sys, warnings; warnings.filterwarnings("ignore"); sys.path.insert(0,".")
exec(open("scripts/research/compare.py").read().split("def stats")[0])
DP=15.93  # Zerodha DP charge per scrip per sell day incl. GST (approx)
def report(tag,r,cap=1e5):
    t=pd.DataFrame(r["trade_log"]); yrs=r["years"]
    if t.empty: print(tag,"no trades"); return
    ent=t.entry_date; ex=t.exit_date
    orders=pd.concat([ent,ex]).dt.to_period("W").value_counts()
    mon=pd.concat([ent,ex]).dt.to_period("M").value_counts()
    dp=len(t)*DP/yrs/cap*100
    print(f"{tag:42s} CAGR {r['cagr_pct']:6.1f} AT {r['cagr_after_tax_pct']:6.1f} MDD {r['max_drawdown_pct']:6.1f} | trades/yr {len(t)/yrs:5.0f} (orders/yr {2*len(t)/yrs:4.0f}) avg hold {t.days.mean():4.0f}d | busiest week {orders.max()} orders, median active week {int(orders.median())}, weeks with orders {len(orders)/(yrs*52)*100:3.0f}% | DP fees ~{dp:.1f}%/yr of 1L",flush=True)
for start in ("2018-01-01","2021-01-01","2023-01-01"):
    ts=pd.Timestamp(start); print("--- start",start[:4])
    report("SEPA pre-declared exits, regime",sepa_backtest(P,sig_c,ts,reg["stage2"],capital=1e5))
    report("SEPA trail25 (post-hoc), regime",sepa_backtest(P,sig_c,ts,reg["stage2"],capital=1e5,trail_pct=0.25,trend_exit=False,breakeven_gain=9))
    report("SEPA trail25 (post-hoc), no regime",sepa_backtest(P,sig_c,ts,None,capital=1e5,trail_pct=0.25,trend_exit=False,breakeven_gain=9))
    for N in (10,20):
        r=rotation_backtest(feed,ts,top_n=N,capital=1e5,membership=mem); yrs=r["years"]
        print(f"{'Rotation N=%d (1 lakh)'%N:42s} CAGR {r['cagr_pct']:6.1f} AT {r['cagr_after_tax_pct']:6.1f} MDD {r['max_drawdown_pct']:6.1f} | orders/yr {r['trades']/yrs:4.0f} (about {r['trades']/yrs/12:.0f}/month, all on one day a month) | DP fees ~{(r['trades']/yrs/2)*DP/1e5*100:.1f}%/yr of 1L")
