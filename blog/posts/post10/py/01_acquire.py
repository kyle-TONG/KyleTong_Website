"""Download the Inside Airbnb listings snapshot for Chicago.

    python blog/posts/post10/py/01_acquire.py

Inside Airbnb publishes quarterly snapshots of public Airbnb listings under
CC BY 4.0. Philadelphia is no longer in its catalogue; Chicago has the most
usable short-term listings of the mid-sized US cities it covers. The snapshot
date is fixed so the post is reproducible.
"""

import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

POST = Path(__file__).resolve().parents[1]
RAW = POST / "data" / "raw"
RAW.mkdir(parents=True, exist_ok=True)

SNAPSHOT = "2026-09-19"
URL = (f"https://data.insideairbnb.com/united-states/il/chicago/{SNAPSHOT}"
       "/data/listings.csv.gz")
FILE = RAW / f"chicago_listings_{SNAPSHOT}.csv.gz"

if not FILE.exists():
    print(f"fetching {URL}")
    req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=180) as resp:
        FILE.write_bytes(resp.read())
else:
    print(f"cached   {FILE.name}")

listings = pd.read_csv(FILE, low_memory=False)
assert {"id", "price", "room_type", "latitude", "host_id"} <= set(listings.columns)
assert len(listings) > 5000

pd.DataFrame([{
    "source": "Inside Airbnb, Chicago listings",
    "url": URL,
    "snapshot": SNAPSHOT,
    "license": "CC BY 4.0",
    "rows": len(listings),
    "accessed_at": datetime.fromtimestamp(FILE.stat().st_mtime, timezone.utc)
                           .strftime("%Y-%m-%d %H:%M:%S UTC"),
}]).to_csv(RAW / "metadata.csv", index=False)

print(f"{len(listings):,} listings, {listings.shape[1]} columns")
