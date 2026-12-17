"""Turn-by-turn logistic regression of White's win on standardized spatial features.

Terminal positions are excluded: there the loser has no move left, so the features restate the result.
Standard errors are clustered by scenario; cross-validation folds hold out whole scenarios.

Once the armies are separated the two Voronoi margins converge to the same number, so their individual
weights stop being identified (R^2 is unaffected). Weights are therefore interpreted only while every
variance inflation factor (VIF) is below MAX_VIF, and the king margin is dropped once it is redundant.
"""
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import statsmodels.api as sm
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import GroupKFold

from common import (LINESTYLES, MUTED, SEED, SERIES, get_context, load_games, load_spatial, logit_fit,
                    save_figure, save_results, save_table)

FEATURES = ["voronoi_queen_margin", "voronoi_king_margin", "mobility_diff", "trapped_diff"]
LABELS = ["Voronoi queen margin", "Voronoi king margin", "Mobility diff", "Trapped diff"]
MIN_N = 500  # below this a turn is fitted but flagged unreliable and left out of headline numbers
MAX_VIF, REDUNDANT_VIF = 10, 1000
MIN_VARYING = 100  # a feature needs this many non-modal rows to be estimable

ctx = get_context("01 phase transition")
# Up to 90% fire coverage: turns 1-45 in Tribal Wars, 1-90 in standard Amazons (one square per turn)
TURNS = range(1, round(0.9 / ctx.burn_per_turn) + 1)
s = load_spatial(ctx, load_games(ctx))
s = s[~s.terminal]
scenarios = np.sort(s.scenario_id.unique())
rng = np.random.default_rng(SEED)
draws = np.stack([np.bincount(rng.integers(0, len(scenarios), len(scenarios)), minlength=len(scenarios))
                  for _ in range(ctx.bootstrap)]).astype(float)


def design(d: pd.DataFrame, cols: list[str]) -> np.ndarray:
    x = d[cols].to_numpy(float)
    return np.column_stack([np.ones(len(d)), (x - x.mean(0)) / x.std(0)])


def max_vif(X: np.ndarray) -> float:
    r = np.atleast_2d(np.corrcoef(X[:, 1:], rowvar=False))
    return float(np.diag(np.linalg.inv(r)).max()) if np.linalg.matrix_rank(r, tol=1e-9) == len(r) else np.inf


rows, coef_rows, boot_abs = [], [], {}
for turn in TURNS:
    d = s[s.turn == turn]
    y = d.white_win.to_numpy(float)
    row = {"turn": turn, "fire_coverage": turn * ctx.burn_per_turn, "n": len(d), "white_win_rate": y.mean() if len(d) else np.nan}
    cols = [c for c in FEATURES if len(d) and (d[c] != d[c].mode()[0]).sum() >= MIN_VARYING]
    minority = min(y.sum(), len(y) - y.sum())
    if not cols or minority < 10 * (len(cols) + 1):
        rows.append({**row, "reliable": False})
        continue
    X = design(d, cols)
    vif = max_vif(X)
    if vif > REDUNDANT_VIF:
        cols.remove("voronoi_king_margin")
        X = design(d, cols)
    row |= {"max_vif": vif, "features": len(cols)}
    groups = pd.Categorical(d.scenario_id, categories=scenarios).codes
    if not logit_fit(X, y)[2]:  # (quasi-)complete separation: no finite maximum-likelihood estimate
        rows.append({**row, "reliable": False})
        continue
    m = sm.Logit(y, X).fit(disp=0, maxiter=200, cov_type="cluster", cov_kwds={"groups": groups})
    ll_test = ll_null = 0.0
    oof = np.zeros(len(y))
    for tr, te in GroupKFold(5).split(X, y, groups):
        b = logit_fit(X[tr], y[tr])[0]
        oof[te] = X[te] @ b
        ll_test += np.sum(y[te] * oof[te] - np.logaddexp(0, oof[te]))
        p0 = y[tr].mean()
        ll_null += np.sum(y[te] * np.log(p0) + (1 - y[te]) * np.log(1 - p0))
    weights_ok = vif < MAX_VIF
    reliable = bool(m.mle_retvals["converged"] and len(d) >= MIN_N)
    rows.append({**row, "mcfadden_r2": m.prsquared, "cv_mcfadden_r2": 1 - ll_test / ll_null,
                 "cv_auc": roc_auc_score(y, oof), "reliable": reliable, "weights_identified": weights_ok})
    ci = m.conf_int()
    for j, c in enumerate(cols, start=1):
        coef_rows.append({"turn": turn, "feature": c, "beta": m.params[j],
                          "beta_alone": logit_fit(X[:, [0, j]], y)[0][1], "se": m.bse[j], "ci_low": ci[j, 0],
                          "ci_high": ci[j, 1], "p_value": m.pvalues[j], "reliable": reliable and weights_ok})
    if reliable and weights_ok:
        b = np.full((len(draws), len(FEATURES)), np.nan)
        where = [FEATURES.index(c) for c in cols]
        for k, w in enumerate(draws[: min(200, len(draws))]):
            b[k, where] = np.abs(logit_fit(X, y, w[groups])[0][1:])
        boot_abs[turn] = b[: min(200, len(draws))]

