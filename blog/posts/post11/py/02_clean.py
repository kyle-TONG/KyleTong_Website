"""Build the monthly VAR data set.

    python blog/posts/post11/py/02_clean.py

Variables, in the order used for identification:
    ip      100 x log industrial production
    unrate  unemployment rate, percent
    cpi     100 x log CPI
    pcom    100 x log PPI for crude materials (commodity prices)
    ffr     effective federal funds rate, percent

Levels in 100 x logs, so a response of -0.5 means 0.5 percent lower. The
sample runs to December 2007: from December 2008 the funds rate sat at zero and
stopped measuring the stance of policy. Data start in January 1964 so that the
12 lags are available for the first estimation month, January 1965.
"""

from pathlib import Path

import numpy as np
import pandas as pd

POST = Path(__file__).resolve().parents[1]
RAW = POST / "data" / "raw"
DERIVED = POST / "data" / "derived"
DERIVED.mkdir(parents=True, exist_ok=True)

START, END = "1964-01-01", "2007-12-01"

frames = []
for sid in ["INDPRO", "UNRATE", "CPIAUCSL", "PPICRM", "FEDFUNDS"]:
    s = pd.read_csv(RAW / f"{sid}.csv", parse_dates=["observation_date"])
    frames.append(s.set_index("observation_date")[sid])
raw = pd.concat(frames, axis=1).loc[START:END]

d = pd.DataFrame({
    "ip": 100 * np.log(raw.INDPRO),
    "unrate": raw.UNRATE,
    "cpi": 100 * np.log(raw.CPIAUCSL),
    "pcom": 100 * np.log(raw.PPICRM),
    "ffr": raw.FEDFUNDS,
})
d.index.name = "date"

assert d.notna().all().all()
assert len(d) == 12 * (2007 - 1964 + 1)
assert (d.index.to_series().diff().dropna().dt.days.between(28, 31)).all()

d.to_csv(DERIVED / "var_data.csv")
print(d.describe().round(2).to_string())
print(f"\n{len(d)} months, {d.index[0]:%Y-%m} to {d.index[-1]:%Y-%m}")
