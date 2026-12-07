"""Fit, tune and evaluate the pricing models, then explain the chosen one.

    python blog/posts/post10/py/03_models.py

Hosts with many near-identical listings are common, so every split is by host:
the test set and each cross-validation fold contain hosts the model has never
seen. Hyperparameters are tuned by 5-fold grouped cross-validation on the
training hosts only; the test set is used once, at the end. Missing values are
imputed inside each pipeline, so imputation also sees training data only.

Review count is left out of the main models because, like occupancy, it is a
consequence of the price. A diagnostic XGBoost model that includes it shows
what would happen if it were used.
"""

from itertools import product
from pathlib import Path

import numpy as np
import pandas as pd
import xgboost as xgb
from sklearn.base import clone
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Lasso
from sklearn.model_selection import GridSearchCV, GroupKFold, GroupShuffleSplit
from sklearn.pipeline import Pipeline, make_pipeline
from sklearn.preprocessing import FunctionTransformer, OneHotEncoder, StandardScaler

POST = Path(__file__).resolve().parents[1]
DERIVED = POST / "data" / "derived"
SEED = 6400

data = pd.read_csv(DERIVED / "listings_model.csv")

CATEGORICAL = ["neighbourhood", "room_type", "property_type"]
SKEWED = ["host_listings", "minimum_nights", "km_to_loop"]
NUMERIC = ["accommodates", "bedrooms", "beds", "bathrooms", "shared_bath",
           "latitude", "longitude", "n_amenities", "superhost", "host_years",
           "rating", "has_rating", "weekend_quote", "wifi", "kitchen", "washer",
           "air_conditioning", "free_parking", "pool", "gym", "hot_tub",
           "self_checkin", "workspace", "pets_allowed", "patio_balcony"]
FEATURES = CATEGORICAL + SKEWED + NUMERIC
FEATURES_REVIEWS = FEATURES + ["n_reviews"]          # diagnostic only

y, groups = data["log_price"], data["host_id"]
cv = GroupKFold(n_splits=5)


def onehot():
    return OneHotEncoder(handle_unknown="ignore", sparse_output=False)


def linear_prep():
    return ColumnTransformer([
        ("cat", onehot(), CATEGORICAL),
        ("skew", make_pipeline(SimpleImputer(strategy="median"),
                               FunctionTransformer(np.log1p), StandardScaler()), SKEWED),
        ("num", make_pipeline(SimpleImputer(strategy="median"), StandardScaler()), NUMERIC),
    ])


def tree_prep(numeric):
    return ColumnTransformer([("cat", onehot(), CATEGORICAL),
                              ("num", SimpleImputer(strategy="median"), numeric)])


# Benchmark: median price of comparable listings ------------------------------------
# What a host does without a model: look up similar listings nearby.
def fit_benchmark(train):
    cell = train.groupby(["neighbourhood", "room_type"])["price"].agg(["median", "size"])
    by_room = train.groupby("room_type")["price"].median()

    def predict(df):
        med = [cell.loc[k, "median"] if k in cell.index and cell.loc[k, "size"] >= 5
               else by_room[k[1]] for k in zip(df["neighbourhood"], df["room_type"])]
        return np.log(np.array(med, dtype=float))
    return predict


# XGBoost ----------------------------------------------------------------------------
# The installed xgboost (2.0.3) predates scikit-learn 1.6's estimator tags and
# fails inside Pipeline and GridSearchCV (which, by default, records the
# failures as missing scores rather than stopping). Tuning is therefore done by
# hand on the same GroupKFold folds. For each depth, learning rate and minimum
# child weight, the number of trees is read off the cross-validated error curve.
BOOST_BASE = dict(subsample=0.8, colsample_bytree=0.8, random_state=SEED, n_jobs=8,
                  eval_metric="rmse")
BOOST_GRID = {"max_depth": [2, 3, 4, 6], "learning_rate": [0.01, 0.03, 0.1, 0.3],
              "min_child_weight": [1, 5, 10]}
MAX_TREES = {0.01: 5000, 0.03: 2000, 0.1: 700, 0.3: 300}


class BoostModel:
    def __init__(self, numeric, **params):
        self.numeric, self.params = numeric, params

    def fit(self, X, y):
        self.prep = tree_prep(self.numeric).fit(X)
        self.model = xgb.XGBRegressor(**BOOST_BASE, **self.params)
        self.model.fit(self.prep.transform(X), y)
        return self

    def predict(self, X):
        return self.model.predict(self.prep.transform(X))


