"""Bayesian SVAR of a US monetary policy shock, estimated by Gibbs sampling.

    python blog/posts/post11/py/03_bsvar.py

Model. A VAR(12) in (ip, unrate, cpi, pcom, ffr) with a constant:
    y_t = c + A_1 y_{t-1} + ... + A_12 y_{t-12} + u_t,   u_t ~ N(0, Sigma).
Stacked, Y = X B + U with B of size K x n, K = 1 + 12 n.

Prior (independent Normal and inverse-Wishart, Minnesota style):
    vec(B) ~ N(b0, V0):  each variable a random walk a priori (own first lag 1,
        everything else 0), with prior standard deviations that shrink with the
        lag length and are smaller for other variables' lags than for own lags;
    Sigma ~ inverse-Wishart(n + 2, diag(s_i^2)), s_i from univariate AR(12)s.

Because the two priors are independent, the joint posterior of (B, Sigma) has
no closed form, but each conditional does:
    B | Sigma, data  is Normal,
    Sigma | B, data  is inverse-Wishart.
The Gibbs sampler draws from these two in turn.

Identification. Recursive (Cholesky): the funds rate is ordered last, so the
Fed can react within the month to the other four variables, which respond to a
policy surprise only from the next month on. Only the policy shock is used;
its responses do not depend on how the first four variables are ordered.

Check on identification. The same posterior draws of (B, Sigma) are re-used
with sign restrictions instead of the timing assumption (Uhlig, 2005): the
shock raises the funds rate and does not raise consumer or commodity prices
for six months; output and unemployment are left free. Ten random rotations
are drawn per posterior draw and every one that satisfies the signs is kept.

Writes everything the post needs to data/derived/. Takes about 70 seconds.
"""

import time
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats
from scipy.linalg import solve_triangular

POST = Path(__file__).resolve().parents[1]
DERIVED = POST / "data" / "derived"

SEED = 6400
VARS = ["ip", "unrate", "cpi", "pcom", "ffr"]
P = 12                      # lags (months)
H = 48                      # impulse-response horizon (months)
N_CHAINS, BURN, KEEP = 4, 1000, 5000
LAMBDA = dict(overall=0.2, cross=0.5, decay=1.0)
CONST_SD = 100.0            # prior s.d. of the intercepts: effectively flat
START_SCALES = [0.01, 0.1, 10.0, 100.0]   # chain c starts at Sigma_OLS x scale

data = pd.read_csv(DERIVED / "var_data.csv", parse_dates=["date"], index_col="date")[VARS]
n = len(VARS)


def lag_matrices(Y, p):
    """Y_t on [1, y_{t-1}, ..., y_{t-p}]; column 1 + (l-1) n + j is lag l of variable j."""
    T = len(Y) - p
    X = np.ones((T, 1 + Y.shape[1] * p))
    for l in range(1, p + 1):
        X[:, 1 + (l - 1) * Y.shape[1]: 1 + l * Y.shape[1]] = Y[p - l: p - l + T]
    return Y[p:], X


Y, X = lag_matrices(data.values, P)
T, K = X.shape
XtX, XtY = X.T @ X, X.T @ Y
B_ols = np.linalg.solve(XtX, XtY)
Sigma_ols = (Y - X @ B_ols).T @ (Y - X @ B_ols) / (T - K)

# ---------------------------------------------------------------------------
# Prior
# ---------------------------------------------------------------------------

def ar_sd(i):
    """Residual s.d. of a univariate AR(P) for variable i, the usual Minnesota scale."""
    cols = [0] + [1 + (l - 1) * n + i for l in range(1, P + 1)]
    xi = X[:, cols]
    e = Y[:, i] - xi @ np.linalg.lstsq(xi, Y[:, i], rcond=None)[0]
    return np.sqrt(e @ e / (T - len(cols)))


s = np.array([ar_sd(i) for i in range(n)])