fit, coef = pd.DataFrame(rows), pd.DataFrame(coef_rows)
ok = fit[fit.reliable]

# Which feature carries the largest |beta|, and how stable that ranking is under scenario resampling
dom = coef[coef.reliable].assign(a=lambda d: d.beta.abs()).sort_values("a").groupby("turn").tail(1).set_index("turn").feature
support = {t: float(np.mean(np.nanargmax(boot_abs[t], axis=1) == FEATURES.index(dom[t]))) for t in dom.index}
fit["dominant_feature"] = fit.turn.map(dom)
fit["dominance_support"] = fit.turn.map(support)
dom = dom.sort_index()
regimes = [{"from_turn": int(d.index[0]), "to_turn": int(d.index[-1]), "feature": d.iloc[0],
            "mean_support": float(np.mean([support[t] for t in d.index]))}
           for _, d in dom.groupby((dom != dom.shift()).cumsum())]

# Steepest rise of explained variance, on a 2-turn average that cancels the side-to-move alternation
r2 = ok.set_index("turn").cv_mcfadden_r2
smooth = r2.rolling(2).mean()
rise = smooth.diff(2) / 2
first_half = r2.index[(smooth >= 0.5)]
save_table(ctx, fit, "01_fit_by_turn", "Turn-by-turn logistic regression fit (terminal positions excluded)")
save_table(ctx, coef, "01_coefficients_by_turn", "Standardized coefficients by turn, scenario-clustered errors")
peaks = []
for f, d in coef[coef.reliable].groupby("feature", sort=False):
    top = d.loc[d.beta.abs().idxmax()]
    peaks.append({"feature": f, "peak_turn": int(top.turn), "beta": top.beta, "beta_alone": top.beta_alone, "ci_low": top.ci_low, "ci_high": top.ci_high,
                  "significant_turns": int((d.p_value < 0.05 / len(ok)).sum()), "fitted_turns": len(d)})
save_table(ctx, pd.DataFrame(peaks), "01_feature_peaks", "Peak standardized weight of each feature (Bonferroni over turns)")
save_results(ctx, "01_phase_transition", {
    "reliable_turns": [int(ok.turn.min()), int(ok.turn.max())], "weight_turns": [int(dom.index.min()), int(dom.index.max())], "max_vif_limit": MAX_VIF, "unfitted_turns": fit[fit.mcfadden_r2.isna()].turn.tolist(),
    "r2": {int(t): {"r2": a, "cv": b, "auc": c} for t, a, b, c in zip(ok.turn, ok.mcfadden_r2, ok.cv_mcfadden_r2, ok.cv_auc)},
    "steepest_rise_turn": int(rise.idxmax()),
    "rise_max": rise.max(), "rise_median": rise.loc[:smooth.idxmax()].median(), "peak_turn": int(smooth.idxmax()), "peak_r2": smooth.max(), "r2_half_turn": int(first_half[0]) if len(first_half) else None,
    "regimes": regimes, "peaks": peaks,
})

fig, ax = plt.subplots(figsize=(8, 4.6))
for f, label, color, ls in zip(FEATURES, LABELS, SERIES, LINESTYLES):
    d = coef[(coef.feature == f) & coef.reliable]
    ax.plot(d.turn, d.beta, color=color, ls=ls, label=label)
    ax.fill_between(d.turn, d.ci_low, d.ci_high, color=color, alpha=0.15, lw=0)
ax.axhline(0, color=MUTED, lw=0.8)
ax.set(xlabel="Turn t", ylabel=r"Standardized weight $\beta_i(t)$", xlim=(1, dom.index.max()))
ax.set_title(f"Feature weights for White's win probability (95% CI; turns with VIF < {MAX_VIF})")
ax.legend(loc="upper left")
save_figure(ctx, fig, "01_feature_weights")

fig, ax = plt.subplots(figsize=(8, 4))
ax.plot(ok.turn, ok.mcfadden_r2, color=SERIES[0], label="In-sample")
ax.plot(ok.turn, ok.cv_mcfadden_r2, color=SERIES[1], ls="--", label="Held-out scenarios (5-fold)")
ax.set(xlabel="Turn t", ylabel=r"McFadden's $R^2(t)$", xlim=(1, ok.turn.max()), ylim=(min(0, ok.cv_mcfadden_r2.min() * 1.1), None))
ax.set_title("How much of the result the position explains")
ax.legend(loc="upper left")
save_figure(ctx, fig, "01_mcfadden_r2")
print(fit.to_string(index=False), pd.DataFrame(peaks), regimes, sep="\n")
