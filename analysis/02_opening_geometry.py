"""Positional advantage of the starting geometry, isolated from agent skill by paired swaps.

For agents A, B on one scenario, the two colour-swapped games give White a score in {0, 1/2, 1}.
A's skill helps White in one game and Black in the other, so it cancels to first order and what
remains is the value of the White position (first move included). Geometry varies only between
scenarios, so the effective sample size is the number of scenarios, not the number of games.
"""
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy.spatial import ConvexHull, QhullError

from common import (DIVERGING, INK, SEED, SERIES, SIZE, cluster_mean, get_context, holm, load_games,
                    load_scenarios, save_figure, save_results, save_table, square)

ctx = get_context("02 opening geometry")
rng = np.random.default_rng(SEED)
g, sc = load_games(ctx), load_scenarios(ctx)


def hull_area(squares: list[str]) -> float:
    try:
        return float(ConvexHull(np.array([square(q) for q in squares], float)).volume)  # 2-D volume = area
    except QhullError:  # collinear totems
        return 0.0


sc["hull_white"], sc["hull_black"] = sc.board_white.map(hull_area), sc.board_black.map(hull_area)
sc["centroid_diff"] = sc.centroid_distance_white - sc.centroid_distance_black  # > 0: White further from centre
sc["hull_diff"] = sc.hull_white - sc.hull_black  # > 0: White more spread out

twins = g.groupby(["scenario_id", "pair"]).white_win.mean().rename("white_score").reset_index()
sc = sc.merge(twins.groupby("scenario_id").white_score.mean(), on="scenario_id")
first = cluster_mean(g.white_win, g.scenario_id, ctx.bootstrap, rng)
zscore = lambda d: (d - d.mean()) / d.std()
SIGNED = ["centroid_diff", "hull_diff", "symmetry_index"]
rows = []


def record(model: str, fit, names: list[str], n: int, r2: float) -> None:
    ci = np.asarray(fit.conf_int())
    p = np.asarray(fit.pvalues)[1:]
    for j, (name, adj) in enumerate(zip(names, holm(p)), start=1):
        rows.append({"model": model, "term": name, "coef_per_sd": np.asarray(fit.params)[j], "ci_low": ci[j, 0],
                     "ci_high": ci[j, 1], "p_value": p[j - 1], "p_holm": adj, "n": n, "r2": r2})


# (a) direction: which side does the geometry favour?
X = sm.add_constant(zscore(sc[SIGNED]))
ols = sm.OLS(sc.white_score, X).fit(cov_type="HC3")
record("OLS white score", ols, SIGNED, len(sc), ols.rsquared)
for f in SIGNED:
    uni = sm.OLS(sc.white_score, X[["const", f]]).fit(cov_type="HC3")
    record("OLS white score (univariate)", uni, [f], len(sc), uni.rsquared)
# (b) the same on twins where one colour won both games (paired logistic, clustered by scenario)
dec = twins[twins.white_score != 0.5].merge(pd.concat([sc.scenario_id, X], axis=1), on="scenario_id")
logit = sm.Logit((dec.white_score == 1).astype(float), dec[["const", *SIGNED]]).fit(
    disp=0, cov_type="cluster", cov_kwds={"groups": dec.scenario_id.astype("category").cat.codes})
record("Paired logit (decisive twins)", logit, SIGNED, len(dec), logit.prsquared)
# (c) balance: does symmetry make a scenario fairer, whichever side it favours?
sc["imbalance"] = (sc.white_score - 0.5).abs()
sc["abs_centroid_diff"], sc["abs_hull_diff"] = sc.centroid_diff.abs(), sc.hull_diff.abs()
BALANCE = ["symmetry_index", "abs_centroid_diff", "abs_hull_diff"]
bal = sm.OLS(sc.imbalance, sm.add_constant(zscore(sc[BALANCE]))).fit(cov_type="HC3")
record("OLS imbalance |score - 0.5|", bal, BALANCE, len(sc), bal.rsquared)
reg = pd.DataFrame(rows)
save_table(ctx, reg, "02_geometry_regressions", "Opening geometry effects per SD (Holm-adjusted within model)")

# Positional heatmap: average score of the side starting on a square, relative to that colour's mean
ws = sc.white_score.to_numpy()
occ = np.zeros((len(sc), 2, SIZE, SIZE))
for i, r in enumerate(sc.itertuples()):
    for side, squares in enumerate((r.board_white, r.board_black)):
        for q in squares:
            occ[i, side][square(q)] = 1
# D4 symmetrisation: pool the 8 rotations/reflections of each square
sym = np.mean([np.rot90(o, k, axes=(2, 3)) for o in (occ, occ[..., ::-1]) for k in range(4)], axis=0)
signed = np.stack([occ[:, 0] - occ[:, 1], sym[:, 0] - sym[:, 1]])
count = np.stack([occ.sum((0, 1)), sym.sum((0, 1)) * 8])