def minnesota(lam):
    B0, V0 = np.zeros((K, n)), np.zeros((K, n))
    V0[0, :] = CONST_SD ** 2
    for l in range(1, P + 1):
        for j in range(n):              # lagged variable
            for i in range(n):          # equation
                row = 1 + (l - 1) * n + j
                if i == j:
                    V0[row, i] = (lam["overall"] / l ** lam["decay"]) ** 2
                    B0[row, i] = 1.0 if l == 1 else 0.0
                else:
                    V0[row, i] = (lam["overall"] * lam["cross"] * s[i]
                                  / (l ** lam["decay"] * s[j])) ** 2
    return B0, V0


NU0, S0 = n + 2, np.diag(s ** 2)

# ---------------------------------------------------------------------------
# Gibbs sampler
# ---------------------------------------------------------------------------

def gibbs(lam, n_iter, Sigma_start, rng):
    B0, V0 = minnesota(lam)
    b0, v0inv = B0.flatten(order="F"), 1.0 / V0.flatten(order="F")
    Sigma = Sigma_start.copy()
    Bs, Sigmas = np.empty((n_iter, K, n)), np.empty((n_iter, n, n))
    for it in range(n_iter):
        # 1. B | Sigma, data ~ N(mean, prec^-1), with
        #    prec = V0^-1 + Sigma^-1 (x) X'X,  mean = prec^-1 (V0^-1 b0 + vec(X'Y Sigma^-1))
        Sinv = np.linalg.inv(Sigma)
        prec = np.kron(Sinv, XtX)
        prec[np.diag_indices_from(prec)] += v0inv
        L = np.linalg.cholesky(prec)
        rhs = v0inv * b0 + (XtY @ Sinv).flatten(order="F")
        mean = solve_triangular(L, solve_triangular(L, rhs, lower=True), lower=True, trans="T")
        b = mean + solve_triangular(L, rng.standard_normal(n * K), lower=True, trans="T")
        B = b.reshape((K, n), order="F")
        # 2. Sigma | B, data ~ inverse-Wishart(NU0 + T, S0 + U'U)
        U = Y - X @ B
        Sigma = stats.invwishart.rvs(df=NU0 + T, scale=S0 + U.T @ U, random_state=rng)
        Bs[it], Sigmas[it] = B, Sigma
    return Bs, Sigmas


def irfs(Bs, Sigmas):
    """Responses to a policy shock that raises the funds rate by 1 point on impact.

    Returns draws x (H + 1) x n. The shock is the last column of the lower
    Cholesky factor of Sigma, rescaled so its effect on ffr is exactly 1.
    """
    D = len(Bs)
    A = np.stack([Bs[:, 1 + (l - 1) * n: 1 + l * n, :].transpose(0, 2, 1)
                  for l in range(1, P + 1)], axis=1)          # D x P x n x n
    chol = np.linalg.cholesky(Sigmas)
    shock = chol[:, :, -1] / chol[:, -1, -1][:, None]
    r = np.zeros((D, H + 1, n))
    r[:, 0] = shock
    for h in range(1, H + 1):
        for l in range(1, min(h, P) + 1):
            r[:, h] += np.einsum("dij,dj->di", A[:, l - 1], r[:, h - l])
    return r, chol[:, -1, -1]


def max_root(Bs):
    """Largest modulus of the companion-matrix eigenvalues, one per draw."""
    D = len(Bs)
    comp = np.zeros((D, n * P, n * P))
    comp[:, :n, :] = Bs[:, 1:, :].transpose(0, 2, 1)
    comp[:, n:, :-n] = np.eye(n * (P - 1))
    return np.abs(np.linalg.eigvals(comp)).max(axis=1)


# ---------------------------------------------------------------------------
# Convergence diagnostics: rank-normalized split R-hat and bulk ESS
# (Vehtari, Gelman, Simpson, Carpenter and Buerkner, 2021)
# ---------------------------------------------------------------------------