def boost_cv(X, y, g, numeric, grid):
    folds = []
    for tr, va in cv.split(X, y, g):
        prep = tree_prep(numeric).fit(X.iloc[tr])
        folds.append((prep.transform(X.iloc[tr]), y.iloc[tr].values,
                      prep.transform(X.iloc[va]), y.iloc[va].values))
    rows = []
    for depth, lr, mcw in product(grid["max_depth"], grid["learning_rate"],
                                  grid["min_child_weight"]):
        curves = []
        for Xa, ya, Xb, yb in folds:
            m = xgb.XGBRegressor(**BOOST_BASE, max_depth=depth, learning_rate=lr,
                                 min_child_weight=mcw, n_estimators=MAX_TREES[lr])
            m.fit(Xa, ya, eval_set=[(Xb, yb)], verbose=False)
            curves.append(m.evals_result()["validation_0"]["rmse"])
        curve = np.mean(curves, axis=0)
        n = int(np.argmin(curve)) + 1
        rows.append({"max_depth": depth, "learning_rate": lr, "min_child_weight": mcw,
                     "n_estimators": n, "cv_rmse": curve[n - 1],
                     "at_tree_cap": n == MAX_TREES[lr]})
    return pd.DataFrame(rows).sort_values("cv_rmse").reset_index(drop=True)


# Train/test split by host ----------------------------------------------------------------
split = GroupShuffleSplit(n_splits=1, test_size=0.2, random_state=SEED)
train_idx, test_idx = next(split.split(data, y, groups))
tr, te = data.iloc[train_idx], data.iloc[test_idx]
y_tr, y_te = y.iloc[train_idx], y.iloc[test_idx]
g_tr, g_te = groups.iloc[train_idx], groups.iloc[test_idx]
assert not set(g_tr) & set(g_te)

# Tuning on training hosts only ------------------------------------------------------------
searches = {}
for name, pipe, grid in [
        ("LASSO", Pipeline([("prep", linear_prep()), ("model", Lasso(max_iter=50000))]),
         {"model__alpha": np.logspace(-4, -1, 13)}),
        ("random forest", Pipeline([("prep", tree_prep(SKEWED + NUMERIC)),
                                    ("model", RandomForestRegressor(n_estimators=500,
                                                                    random_state=SEED, n_jobs=-1))]),
         {"model__max_features": [0.1, 0.2, 0.4, 0.7], "model__min_samples_leaf": [1, 3, 10]})]:
    s = GridSearchCV(pipe, grid, cv=cv, scoring="neg_root_mean_squared_error",
                     n_jobs=1, error_score="raise").fit(tr[FEATURES], y_tr, groups=g_tr)
    searches[name] = s
    print(f"{name:14s} CV RMSE {-s.best_score_:.4f}  best {s.best_params_}")

boost_tuning = boost_cv(tr[FEATURES], y_tr, g_tr, SKEWED + NUMERIC, BOOST_GRID)
best = boost_tuning.iloc[0]
boost_params = {k: (int(best[k]) if k in ("max_depth", "n_estimators") else float(best[k]))
                for k in ["max_depth", "learning_rate", "min_child_weight", "n_estimators"]}
print(f"{'XGBoost':14s} CV RMSE {best.cv_rmse:.4f}  best {boost_params}")

# Diagnostic model: the same tuned XGBoost settings plus review count; only the
# number of trees is re-read from its own cross-validated curve.
rev_tuning = boost_cv(tr[FEATURES_REVIEWS], y_tr, g_tr, SKEWED + NUMERIC + ["n_reviews"],
                      {k: [boost_params[k]] for k in ["max_depth", "learning_rate",
                                                      "min_child_weight"]})
rev_params = {**boost_params, "n_estimators": int(rev_tuning.n_estimators[0])}

models = {
    "LASSO": searches["LASSO"].best_estimator_,
    "random forest": searches["random forest"].best_estimator_,
    "XGBoost": BoostModel(SKEWED + NUMERIC, **boost_params).fit(tr[FEATURES], y_tr),
}
review_model = BoostModel(SKEWED + NUMERIC + ["n_reviews"], **rev_params) \
    .fit(tr[FEATURES_REVIEWS], y_tr)