def heat(score: np.ndarray) -> np.ndarray:
    num = np.tensordot(score - score.mean(), signed, axes=(0, 1))
    with np.errstate(invalid="ignore", divide="ignore"):
        return 0.5 + num / np.stack([occ.sum((0, 1)), sym.sum((0, 1))])


def spread(h: np.ndarray) -> np.ndarray:
    weight = np.stack([occ.sum((0, 1)), sym.sum((0, 1))])
    return np.nansum(weight * (h - 0.5) ** 2, axis=(1, 2)) / weight.sum((1, 2))


raw, folded = heat(ws)
null = np.stack([spread(heat(rng.permutation(ws))) for _ in range(ctx.bootstrap)])
p_raw, p_folded = (1 + (null >= spread(np.stack([raw, folded]))).sum(0)) / (1 + len(null))
files, ranks = list("abcdefghij"), range(1, SIZE + 1)
cells = pd.DataFrame([{"square": f"{files[c]}{r + 1}", "n_scenarios": int(count[0, r, c]), "win_rate": raw[r, c],
                       "win_rate_d4": folded[r, c]} for r in range(SIZE) for c in range(SIZE)])
save_table(ctx, cells, "02_square_win_rates", "First-move-adjusted win rate by starting square")

groups = cells.dropna(subset="win_rate_d4").assign(k=lambda d: d.win_rate_d4.round(9)).groupby("k")
orbits = [{"win_rate": k, "squares": d.square.tolist()} for k, d in groups]
worst, best = orbits[0], orbits[-1]

lim = float(np.nanmax(np.abs(np.stack([raw, folded]) - 0.5)))
fig, axes = plt.subplots(1, 2, figsize=(11.5, 5.4), layout="constrained")
for ax, h, title in zip(axes, (raw, folded), (f"Every square (permutation p = {p_raw:.3f})",
                                            f"Pooled over board symmetries (p = {p_folded:.3f})")):
    im = ax.pcolormesh(np.ma.masked_invalid(h) * 100, cmap=DIVERGING, vmin=50 - lim * 100, vmax=50 + lim * 100,
                       edgecolors="white", linewidth=1.5)
    for r in range(SIZE):
        for c in range(SIZE):
            if np.isfinite(h[r, c]):
                ax.text(c + 0.5, r + 0.5, f"{h[r, c] * 100:.0f}", ha="center", va="center", fontsize=8, color=INK)
    ax.set(xticks=np.arange(SIZE) + 0.5, yticks=np.arange(SIZE) + 0.5, xticklabels=files, yticklabels=ranks, aspect="equal")
    ax.tick_params(length=0)
    ax.grid(False)
    for sp in ax.spines.values():
        sp.set_visible(False)
    ax.set_title(title)
fig.colorbar(im, ax=axes, shrink=0.8, label="Win rate of the side starting here (%), first move removed")
save_figure(ctx, fig, "02_positional_heatmap")

fig, axes = plt.subplots(1, 3, figsize=(12, 4), sharey=True, layout="constrained")
for ax, f, label in zip(axes, SIGNED, ("Centroid distance, White − Black", "Convex hull area, White − Black", "Symmetry index")):
    ax.scatter(sc[f], sc.white_score * 100, s=22, color=SERIES[0], alpha=0.65, edgecolor="white", linewidth=0.5)
    b = np.polyfit(sc[f], sc.white_score * 100, 1)
    xs = np.array([sc[f].min(), sc[f].max()])
    ax.plot(xs, np.polyval(b, xs), color=INK, lw=1.4)
    p = reg[(reg.model == "OLS white score (univariate)") & (reg.term == f)].p_value.iloc[0]
    ax.set(xlabel=label)
    ax.set_title(f"p = {p:.2g}")
axes[0].set_ylabel("White score, paired swaps (%)")
save_figure(ctx, fig, "02_geometry_scatter")

save_results(ctx, "02_opening_geometry", {
    "white_rate": first, "twins": len(twins), "white_both": int((twins.white_score == 1).sum()),
    "black_both": int((twins.white_score == 0).sum()), "split": int((twins.white_score == 0.5).sum()),
    "score_sd": sc.white_score.std(), "score_min": sc.white_score.min(), "score_max": sc.white_score.max(),
    "regressions": reg.to_dict("records"), "heatmap_p_raw": p_raw, "heatmap_p_d4": p_folded,
    "median_scenarios_per_square": float(np.median(count[0])), 
    "best_d4": best, "worst_d4": worst,
})
print(reg.to_string(index=False), f"first move {first}", f"heatmap p raw={p_raw:.3f} d4={p_folded:.3f}", np.round(folded[:5, :5], 3), sep="\n")