def _split(x):
    half = x.shape[1] // 2
    return np.concatenate([x[:, :half], x[:, half: 2 * half]])


def _z(x):
    r = stats.rankdata(x, axis=None).reshape(x.shape)
    return stats.norm.ppf((r - 0.375) / (x.size + 0.25))


def _rhat(x):
    m, k = x.shape
    W = x.var(axis=1, ddof=1).mean()
    B = k * x.mean(axis=1).var(ddof=1)
    return np.sqrt(((k - 1) / k * W + B / k) / W)


def rhat(x):
    """x: chains x draws. Max of bulk and tail (folded) rank-normalized split R-hat."""
    xs = _split(x)
    return max(_rhat(_z(xs)), _rhat(_z(np.abs(xs - np.median(xs)))))


def ess_bulk(x):
    xs = _z(_split(x))
    m, k = xs.shape
    xc = xs - xs.mean(axis=1, keepdims=True)
    f = np.fft.rfft(xc, n=2 * k, axis=1)
    acov = np.fft.irfft(f * np.conj(f), axis=1)[:, :k] / k
    W = (acov[:, 0] * k / (k - 1)).mean()
    var_plus = (k - 1) / k * W + k * xs.mean(axis=1).var(ddof=1) / k
    rho = 1 - (W - acov.mean(axis=0)) / var_plus
    rho[0] = 1.0
    # Geyer's initial positive, monotone sequence of paired autocorrelations
    tau, prev = -1.0, np.inf
    for t in range(0, k - 1, 2):
        pair = rho[t] + rho[t + 1]
        if pair <= 0:
            break
        pair = min(pair, prev)
        tau += 2 * pair
        prev = pair
    return m * k / tau


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

t0 = time.time()
chains = []
for c, scale in enumerate(START_SCALES):
    rng = np.random.default_rng([SEED, c])
    Bs, Sigmas = gibbs(LAMBDA, BURN + KEEP, Sigma_ols * scale, rng)
    r, sd_ffr = irfs(Bs, Sigmas)
    chains.append(dict(B=Bs, Sigma=Sigmas, irf=r, sd_ffr=sd_ffr))
    print(f"chain {c + 1}: start Sigma_OLS x {scale:g}, {time.time() - t0:.0f}s")

irf_all = np.stack([ch["irf"] for ch in chains])        # chains x iter x (H+1) x n
irf_kept = irf_all[:, BURN:]
draws = irf_kept.reshape(-1, H + 1, n)
B_kept = np.concatenate([ch["B"][BURN:] for ch in chains])
Sigma_kept = np.stack([ch["Sigma"][BURN:] for ch in chains])
sd_ffr = np.concatenate([ch["sd_ffr"][BURN:] for ch in chains])
roots = max_root(B_kept)

# Diagnostics over every impulse-response point that is not fixed by construction
# (slow variables are 0 on impact, ffr is 1) and every element of Sigma.
diag = []
for h in range(H + 1):
    for j, v in enumerate(VARS):
        if h == 0:
            continue
        x = irf_kept[:, :, h, j]
        diag.append(dict(quantity=f"irf_{v}_{h}", kind="impulse response",
                         rhat=rhat(x), ess_bulk=ess_bulk(x)))
for i in range(n):
    for j in range(i + 1):
        x = Sigma_kept[:, :, i, j]
        diag.append(dict(quantity=f"sigma_{VARS[i]}_{VARS[j]}", kind="error covariance",
                         rhat=rhat(x), ess_bulk=ess_bulk(x)))
diag = pd.DataFrame(diag)

# Traces, burn-in included, for the quantities shown in the post
TRACE = {"ip_24": ("ip", 24), "unrate_24": ("unrate", 24), "cpi_24": ("cpi", 24)}
traces = pd.concat([
    pd.DataFrame({"chain": c + 1, "iteration": np.arange(1, BURN + KEEP + 1),
                  **{k: irf_all[c, :, h, VARS.index(v)] for k, (v, h) in TRACE.items()}})
    for c in range(N_CHAINS)])


