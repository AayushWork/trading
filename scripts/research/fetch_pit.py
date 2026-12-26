import sys, warnings, pandas as pd
from datetime import datetime
from pathlib import Path
warnings.filterwarnings("ignore"); sys.path.insert(0,".")
from src.data.historical import HistoricalDataManager
m=pd.read_csv("/tmp/study/membership.csv"); syms=sorted(set(m[m.index_name=="Nifty 500"].symbol))
have={f.name.split("_historical")[0] for f in Path("data_cache").glob("*_historical.csv")}
need=[s for s in syms if s not in have]
dm=HistoricalDataManager(cache_dir=Path("/tmp/study/pitcache"))
done=0
res=dm.get_multi_decade_batch(need, datetime(2012,1,1), datetime.now(), max_workers=6)
ok=[s for s,d in res.items() if not d.empty]
print("requested",len(need),"got data",len(ok))
