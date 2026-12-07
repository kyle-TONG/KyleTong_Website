"""Turn the raw Chicago listings into a modeling table.

    python blog/posts/post10/py/02_clean.py

The task is a pricing tool: given what a host knows about a listing, predict a
sensible nightly price. Columns that are the price in another form
(price_quote_*), are built from it (estimated_revenue_l365d) or respond to it
(occupancy, availability, number of reviews) are not used as main features.
Review count is kept in the table only for the diagnostic model in
03_models.py.

The listed price is a quote for a specific stay: Inside Airbnb's `price` equals
`price_quote_price_per_night`, for check-in dates that vary across listings.
Whether that stay starts on a Friday or Saturday is kept as a feature.

Missing values are left in place; 03_models.py imputes them inside each model
pipeline, using training data only.
"""

import json
import re
from pathlib import Path

import numpy as np
import pandas as pd

POST = Path(__file__).resolve().parents[1]
RAW = POST / "data" / "raw"
DERIVED = POST / "data" / "derived"
DERIVED.mkdir(parents=True, exist_ok=True)

raw = pd.read_csv(RAW / "chicago_listings_2026-09-19.csv.gz", low_memory=False)
LOOP = (41.8786, -87.6251)   # State and Madison, the origin of Chicago's street grid

steps = {"listings in snapshot": len(raw)}

d = raw.copy()
d["price"] = pd.to_numeric(d["price"].astype(str).str.replace(r"[$,]", "", regex=True),
                           errors="coerce")
d = d[d["price"].notna()]
steps["with a listed price"] = len(d)

# Short-term rentals only: Chicago treats stays of 31 nights or more as leases.
d = d[d["minimum_nights"] <= 30]
steps["minimum stay of 30 nights or less"] = len(d)

# Prices below $20 or above $2,000 a night are almost all placeholders.
d = d[d["price"].between(20, 2000)]
steps["price between $20 and $2,000"] = len(d)

# Hotel rooms and shared rooms are rare and priced on different logic.
d = d[d["room_type"].isin(["Entire home/apt", "Private room"])]
steps["entire homes and private rooms"] = len(d)


def parse_baths(text):
    if pd.isna(text):
        return np.nan
    t = str(text).lower()
    if "half" in t and not re.search(r"\d", t):
        return 0.5
    m = re.search(r"(\d+(\.\d+)?)", t)
    return float(m.group(1)) if m else np.nan


def haversine_km(lat, lon, lat0, lon0):
    lat, lon, lat0, lon0 = map(np.radians, (lat, lon, lat0, lon0))
    a = (np.sin((lat - lat0) / 2) ** 2
         + np.cos(lat) * np.cos(lat0) * np.sin((lon - lon0) / 2) ** 2)
    return 6371 * 2 * np.arcsin(np.sqrt(a))


AMENITIES = {
    "wifi": "wifi", "kitchen": "kitchen", "washer": "washer",
    "air_conditioning": "air conditioning", "free_parking": "free parking",
    "pool": "pool", "gym": "gym", "hot_tub": "hot tub",
    "self_checkin": "self check-in", "workspace": "dedicated workspace",
    "pets_allowed": "pets allowed", "patio_balcony": "patio or balcony",
}

amen = d["amenities"].fillna("[]").map(lambda s: [a.lower() for a in json.loads(s)])

top_types = d["property_type"].value_counts().index[:8]

features = pd.DataFrame({
    "id": d["id"].values,
    "host_id": d["host_id"].values,
    "price": d["price"].values,
    "log_price": np.log(d["price"].values),
    "neighbourhood": d["neighbourhood_cleansed"].values,
    "room_type": d["room_type"].values,
    "property_type": np.where(d["property_type"].isin(top_types),
                              d["property_type"], "Other").tolist(),
    "accommodates": d["accommodates"].values,
    "bedrooms": d["bedrooms"].values,
    "beds": d["beds"].values,
    "bathrooms": d["bathrooms_text"].map(parse_baths).values,
    "shared_bath": d["bathrooms_text"].fillna("").str.contains("shared", case=False).astype(int).values,
    "km_to_loop": haversine_km(d["latitude"], d["longitude"], *LOOP).values,
    "latitude": d["latitude"].values,
    "longitude": d["longitude"].values,
    "n_amenities": amen.map(len).values,
    "minimum_nights": d["minimum_nights"].values,
    "superhost": (d["host_is_superhost"] == "t").astype(int).values,
    "host_listings": d["host_listings_count"].values,
    # host_since is empty in this snapshot; Inside Airbnb's own tenure field is not.
    "host_years": d["hosts_time_as_host_years"].values,
    "n_reviews": d["number_of_reviews"].values,
    "rating": d["review_scores_rating"].values,
    "has_rating": d["review_scores_rating"].notna().astype(int).values,
    "weekend_quote": pd.to_datetime(d["price_quote_checkin_date"]).dt.dayofweek
                       .isin([4, 5]).astype(int).values,
})
for name, phrase in AMENITIES.items():
    features[name] = amen.map(lambda a, p=phrase: int(any(p in x for x in a))).values

assert features["id"].is_unique
assert (d["price"].values == pd.to_numeric(d["price_quote_price_per_night"])).all()
missing = features.isna().sum()
assert set(missing[missing > 0].index) <= {"bedrooms", "beds", "bathrooms", "rating"}

features.to_csv(DERIVED / "listings_model.csv", index=False)
pd.Series(steps, name="listings").rename_axis("step").reset_index() \
  .to_csv(DERIVED / "sample_steps.csv", index=False)

print(pd.Series(steps).to_string())
print("\nmissing values left for the model pipelines:", missing[missing > 0].to_dict())
print(f"\n{len(features):,} listings, {features['host_id'].nunique():,} hosts, "
      f"median price ${features['price'].median():.0f}")