def summarise(d):
    q = np.quantile(d, [0.05, 0.16, 0.5, 0.84, 0.95], axis=0)
    out = []
    for j, v in enumerate(VARS):
        out.append(pd.DataFrame({
            "variable": v, "horizon": np.arange(H + 1),
            "mean": d[:, :, j].mean(axis=0), "q05": q[0, :, j], "q16": q[1, :, j],
            "median": q[2, :, j], "q84": q[3, :, j], "q95": q[4, :, j],
            "prob_negative": (d[:, :, j] < 0).mean(axis=0)}))
    return pd.concat(out)


post = summarise(draws)

# Prior draws of the same impulse responses, to show what the data added
rng = np.random.default_rng([SEED, 99])
B0, V0 = minnesota(LAMBDA)
n_prior = N_CHAINS * KEEP
B_prior = B0 + np.sqrt(V0) * rng.standard_normal((n_prior, K, n))
Sigma_prior = stats.invwishart.rvs(df=NU0, scale=S0, size=n_prior, random_state=rng)
r_prior = irfs(B_prior, Sigma_prior)[0]
prior = pd.concat([pd.DataFrame({"variable": v, "horizon": np.arange(H + 1),
                                 "prob_negative": (r_prior[:, :, j] < 0).mean(axis=0)})
                   for j, v in enumerate(VARS)])

# Timing of the largest effects, draw by draw
timing = pd.DataFrame({
    "ip_trough": draws[:, :, VARS.index("ip")].argmin(axis=1),
    "unrate_peak": draws[:, :, VARS.index("unrate")].argmax(axis=1),
})

# Explosive draws: how much do the medians move if they are dropped?
stable = roots < 1
stable_shift = np.abs(np.median(draws[stable], axis=0) - np.median(draws, axis=0)).max()

# Sign restrictions on the same posterior draws
def cholesky_responses(Bs, Sigmas, h_max):
    """Responses to each of the n Cholesky shocks: draws x (h_max + 1) x n x n."""
    A = np.stack([Bs[:, 1 + (l - 1) * n: 1 + l * n, :].transpose(0, 2, 1)
                  for l in range(1, P + 1)], axis=1)
    Psi = np.zeros((len(Bs), h_max + 1, n, n))
    Psi[:, 0] = np.linalg.cholesky(Sigmas)
    for h in range(1, h_max + 1):
        for l in range(1, min(h, P) + 1):
            Psi[:, h] += A[:, l - 1] @ Psi[:, h - l]
    return Psi


SIGN_H, ROTATIONS = 5, 10
Psi = cholesky_responses(B_kept, Sigma_kept.reshape(-1, n, n), 24)
rng = np.random.default_rng([SEED, 7])
sign_ip, sign_un, n_tried = [], [], 0
for _ in range(ROTATIONS):
    q = rng.standard_normal((len(Psi), n))
    q /= np.linalg.norm(q, axis=1, keepdims=True)          # uniform on the unit sphere
    resp = np.einsum("dhij,dj->dhi", Psi, q)
    resp *= np.sign(resp[:, :1, VARS.index("ffr")])[:, :, None]   # rate rises on impact
    ok = ((resp[:, :SIGN_H + 1, VARS.index("ffr")] >= 0).all(axis=1)
          & (resp[:, :SIGN_H + 1, VARS.index("cpi")] <= 0).all(axis=1)
          & (resp[:, :SIGN_H + 1, VARS.index("pcom")] <= 0).all(axis=1))
    sign_ip.append(resp[ok, 24, VARS.index("ip")])
    sign_un.append(resp[ok, 24, VARS.index("unrate")])
    n_tried += len(Psi)