# Test-set evaluation, once ----------------------------------------------------------------
BENCH = "benchmark: comparable median"
REVIEWS = "XGBoost with review count"
preds = {BENCH: fit_benchmark(tr)(te)}
preds.update({name: m.predict(te[FEATURES]) for name, m in models.items()})
preds[REVIEWS] = review_model.predict(te[FEATURES_REVIEWS])


def ape(y_log, p_log):
    return np.abs(np.exp(p_log) - np.exp(y_log)) / np.exp(y_log)


def metrics(y_log, p_log):
    a = ape(y_log, p_log)
    return {"rmse_log": np.sqrt(np.mean((y_log - p_log) ** 2)),
            "r2_log": 1 - np.sum((y_log - p_log) ** 2) / np.sum((y_log - y_log.mean()) ** 2),
            "mae_dollars": np.mean(np.abs(np.exp(p_log) - np.exp(y_log))),
            "median_ape": np.median(a),
            "within_20pct": np.mean(a <= 0.2)}


cv_rmse = {"LASSO": -searches["LASSO"].best_score_,
           "random forest": -searches["random forest"].best_score_,
           "XGBoost": best.cv_rmse, REVIEWS: rev_tuning.cv_rmse[0]}
test_metrics = pd.DataFrame([{"model": m, **metrics(y_te.values, p), "cv_rmse_log": cv_rmse.get(m)}
                             for m, p in preds.items()])

# Host-clustered bootstrap of the test set, for both RMSE and median % error -------------
rng = np.random.default_rng(SEED)
hosts = g_te.unique()
rows_of = {h: np.where(g_te.values == h)[0] for h in hosts}
pairs = [("XGBoost", "random forest"), ("XGBoost", "LASSO"), ("random forest", "LASSO"),
         ("LASSO", BENCH), (REVIEWS, "XGBoost")]
yv = y_te.values
draws = []
for _ in range(2000):
    idx = np.concatenate([rows_of[h] for h in rng.choice(hosts, len(hosts))])
    rmse = {m: np.sqrt(np.mean((yv[idx] - p[idx]) ** 2)) for m, p in preds.items()}
    mdape = {m: np.median(ape(yv[idx], p[idx])) for m, p in preds.items()}
    draws.append({**{("rmse", a, b): rmse[a] - rmse[b] for a, b in pairs},
                  **{("median_ape", a, b): mdape[a] - mdape[b] for a, b in pairs}})
draws = pd.DataFrame(draws)
point = {m: metrics(yv, p) for m, p in preds.items()}
boot_summary = pd.DataFrame([
    {"metric": met, "comparison": f"{a} minus {b}",
     "diff": point[a]["rmse_log" if met == "rmse" else "median_ape"]
             - point[b]["rmse_log" if met == "rmse" else "median_ape"],
     "lo": draws[(met, a, b)].quantile(0.025), "hi": draws[(met, a, b)].quantile(0.975)}
    for met in ["rmse", "median_ape"] for a, b in pairs])

# Robustness: ten other host splits, with the hyperparameters tuned above -----------------
robust = []
for seed in range(1, 11):
    a_idx, b_idx = next(GroupShuffleSplit(n_splits=1, test_size=0.2, random_state=seed)
                        .split(data, y, groups))
    A, B = data.iloc[a_idx], data.iloc[b_idx]
    p = {BENCH: fit_benchmark(A)(B)}
    for name in ["LASSO", "random forest"]:
        p[name] = clone(models[name]).fit(A[FEATURES], A["log_price"]).predict(B[FEATURES])
    p["XGBoost"] = BoostModel(SKEWED + NUMERIC, **boost_params) \
        .fit(A[FEATURES], A["log_price"]).predict(B[FEATURES])
    for name, pr in p.items():
        robust.append({"split": seed, "model": name, **metrics(B["log_price"].values, pr)})
robust = pd.DataFrame(robust)

# SHAP values for the main XGBoost model, from xgboost's own TreeSHAP ----------------------
def shap_values(model, X):
    Xt = model.prep.transform(X)
    names = list(model.prep.get_feature_names_out())
    contrib = model.model.get_booster().predict(xgb.DMatrix(Xt, feature_names=names),
                                                pred_contribs=True)
    assert np.allclose(contrib.sum(axis=1), model.predict(X), atol=1e-3)
    sv = pd.DataFrame(contrib[:, :-1], columns=names)   # last column is the bias term

    def original(col):
        for c in CATEGORICAL:
            if col.startswith(f"cat__{c}_"):
                return c
        return col.split("__", 1)[1]
    return sv.T.groupby(original).sum().T              # one-hot columns summed back


