# Post 10: Pricing a Chicago Airbnb

Source for [Pricing a Chicago Airbnb](index.qmd), published 6 December 2026. Predicts the
nightly price of Chicago Airbnb listings with LASSO, a random forest and XGBoost, compares
them with the comparable-listing rule of thumb on held-out hosts, and uses SHAP values to
see what the best model learned.

## Files

```
post10/
├── index.qmd                         the post (Python, Jupyter kernel anaconda3); reads data/derived/
├── py/
│   ├── 01_acquire.py                 download the Inside Airbnb snapshot
│   ├── 02_clean.py                   filters and features
│   └── 03_models.py                  split, tuning, test evaluation, bootstrap, robustness, SHAP
├── data/
│   ├── raw/                          listings snapshot, metadata
│   └── derived/                      modeling table and every number in the post
└── README.md
```

Inside Airbnb data are CC BY 4.0, so the raw snapshot is committed with attribution.

## Reproducing

From the project root:

```bash
python blog/posts/post10/py/01_acquire.py
python blog/posts/post10/py/02_clean.py
python blog/posts/post10/py/03_models.py
quarto render blog/posts/post10/index.qmd
```

`03_models.py` takes about five minutes. Needs `pandas`, `numpy`, `scikit-learn` and
`xgboost`. Like posts 6 and 7, the post asks for the Jupyter kernel `anaconda3`. Render this
post on its own, not the whole project.

## Data

Inside Airbnb, Chicago, snapshot of 19 September 2026 (8,695 listings). Philadelphia is no
longer in Inside Airbnb's catalogue. Filters, in order, with counts in
`data/derived/sample_steps.csv`: listed price present; minimum stay of 30 nights or less
(Chicago treats longer stays as leases); price from $20 to $2,000; entire homes and private
rooms only. 5,295 listings from 2,581 hosts remain.

Target: log nightly price. Inside Airbnb's `price` equals `price_quote_price_per_night`, a
quote for a specific stay whose check-in date varies by listing. Controlling for room type,
size and community area, quotes for stays starting Friday or Saturday are about a third
higher, so `weekend_quote` is a feature.

Features: what a host knows when pricing. Community area, room type, property type (top
eight, rest grouped), guests, bedrooms, beds, bathrooms and whether shared (parsed from the
bathroom text, since the numeric column is empty), latitude, longitude, distance to State and
Madison, number of amenities and twelve amenity flags, minimum nights, weekend quote,
superhost status, the host's listing count and years as a host, and the rating with an
indicator for having one.

Excluded on purpose, because each is the price in another form or a consequence of it:
`price_quote_*`, `estimated_revenue_l365d`, occupancy, availability, the date of the first
available stay, and the number of reviews, which counts past bookings. `instant_bookable`
and `host_since` are empty in this snapshot.

## Workflow

- Split: 20 percent of hosts held out as the test set (`GroupShuffleSplit`). About a third of
  listings belong to hosts with ten or more, and 30 percent share host, room type, size and
  community area with another listing.
- Missing values (85 beds, 190 ratings, 1 bedroom count) are imputed with medians inside each
  model pipeline, so the imputation sees training data only.
- Benchmark: median price of training listings of the same room type in the same community
  area, falling back to the room-type median when a cell has fewer than five listings.
- Tuning, by 5-fold `GroupKFold` cross-validation on training hosts only:
  - LASSO: 13 penalties from 1e-4 to 0.1; skewed counts log-transformed, numeric features
    standardized, categories one-hot encoded. Selected 5.6e-4.
  - Random forest, 500 trees: features per split 0.1, 0.2, 0.4, 0.7; minimum leaf 1, 3,
    10. Selected 0.2 and 1.
  - XGBoost: depth 2, 3, 4, 6; learning rate 0.01, 0.03, 0.1, 0.3; minimum child weight 1,
    5, 10; subsample and column sample 0.8. For each combination the number of trees is the
    minimum of the fold-averaged validation error curve. Selected depth 4, learning rate
    0.1, minimum child weight 5, 109 trees; the top five settings are within 0.002 RMSE of
    each other, and none hits the tree cap.
- Test: each tuned model scored once on the held-out hosts. Measures: median absolute
  percentage error, share within 20 percent, mean absolute error in dollars, RMSE and R² on
  log price.
- Uncertainty: 2,000 bootstrap resamples of test hosts, for differences in both RMSE and
  median percentage error.
- Robustness: ten further host splits, refitting every model with the hyperparameters chosen
  above. Reusing them means the tuning saw some of those splits' test hosts, so this checks
  the stability of the ranking rather than giving fresh error estimates.
- Diagnostic: XGBoost with review count added, same settings, number of trees re-read from
  its own validation curve.
- Interpretation: TreeSHAP values from `xgboost` itself (`pred_contribs=True`), one-hot
  columns summed back to their variable, then summed within feature groups per listing
  before averaging.

The installed xgboost (2.0.3) predates scikit-learn 1.6's estimator tags and fails inside
`Pipeline` and `GridSearchCV`; with default settings `GridSearchCV` records the failures as
missing scores instead of stopping. XGBoost is therefore tuned with a hand-written loop over
the same `GroupKFold` folds, and the other searches use `error_score="raise"`.

## Results

| Model | Median % error | Within 20% | R² (log) | Avg. median % error, 10 other splits |
|---|---|---|---|---|
| Comparable-listing median | 34.8% | 32% | 0.36 | 32.4% |
| LASSO | 23.3% | 44% | 0.67 | 23.6% |
| Random forest | 22.4% | 45% | 0.69 | 22.5% |
| XGBoost | 21.1% | 48% | 0.70 | 21.8% |
| XGBoost with review count (diagnostic) | 20.0% | 50% | 0.73 | |

On the main test split, XGBoost beats LASSO in both bootstrap measures (95 percent intervals
exclude zero); its gap to the random forest is not significant. Across the ten further splits
XGBoost has the lowest RMSE eight times and the random forest twice.

## Limitations

Listed asking prices, not prices guests paid. One snapshot, so the only date information is
whether the quoted stay starts on a weekend. Photos, decor and listing quality are not in the
data. SHAP values describe the model's associations, not causal effects.
