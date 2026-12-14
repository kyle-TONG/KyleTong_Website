# Post 11: Long and variable lags

Source for [Long and variable lags](index.qmd), published 13 December 2026. A Bayesian
structural VAR of a US monetary policy shock, estimated with a Gibbs sampler written from
scratch, with convergence diagnostics and posterior impulse responses.

## Files

```
post11/
├── index.qmd                 the post (Python, Jupyter kernel anaconda3); reads data/derived/
├── py/
│   ├── 01_acquire.py         download five monthly series from FRED
│   ├── 02_clean.py           transformations and sample
│   └── 03_bsvar.py           prior, Gibbs sampler, diagnostics, impulse responses, checks
├── data/
│   ├── raw/                  FRED CSVs as downloaded, metadata
│   └── derived/              VAR data set and every number in the post
└── README.md
```

## Reproducing

From the project root:

```bash
python blog/posts/post11/py/01_acquire.py
python blog/posts/post11/py/02_clean.py
python blog/posts/post11/py/03_bsvar.py
quarto render blog/posts/post11/index.qmd
```

`03_bsvar.py` takes about 70 seconds. Needs `numpy`, `scipy`, `pandas` and `matplotlib`; no
MCMC package and no API key. Render this post on its own, not the whole project.

## Data

FRED's graph CSV endpoint, no key needed. All five series come from US government agencies
and are in the public domain.

| Variable | FRED series | Transformation |
|---|---|---|
| Output | INDPRO, industrial production, SA | 100 x log |
| Unemployment | UNRATE, civilian unemployment rate, SA | percent |
| Consumer prices | CPIAUCSL, CPI-U all items, SA | 100 x log |
| Commodity prices | PPICRM, PPI crude materials for further processing, SA | 100 x log |
| Policy rate | FEDFUNDS, effective federal funds rate | percent |

Data from January 1964, so twelve lags exist for the first estimation month; estimation
sample January 1965 to December 2007 (516 months). The sample ends before the funds rate
reached zero in December 2008. PPICRM was discontinued in 2015, which does not affect this
sample.

## Model

VAR(12) with a constant: 5 equations x 61 coefficients = 305 coefficients.

Prior, independent Normal for the coefficients and inverse-Wishart for Sigma (Litterman,
1986, style):

- Prior mean: 1 on each variable's own first lag, 0 elsewhere (each series a random walk).
- Prior standard deviation on lag l of variable j in equation i: 0.2 / l if i = j;
  0.2 x 0.5 x s_i / (l x s_j) otherwise, where s_i is the residual standard deviation of a
  univariate AR(12) for variable i. Intercepts: standard deviation 100, effectively flat.
- Sigma ~ inverse-Wishart with n + 2 = 7 degrees of freedom and scale diag(s_i^2).

Gibbs sampler, alternating:

1. vec(B) | Sigma, data ~ Normal, precision V0^-1 + Sigma^-1 (x) X'X;
2. Sigma | B, data ~ inverse-Wishart(7 + T, S0 + U'U).

Four chains of 6,000 iterations, the first 1,000 discarded, so 20,000 kept draws. Chain c
starts at the OLS error covariance times 0.01, 0.1, 10 or 100. Seeds are fixed (6400).

Identification: recursive, with the funds rate ordered last; the policy shock is the last
column of the lower Cholesky factor of Sigma. Its responses do not depend on how the first
four variables are ordered (Christiano, Eichenbaum and Evans, 1999). Responses are scaled
so the funds rate rises by 1 point on impact; the median one-standard-deviation shock is
0.47 points.

## Convergence diagnostics

Rank-normalized split R-hat (the larger of the bulk and folded versions) and bulk effective
sample size, following Vehtari et al. (2021), implemented in `03_bsvar.py`. Computed for 255
quantities: every impulse response at horizons 1 to 48 (240) and every distinct element of
Sigma (15). Largest R-hat 1.0003; smallest ESS 16,833 of 20,000; median ESS 20,137. Chains
started 100 times too small or too large reach the posterior within three iterations.

## Results

Posterior medians with 90 percent credible intervals, per 1-point rise in the funds rate:

| Months | Output (%) | Unemployment (points) | CPI (%) | Funds rate (points) |
|---|---|---|---|---|
| 12 | -0.52 (-0.77 to -0.28) | 0.10 (0.04 to 0.15) | 0.29 (0.14 to 0.43) | 0.51 (0.35 to 0.69) |
| 24 | -0.86 (-1.18 to -0.58) | 0.18 (0.12 to 0.24) | 0.37 (0.10 to 0.64) | 0.26 (0.09 to 0.47) |
| 36 | -0.83 (-1.24 to -0.48) | 0.16 (0.10 to 0.24) | 0.36 (-0.01 to 0.75) | 0.15 (-0.02 to 0.36) |
| 48 | -0.67 (-1.13 to -0.27) | 0.11 (0.04 to 0.20) | 0.32 (-0.13 to 0.82) | 0.12 (-0.05 to 0.33) |

Month of the largest effect, posterior median (68 percent interval): output 28 (24 to 34),
unemployment 28 (24 to 32). 3 percent of draws still have output falling at 48 months.

Commodity prices rise by 0.4 to 0.6 percent in the first year, but their 90 percent
intervals include zero at every horizon.

## Checks

Prior versus posterior. Draws from the prior alone give a lower output level 24 months
after the shock a probability of 0.50; in the posterior all 20,000 draws have it lower.

Prior tightness. Re-estimated with overall tightness 0.1 and 0.5 instead of 0.2 (one chain
each):

| Overall tightness | Output at 24 months | Unemployment at 24 months | CPI at 24 months |
|---|---|---|---|
| 0.1 | -0.93 (-1.26 to -0.64) | 0.19 (0.14 to 0.26) | 0.40 (0.15 to 0.64) |
| 0.2 (main) | -0.86 (-1.18 to -0.57) | 0.18 (0.12 to 0.24) | 0.37 (0.10 to 0.66) |
| 0.5 | -0.79 (-1.12 to -0.49) | 0.16 (0.10 to 0.22) | 0.33 (0.05 to 0.62) |

Explosive draws. 9.5 percent of draws have a largest companion-matrix root above one
(largest 1.028), as is common for VARs in levels. Dropping them moves no posterior median
by more than 0.015, so all draws are kept.

Sign restrictions. The same posterior draws, identified instead as in Uhlig (2005): the
shock raises the funds rate and does not raise the CPI or commodity prices for months 0 to
5, with output and unemployment unrestricted. Ten uniformly distributed rotations per draw;
11 percent satisfy the signs (22,348 kept). Probability that output is lower at 24 months:
0.42 (1.00 under the recursive scheme). Probability that unemployment is higher: 0.34
(1.00). Under these weaker assumptions the sign of the output effect is not determined,
which matches Uhlig's result.

## Limitations

- The recursive scheme assumes the Fed reacts to nothing that the VAR leaves out. The price
  puzzle (Sims, 1992) suggests it does, using its own inflation forecasts.
- One sample, 1965 to 2007, with constant coefficients and constant error variances. The
  Volcker disinflation is inside it; the zero-lower-bound years and the 2022 tightening are
  not.
- Industrial production is a narrower measure of output than GDP.

## References

- Christiano, L. J., Eichenbaum, M. and Evans, C. L. (1999). Monetary policy shocks: What
  have we learned and to what end? *Handbook of Macroeconomics* 1A, ch. 2, 65-148.
  doi:10.1016/S1574-0048(99)01005-8
- Litterman, R. B. (1986). Forecasting with Bayesian vector autoregressions: Five years of
  experience. *Journal of Business and Economic Statistics* 4(1), 25-38.
  doi:10.1080/07350015.1986.10509491
- Sims, C. A. (1992). Interpreting the macroeconomic time series facts: The effects of
  monetary policy. *European Economic Review* 36(5), 975-1000.
  doi:10.1016/0014-2921(92)90041-T
- Uhlig, H. (2005). What are the effects of monetary policy on output? Results from an
  agnostic identification procedure. *Journal of Monetary Economics* 52(2), 381-419.
  doi:10.1016/j.jmoneco.2004.05.007
- Vehtari, A., Gelman, A., Simpson, D., Carpenter, B. and Bürkner, P.-C. (2021).
  Rank-normalization, folding, and localization: An improved R-hat for assessing
  convergence of MCMC. *Bayesian Analysis* 16(2), 667-718. doi:10.1214/20-BA1221