sign_ip, sign_un = np.concatenate(sign_ip), np.concatenate(sign_un)
del Psi

# Prior sensitivity: one chain per alternative overall tightness
sens = []
for lam1 in [0.1, 0.2, 0.5]:
    rng = np.random.default_rng([SEED, int(lam1 * 100)])
    Bs, Sigmas = gibbs({**LAMBDA, "overall": lam1}, BURN + KEEP, Sigma_ols, rng)
    r = irfs(Bs[BURN:], Sigmas[BURN:])[0]
    for v in ["ip", "unrate", "cpi"]:
        j = VARS.index(v)
        med = np.median(r[:, :, j], axis=0)
        sens.append(dict(overall_tightness=lam1, variable=v,
                         median_24=med[24],
                         q05_24=np.quantile(r[:, 24, j], 0.05),
                         q95_24=np.quantile(r[:, 24, j], 0.95),
                         prob_negative_24=(r[:, 24, j] < 0).mean(),
                         extreme_month=int(np.argmin(med) if v == "ip" else np.argmax(med))))
    print(f"sensitivity, overall tightness {lam1}: {time.time() - t0:.0f}s")
sens = pd.DataFrame(sens)

summary = pd.Series({
    "first_month": str(data.index[P].date()), "last_month": str(data.index[-1].date()),
    "months": T, "lags": P, "coefficients": K * n,
    "chains": N_CHAINS, "burn_in": BURN, "kept_per_chain": KEEP,
    "shock_sd_median": np.median(sd_ffr),
    "share_explosive": (roots > 1).mean(), "max_root_median": np.median(roots),
    "max_root_max": roots.max(), "median_shift_without_explosive": stable_shift,
    "prob_ip_lower_24_prior": r_prior[:, 24, VARS.index("ip")].__lt__(0).mean(),
    "prob_ip_lower_24_recursive": (draws[:, 24, VARS.index("ip")] < 0).mean(),
    "prob_unrate_higher_24_recursive": (draws[:, 24, VARS.index("unrate")] > 0).mean(),
    "prob_cpi_higher_24_recursive": (draws[:, 24, VARS.index("cpi")] > 0).mean(),
    "sign_accept_rate": len(sign_ip) / n_tried, "sign_kept": len(sign_ip),
    "prob_ip_lower_24_sign": (sign_ip < 0).mean(),
    "prob_unrate_higher_24_sign": (sign_un > 0).mean(),
    "rhat_max": diag.rhat.max(), "ess_min": diag.ess_bulk.min(),
    "ess_median": diag.ess_bulk.median(),
    "seconds": time.time() - t0,
}, name="value").rename_axis("item")

post.to_csv(DERIVED / "irf_posterior.csv", index=False)
prior.to_csv(DERIVED / "irf_prior_sign.csv", index=False)
traces.to_csv(DERIVED / "traces.csv", index=False)
diag.to_csv(DERIVED / "diagnostics.csv", index=False)
timing.to_csv(DERIVED / "peak_timing.csv", index=False)
sens.to_csv(DERIVED / "prior_sensitivity.csv", index=False)
summary.to_csv(DERIVED / "summary.csv")

print(summary.to_string())
print("\nposterior medians (5th, 95th) at selected horizons")
for v in VARS:
    p = post[post.variable == v].set_index("horizon")
    print(v.ljust(7), "  ".join(f"h{h}: {p.loc[h, 'median']:+.2f} ({p.loc[h, 'q05']:+.2f}, {p.loc[h, 'q95']:+.2f})"
                                for h in [0, 6, 12, 18, 24, 36, 48]))
print("\ntiming (median month, 68% interval)")
print(timing.quantile([0.16, 0.5, 0.84]).T)
print("\n", sens.round(3).to_string(index=False))
print("\nworst diagnostics\n", diag.sort_values("rhat").tail(3).to_string(index=False))
print(diag.sort_values("ess_bulk").head(3).to_string(index=False))