shap = shap_values(models["XGBoost"], te[FEATURES])
importance = (shap.abs().mean().sort_values(ascending=False)
              .rename("mean_abs_shap").rename_axis("feature").reset_index())

# Grouped importance: sum each listing's SHAP values within a group first, so that
# location, spread over four correlated variables, is measured as a whole.
GROUPS = {
    "size": ["accommodates", "bedrooms", "beds", "bathrooms", "shared_bath"],
    "location": ["latitude", "longitude", "km_to_loop", "neighbourhood"],
    "room and property type": ["room_type", "property_type"],
    "rating and superhost": ["rating", "has_rating", "superhost"],
    "amenities": ["n_amenities", "wifi", "kitchen", "washer", "air_conditioning",
                  "free_parking", "pool", "gym", "hot_tub", "self_checkin",
                  "workspace", "pets_allowed", "patio_balcony"],
    "host and booking terms": ["host_listings", "host_years", "minimum_nights",
                               "weekend_quote"],
}
assert sorted(sum(GROUPS.values(), [])) == sorted(shap.columns)
group_importance = pd.DataFrame({
    "group": list(GROUPS),
    "mean_abs_shap": [shap[c].sum(axis=1).abs().mean() for c in GROUPS.values()],
}).sort_values("mean_abs_shap", ascending=False)

shap_rev = shap_values(review_model, te[FEATURES_REVIEWS])
dependence = pd.concat(
    [pd.DataFrame({"model": "main", "feature": f, "value": te[f].values, "shap": shap[f].values})
     for f in ["bedrooms", "km_to_loop", "rating", "weekend_quote", "accommodates"]]
    + [pd.DataFrame({"model": "with reviews", "feature": "n_reviews",
                     "value": te["n_reviews"].values, "shap": shap_rev["n_reviews"].values})])

# Save -------------------------------------------------------------------------------------
test_metrics.to_csv(DERIVED / "test_metrics.csv", index=False)
boot_summary.to_csv(DERIVED / "bootstrap_diffs.csv", index=False)
robust.to_csv(DERIVED / "split_robustness.csv", index=False)
boost_tuning.to_csv(DERIVED / "xgboost_tuning.csv", index=False)
pd.DataFrame([{"model": n, "best_params": str(s.best_params_), "cv_rmse": -s.best_score_}
              for n, s in searches.items()]
             + [{"model": "XGBoost", "best_params": str(boost_params), "cv_rmse": best.cv_rmse},
                {"model": REVIEWS, "best_params": str(rev_params), "cv_rmse": rev_tuning.cv_rmse[0]}]) \
  .to_csv(DERIVED / "tuned_params.csv", index=False)
importance.to_csv(DERIVED / "shap_importance.csv", index=False)
group_importance.to_csv(DERIVED / "shap_group_importance.csv", index=False)
dependence.to_csv(DERIVED / "shap_dependence.csv", index=False)
pd.DataFrame({"id": te["id"].values, "price": np.exp(yv),
              **{m: np.exp(p) for m, p in preds.items()}}) \
  .to_csv(DERIVED / "test_predictions.csv", index=False)
pd.DataFrame([{"train_listings": len(tr), "test_listings": len(te),
               "train_hosts": g_tr.nunique(), "test_hosts": g_te.nunique()}]) \
  .to_csv(DERIVED / "split_sizes.csv", index=False)
for f in ["bootstrap_rmse_diff.csv"]:
    (DERIVED / f).unlink(missing_ok=True)

pd.set_option("display.width", 200)
print(boost_tuning.head(6).round(4).to_string(index=False))
print(test_metrics.round(4).to_string(index=False))
print(boot_summary.round(4).to_string(index=False))
print(robust.groupby("model")[["median_ape", "rmse_log"]].agg(["mean", "min", "max"]).round(4))
best_per_split = robust.loc[robust.groupby("split").rmse_log.idxmin(), "model"].value_counts()
print("lowest RMSE by split:", best_per_split.to_dict())
print(group_importance.round(4).to_string(index=False))
