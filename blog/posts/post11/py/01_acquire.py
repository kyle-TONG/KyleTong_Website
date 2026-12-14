"""Download the five monthly US series used in the VAR from FRED.

    python blog/posts/post11/py/01_acquire.py

FRED's graph CSV endpoint needs no API key. All five series are published by
US government agencies (Federal Reserve Board, BLS) and are in the public
domain. Files are cached: delete data/raw/ to download them again.
"""

import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

POST = Path(__file__).resolve().parents[1]
RAW = POST / "data" / "raw"
RAW.mkdir(parents=True, exist_ok=True)

SERIES = {
    "INDPRO": ("Industrial production index, 2017=100, seasonally adjusted", "Federal Reserve Board"),
    "UNRATE": ("Civilian unemployment rate, percent, seasonally adjusted", "BLS"),
    "CPIAUCSL": ("CPI for all urban consumers, all items, seasonally adjusted", "BLS"),
    "PPICRM": ("PPI, crude materials for further processing, seasonally adjusted", "BLS"),
    "FEDFUNDS": ("Effective federal funds rate, percent, monthly average", "Federal Reserve Board"),
}

rows = []
for sid, (label, agency) in SERIES.items():
    file = RAW / f"{sid}.csv"
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}"
    if not file.exists():
        print(f"fetching {sid}")
        # A browser-style User-Agent stalls on FRED; urllib's default works.
        with urllib.request.urlopen(url, timeout=120) as resp:
            file.write_bytes(resp.read())
    else:
        print(f"cached   {sid}")
    s = pd.read_csv(file)
    assert list(s.columns) == ["observation_date", sid]
    rows.append({
        "series": sid, "description": label, "agency": agency, "url": url,
        "first": s.observation_date.iloc[0], "last": s.observation_date.iloc[-1],
        "accessed_at": datetime.fromtimestamp(file.stat().st_mtime, timezone.utc)
                               .strftime("%Y-%m-%d %H:%M:%S UTC"),
    })

meta = pd.DataFrame(rows)
meta.to_csv(RAW / "metadata.csv", index=False)
print(meta[["series", "first", "last"]].to_string(index=False))
