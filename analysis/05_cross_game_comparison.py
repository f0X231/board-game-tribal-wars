"""Cross-game test of the General Mathematical Framework: Tribal Wars (2 fires/turn) vs standard Amazons (1 fire/turn).

Design. The Amazons pilot uses 32 of the 128 Tribal Wars scenarios, with the same 9 bots, pairs and colour swaps,
so every Amazons game has a Tribal Wars twin with the same game_id. The primary comparison is therefore paired:
Tribal Wars restricted to those 32 scenarios ("TW-32") against Amazons ("AM-32"). Both are resampled together by
scenario, so every difference gets a joint confidence interval. Full Tribal Wars ("TW-128") is reported as a reference.

Scaling. Fire coverage p = fires / 100 is 0.02 x turn in Tribal Wars and 0.01 x turn in Amazons. If the framework is
general in p, landmarks measured in turns should sit twice as late in Amazons (turn ratio 2); if the game clock is
turns, the ratio is 1.

Usage: analysis/.venv/bin/python analysis/05_cross_game_comparison.py [--bootstrap 1000]
Writes analysis/output/comparison/{figures,tables,results}/ and CROSS_GAME_REPORT.md.
"""
from __future__ import annotations

import argparse
import itertools
import json
import time

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy import stats
from scipy.spatial import ConvexHull, QhullError
from sklearn.model_selection import GroupKFold

from common import (BENCHMARK_DIR, DIVERGING, INK, MUTED, ROOT, SEED, SERIES, SIZE, VERSION_ALIASES, Context, fmt,
                    load_games, load_scenarios, load_spatial, load_trajectories, logit_fit, percentile_ci,
                    region_metrics, save_figure, save_results, save_table, square, style)

ap = argparse.ArgumentParser(description="05 cross-game comparison")
ap.add_argument("--tw-version", default="v1.0", help="Tribal Wars dataset (default: v1.0)")
ap.add_argument("--amazons-version", default="v1.0-amazons", help="standard Amazons dataset (default: v1.0-amazons)")
ap.add_argument("--bootstrap", type=int, default=1000, help="bootstrap iterations (default: 1000)")
args = ap.parse_args()
OUT = ROOT / "output" / "comparison"
for sub in ("figures", "tables", "results"):
    (OUT / sub).mkdir(parents=True, exist_ok=True)
style()
T0 = time.time()


def data_context(version: str) -> Context:
    data = BENCHMARK_DIR / version
    if not data.is_dir() and version in VERSION_ALIASES:
        data = BENCHMARK_DIR / VERSION_ALIASES[version]
    if not data.is_dir():
        raise SystemExit(f"dataset {data} not found")
    return Context(version, data, OUT, json.loads((data / "experiment_config.json").read_text()), args.bootstrap)


def log(msg: str) -> None:
    print(f"[{time.time() - T0:6.1f} s] {msg}", flush=True)


TW, AM = data_context(args.tw_version), data_context(args.amazons_version)
if not TW.config["burn_origin_square"] or AM.config["burn_origin_square"]:
    raise SystemExit("expected a Tribal Wars dataset (burn_origin_square) and a standard Amazons dataset (no burn)")
OUT_CTX = Context("comparison", TW.data, OUT, TW.config, args.bootstrap)
NAMES = {"tw128": "Tribal Wars (128 scenarios)", "tw": "Tribal Wars (matched 32)", "am": "Standard Amazons (32)"}
COLOR = {"tw": SERIES[0], "tw128": SERIES[2], "am": SERIES[1]}
rng = np.random.default_rng(SEED)

# --------------------------------------------------------------------------- data


def with_regions(ctx: Context, g: pd.DataFrame) -> pd.DataFrame:
    """Spatial metrics of every position (turn k = after k turns) plus the empty-region structure (as in 03)."""
    s = load_spatial(ctx, g)
    t, boards = load_trajectories(ctx)
    last = (t.groupby("game_id").turn.transform("max") == t.turn).to_numpy()
    final = boards[last].copy()
    burn = 3 if ctx.config["burn_origin_square"] else 0
    for b, (src, dst, shot) in zip(final, t.loc[last, ["from", "to", "shoot"]].itertuples(index=False, name=None)):
        src, dst, shot = square(src), square(dst), square(shot)
        b[dst] = b[src]
        b[src] = burn
        b[shot] = 3
    keys = pd.concat([t[["game_id", "turn"]].assign(turn=t.turn - 1), t.loc[last, ["game_id", "turn"]]], ignore_index=True)
    s = s.merge(pd.concat([keys, region_metrics(np.concatenate([boards, final]))], axis=1), on=["game_id", "turn"],
                validate="one_to_one")
    s["partition"] = s.is_partitioned.astype(bool)
    s["separated"] = s.contested == 0
    return s


log("loading Tribal Wars")
g_all = {"tw128": load_games(TW)}
s_all = {"tw128": with_regions(TW, g_all["tw128"])}
log("loading standard Amazons")
g_all["am"] = load_games(AM)
s_all["am"] = with_regions(AM, g_all["am"])
SHARED = np.sort(g_all["am"].scenario_id.unique())
g_all["tw"] = g_all["tw128"][g_all["tw128"].scenario_id.isin(SHARED)].reset_index(drop=True)
s_all["tw"] = s_all["tw128"][s_all["tw128"].scenario_id.isin(SHARED)].reset_index(drop=True)
twin = g_all["am"].merge(g_all["tw"], on="game_id", suffixes=("_am", "_tw"), validate="one_to_one")
if len(twin) != len(g_all["am"]) or not ((twin.agent_white_am == twin.agent_white_tw) & (twin.agent_black_am == twin.agent_black_tw)).all():
    raise SystemExit("Amazons games do not all have a Tribal Wars twin with the same agents")
BURN = {"tw128": TW.burn_per_turn, "tw": TW.burn_per_turn, "am": AM.burn_per_turn}
SCEN = {"tw128": np.sort(g_all["tw128"].scenario_id.unique()), "tw": SHARED, "am": SHARED}
B = args.bootstrap
DRAWS = rng.integers(0, len(SHARED), (B, len(SHARED)))  # joint scenario resampling for TW-32 and AM-32
DRAWS_128 = rng.integers(0, len(SCEN["tw128"]), (B, len(SCEN["tw128"])))
COUNTS = np.stack([np.bincount(d, minlength=len(SHARED)) for d in DRAWS]).astype(float)
draws_of = {"tw": DRAWS, "am": DRAWS, "tw128": DRAWS_128}
log(f"{len(twin)} paired games on {len(SHARED)} shared scenarios; TW-128 has {len(g_all['tw128'])} games")
R: dict = {"datasets": {k: {"games": len(g_all[k]), "scenarios": len(SCEN[k]), "positions": len(s_all[k]),
                            "burn_per_turn": BURN[k], "mean_turns": float(g_all[k].total_turns.mean()),
                            "folder": (TW if k != "am" else AM).data.name} for k in NAMES}}

# --------------------------------------------------------------------------- 1. percolation
log("1. percolation")
EVENTS = {"partition": r"Any pocket cut off ($\lambda_2 < 0.01$)", "separated": "Armies fully separated"}
EVENT_TEXT = {"partition": "Any pocket cut off (λ₂ < 0.01)", "separated": "Armies fully separated"}


def first_turns(k: str) -> pd.DataFrame:
    g = g_all[k].set_index("game_id")[["scenario_id", "total_turns", "fire_coverage_final"]].copy()
    s = s_all[k]
    for ev in EVENTS:
        g[ev] = s[s[ev]].groupby("game_id").turn.min()
    return g


def median_crossing(cdf: np.ndarray, grid: np.ndarray) -> float:
    i = int(np.argmax(cdf >= 0.5))
    if cdf[i] < 0.5:
        return np.nan
    return float(grid[i]) if i == 0 else float(np.interp(0.5, cdf[i - 1:i + 1], grid[i - 1:i + 1]))


ev_games = {k: first_turns(k) for k in NAMES}
passage = {}  # (k, ev) -> (grid, per-scenario cumulative counts, games per scenario)
for k in NAMES:
    T = int(g_all[k].total_turns.max())
    grid = np.arange(T + 1) * BURN[k]
    n_per = ev_games[k].groupby("scenario_id").size().reindex(SCEN[k]).to_numpy(float)
    for ev in EVENTS:
        by = np.zeros((len(SCEN[k]), T + 1))
        hit = ev_games[k].dropna(subset=ev)
        np.add.at(by, (np.searchsorted(SCEN[k], hit.scenario_id), hit[ev].astype(int)), 1)
        passage[k, ev] = (grid, by.cumsum(1), n_per)


def p_c(k: str, ev: str, d: np.ndarray | None = None) -> float:
    grid, by, n = passage[k, ev]
    if d is not None:
        by, n = by[d], n[d]
    return median_crossing(by.sum(0) / n.sum(), grid)


thr_rows, pc_boot = [], {}
for k in NAMES:
    for ev in EVENTS:
        pc_boot[k, ev] = np.array([p_c(k, ev, d) for d in draws_of[k]])
        hit = ev_games[k][ev].dropna()
        cov = hit * BURN[k]
        thr_rows.append({"dataset": NAMES[k], "event": EVENT_TEXT[ev], "p_c": p_c(k, ev), "ci_low": percentile_ci(pc_boot[k, ev])[0],
                         "ci_high": percentile_ci(pc_boot[k, ev])[1], "turn_at_p_c": p_c(k, ev) / BURN[k],
                         "games_reaching": len(hit), "share_reaching": len(hit) / len(ev_games[k]),
                         "turn_median": hit.median(), "turn_q25": hit.quantile(0.25), "turn_q75": hit.quantile(0.75),
                         "coverage_mean": cov.mean(), "coverage_median": cov.median(), "coverage_q25": cov.quantile(0.25),
                         "coverage_q75": cov.quantile(0.75)})
thr = pd.DataFrame(thr_rows)
save_table(OUT_CTX, thr, "05_percolation_thresholds", "Percolation thresholds and event-time distributions by ruleset")

# Paired differences on the twin games: coverage at the event and the turn ratio (Amazons / Tribal Wars)
diff_rows = []
for ev in [*EVENTS, "end"]:
    if ev == "end":
        a, t = ev_games["am"].total_turns, ev_games["tw"].total_turns
    else:
        a, t = ev_games["am"][ev], ev_games["tw"][ev]
    both = pd.DataFrame({"am": a, "tw": t}).dropna().join(ev_games["am"].scenario_id)
    sums = both.groupby("scenario_id")[["am", "tw"]].sum().reindex(SHARED).fillna(0).to_numpy()
    cnt = both.groupby("scenario_id").size().reindex(SHARED).fillna(0).to_numpy()
    dcov = (sums[:, 0] * BURN["am"] - sums[:, 1] * BURN["tw"])

    def stats_of(d: np.ndarray | None) -> tuple[float, float, float]:
        sl = slice(None) if d is None else d
        s_am, s_tw, n = sums[sl, 0].sum(), sums[sl, 1].sum(), cnt[sl].sum()
        return s_am / s_tw, dcov[sl].sum() / n, (pc_diff(d) if ev != "end" else np.nan)

    def pc_diff(d: np.ndarray | None) -> float:
        return p_c("am", ev, d) - p_c("tw", ev, d)

    point = stats_of(None)
    boot = np.array([stats_of(d) for d in DRAWS])
    diff_rows.append({"event": EVENT_TEXT.get(ev, "Game end (no legal move)"), "paired_games": len(both),
                      "turn_ratio_am_over_tw": point[0], "ratio_low": percentile_ci(boot[:, 0])[0], "ratio_high": percentile_ci(boot[:, 0])[1],
                      "coverage_diff_am_minus_tw": point[1], "cov_low": percentile_ci(boot[:, 1])[0], "cov_high": percentile_ci(boot[:, 1])[1],
                      "p_c_diff_am_minus_tw": point[2], "pc_low": percentile_ci(boot[:, 2])[0] if ev != "end" else np.nan,
                      "pc_high": percentile_ci(boot[:, 2])[1] if ev != "end" else np.nan})
pdiff = pd.DataFrame(diff_rows)
save_table(OUT_CTX, pdiff, "05_percolation_differences",
           "Paired differences, standard Amazons minus Tribal Wars on the same 32 scenarios (joint scenario bootstrap)")

# Fiedler decay lambda_2 ~ lambda_0 exp(-k p), on each game's own window and on a common p window
fied = {}
for k in NAMES:
    s = s_all[k]
    sm_ = s.pivot_table(index="scenario_id", columns="turn", values="fiedler_value", aggfunc="sum").reindex(SCEN[k]).fillna(0).to_numpy()
    n_ = s.pivot_table(index="scenario_id", columns="turn", values="fiedler_value", aggfunc="size").reindex(SCEN[k]).fillna(0).to_numpy()
    lam = sm_.sum(0) / n_.sum(0)
    below = np.flatnonzero(lam < 0.05)
    fied[k] = {"sum": sm_, "n": n_, "lam": lam, "grid": np.arange(len(lam)) * BURN[k],
               "own_max": (below[0] - 1) * BURN[k] if len(below) else (len(lam) - 1) * BURN[k]}
COMMON_P = min(fied["tw"]["own_max"], fied["am"]["own_max"])


def decay(k: str, pmax: float, d: np.ndarray | None = None) -> tuple[float, float, float]:
    f = fied[k]
    use = f["grid"] <= pmax + 1e-9
    lam = f["lam"][use] if d is None else f["sum"][d][:, use].sum(0) / f["n"][d][:, use].sum(0)
    slope, icpt = np.polyfit(f["grid"][use], np.log(lam), 1)
    res = np.log(lam) - (icpt + slope * f["grid"][use])
    return -slope, float(np.exp(icpt)), 1 - res.var() / np.log(lam).var()


fd_rows, k_boot = [], {}
for k in NAMES:
    for window, pmax in (("own", fied[k]["own_max"]), ("common", COMMON_P)):
        rate, lam0, r2 = decay(k, pmax)
        boot = np.array([decay(k, pmax, d)[0] for d in draws_of[k]])
        k_boot[k, window] = boot
        lo, hi = percentile_ci(boot)
        fd_rows.append({"dataset": NAMES[k], "window": window, "p_max": pmax, "k_per_coverage": rate, "ci_low": lo, "ci_high": hi,
                        "k_per_turn": rate * BURN[k], "lambda0": lam0, "log_r2": r2, "lambda2_at_p0": fied[k]["lam"][0]})
fdec = pd.DataFrame(fd_rows)
dk = k_boot["am", "common"] - k_boot["tw", "common"]
dk_point = decay("am", COMMON_P)[0] - decay("tw", COMMON_P)[0]
rk = k_boot["am", "common"] / k_boot["tw", "common"]
save_table(OUT_CTX, fdec, "05_fiedler_decay", "Exponential decay of the mean Fiedler value with fire coverage")

# Figures: first-passage curves on the turn axis and on the coverage axis
fig, axes = plt.subplots(1, 2, figsize=(12, 4.6), layout="constrained")
for ax, axis in zip(axes, ("turn", "coverage")):
    for k in ("tw", "am"):
        for ev, ls in zip(EVENTS, ("-", "--")):
            grid, by, n = passage[k, ev]
            x = grid if axis == "coverage" else grid / BURN[k]
            band = np.percentile([by[d].sum(0) / n[d].sum() for d in DRAWS], [2.5, 97.5], axis=0)
            ax.fill_between(x, *band, color=COLOR[k], alpha=0.15, lw=0)
            pc = p_c(k, ev)
            ax.plot(x, by.sum(0) / n.sum(), color=COLOR[k], ls=ls, label=f"{NAMES[k]}: {EVENTS[ev]}")
            ax.plot(pc if axis == "coverage" else pc / BURN[k], 0.5, "o", ms=7, color=COLOR[k], mec="white", mew=1.2, zorder=5)
    ax.axhline(0.5, color=MUTED, lw=0.8)
    ax.set(xlabel="Turn" if axis == "turn" else "Fire coverage p", ylabel="Share of games with the event", ylim=(0, 1.02),
           xlim=(0, 92 if axis == "turn" else 0.92))
    ax.set_title("On the turn axis" if axis == "turn" else "On the fire-coverage axis")
handles, labels = axes[0].get_legend_handles_labels()
fig.legend(handles, labels, loc="outside lower center", ncol=2, fontsize=8)
save_figure(OUT_CTX, fig, "05_percolation_curves")

fig, axes = plt.subplots(1, 2, figsize=(12, 4.4), layout="constrained")
for k in ("tw", "am"):
    f = fied[k]
    q = s_all[k].groupby("turn").fiedler_value.quantile([0.25, 0.75]).unstack()
    axes[0].fill_between(q.index * BURN[k], q[0.25], q[0.75], color=COLOR[k], alpha=0.15, lw=0)
    axes[0].plot(f["grid"], f["lam"], color=COLOR[k], label=f"{NAMES[k]} (mean, middle 50%)")
    use = f["grid"] <= COMMON_P + 1e-9
    rate, lam0, r2 = decay(k, COMMON_P)
    axes[1].plot(f["grid"][use], f["lam"][use], "o", ms=4, color=COLOR[k], label=f"{NAMES[k]}")
    axes[1].plot(f["grid"][use], lam0 * np.exp(-rate * f["grid"][use]), color=COLOR[k], lw=1.2,
                 label=rf"fit ${lam0:.2f}\,e^{{-{rate:.1f}p}}$, $R^2$ = {r2:.3f}")
axes[0].set(xlabel="Fire coverage p", ylabel=r"Fiedler value $\lambda_2$", xlim=(0, 0.6), ylim=(0, None))
axes[0].set_title("Algebraic connectivity against fire coverage")
axes[0].legend()
axes[1].set(xlabel="Fire coverage p", ylabel=r"Mean $\lambda_2$ (log scale)", yscale="log")
axes[1].set_title(f"Exponential fits on the common window p ≤ {COMMON_P:.2f}")
axes[1].legend(fontsize=8)
save_figure(OUT_CTX, fig, "05_fiedler_decay")

fig, axes = plt.subplots(1, 2, figsize=(12, 4), layout="constrained")
for ax, ev in zip(axes, EVENTS):
    bins = np.arange(0, 0.92, 0.02)
    for k in ("tw", "am"):
        cov = ev_games[k][ev].dropna() * BURN[k]
        ax.hist(cov, bins=bins, histtype="step", lw=1.8, density=True, color=COLOR[k],
                label=f"{NAMES[k]} (median {cov.median():.2f})")
    ax.set(xlabel="Fire coverage at the event", ylabel="Density")
    ax.set_title(EVENTS[ev])
    ax.legend(fontsize=8)
save_figure(OUT_CTX, fig, "05_event_distributions")
R["percolation"] = {"thresholds": thr.to_dict("records"), "paired": pdiff.to_dict("records"), "fiedler": fdec.to_dict("records"),
                    "common_window": COMMON_P, "k_diff_common": dk_point, "k_diff_ci": percentile_ci(dk),
                    "k_ratio_common": decay("am", COMMON_P)[0] / decay("tw", COMMON_P)[0], "k_ratio_ci": percentile_ci(rk)}

# --------------------------------------------------------------------------- 2. phase transition on the coverage scale
log("2. phase transition")
PT = ["voronoi_king_margin", "voronoi_queen_margin", "mobility_diff"]
PT_LABEL = {"voronoi_king_margin": "Voronoi king margin", "voronoi_queen_margin": "Voronoi queen margin", "mobility_diff": "Mobility diff"}
MIN_N, MAX_VIF, REDUNDANT_VIF, MIN_VARYING = 500, 10, 1000, 100
B_PT = min(200, B)


def standardize(d: pd.DataFrame, cols: list[str]) -> np.ndarray:
    x = d[cols].to_numpy(float)
    return np.column_stack([np.ones(len(d)), (x - x.mean(0)) / x.std(0)])


def vif_of(X: np.ndarray) -> float:
    r = np.atleast_2d(np.corrcoef(X[:, 1:], rowvar=False))
    return float(np.diag(np.linalg.inv(r)).max()) if np.linalg.matrix_rank(r, tol=1e-9) == len(r) else np.inf


def phase(k: str, boot: bool) -> tuple[pd.DataFrame, pd.DataFrame, dict, dict]:
    s = s_all[k][~s_all[k].terminal]
    rows, coefs, bb, br = [], [], {}, {}
    for turn in range(1, round(0.9 / BURN[k]) + 1):
        d = s[s.turn == turn]
        y = d.white_win.to_numpy(float)
        row = {"dataset": NAMES[k], "turn": turn, "fire_coverage": turn * BURN[k], "n": len(d)}
        cols = [c for c in PT if len(d) and (d[c] != d[c].mode()[0]).sum() >= MIN_VARYING]
        if len(cols) < len(PT) or min(y.sum(), len(y) - y.sum()) < 10 * (len(PT) + 1):
            rows.append({**row, "reliable": False})
            continue
        X = standardize(d, cols)
        vif = vif_of(X)
        if vif > REDUNDANT_VIF:
            cols.remove("voronoi_king_margin")
            X = standardize(d, cols)
        if not logit_fit(X, y)[2]:
            rows.append({**row, "max_vif": vif, "reliable": False})
            continue
        groups = pd.Categorical(d.scenario_id, categories=SCEN[k]).codes
        m = sm.Logit(y, X).fit(disp=0, maxiter=200, cov_type="cluster", cov_kwds={"groups": groups})
        ll_t = ll_0 = 0.0
        for tr, te in GroupKFold(5).split(X, y, groups):
            b = logit_fit(X[tr], y[tr])[0]
            eta = X[te] @ b
            ll_t += np.sum(y[te] * eta - np.logaddexp(0, eta))
            p0 = y[tr].mean()
            ll_0 += np.sum(y[te] * np.log(p0) + (1 - y[te]) * np.log(1 - p0))
        reliable = bool(m.mle_retvals["converged"] and len(d) >= MIN_N)
        ok = reliable and vif < MAX_VIF
        rows.append({**row, "max_vif": vif, "mcfadden_r2": m.prsquared, "cv_mcfadden_r2": 1 - ll_t / ll_0, "reliable": reliable,
                     "weights_identified": ok})
        ci = m.conf_int()
        for j, c in enumerate(cols, start=1):
            coefs.append({"dataset": NAMES[k], "turn": turn, "fire_coverage": turn * BURN[k], "feature": c, "beta": m.params[j],
                          "ci_low": ci[j, 0], "ci_high": ci[j, 1], "p_value": m.pvalues[j], "identified": ok})
        if boot and reliable:
            b_ = np.full((B_PT, len(PT)), np.nan)
            r_ = np.full(B_PT, np.nan)
            where = [PT.index(c) for c in cols]
            for i, w in enumerate(COUNTS[:B_PT]):
                ww = w[groups]
                if ww.sum() == 0:
                    continue
                beta, ll, _ = logit_fit(X, y, ww)
                p0 = (ww * y).sum() / ww.sum()
                if 0 < p0 < 1:
                    r_[i] = 1 - ll / np.sum(ww * (y * np.log(p0) + (1 - y) * np.log(1 - p0)))
                if ok:
                    b_[i, where] = beta[1:]
            bb[turn], br[turn] = b_, r_
    return pd.DataFrame(rows), pd.DataFrame(coefs), bb, br


fits, coefs, bbeta, br2 = {}, {}, {}, {}
for k in ("tw", "am", "tw128"):
    fits[k], coefs[k], bbeta[k], br2[k] = phase(k, boot=k != "tw128")
    log(f"   {NAMES[k]}: {int(fits[k].reliable.sum())} reliable turns")
fit_all = pd.concat(fits.values(), ignore_index=True)
coef_all = pd.concat(coefs.values(), ignore_index=True)
save_table(OUT_CTX, fit_all, "05_phase_fit_by_turn", "Turn-by-turn logistic fit (3 features), terminal positions excluded")
save_table(OUT_CTX, coef_all, "05_phase_weights_by_turn", "Standardized weights by turn and fire coverage, scenario-clustered errors")


def crossing(r2: np.ndarray, p: np.ndarray, level: float) -> float:
    """First fire coverage where the 2-turn moving average of R^2 reaches `level` (linear interpolation)."""
    sm2 = pd.Series(r2).rolling(2).mean().to_numpy()
    idx = np.flatnonzero(sm2 >= level)
    if not len(idx):
        return np.nan
    i = idx[0]
    return float(p[i]) if i == 0 or np.isnan(sm2[i - 1]) else float(np.interp(level, sm2[i - 1:i + 1], p[i - 1:i + 1]))


def r2_series(k: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    f = fits[k][fits[k].reliable].set_index("turn")
    turns = np.arange(1, int(f.index.max()) + 1)
    r2 = f.mcfadden_r2.reindex(turns).to_numpy()
    boot = np.stack([br2[k].get(t, np.full(B_PT, np.nan)) for t in turns], axis=1) if br2[k] else None
    return turns, r2, boot


LEVELS = (0.25, 0.5, 0.75)
land_rows, land = [], {}
series = {k: r2_series(k) for k in ("tw", "am", "tw128")}
for lvl in LEVELS:
    vals = {}
    for k in ("tw", "am"):
        turns, r2, boot = series[k]
        vals[k] = (crossing(r2, turns * BURN[k], lvl), np.array([crossing(b, turns * BURN[k], lvl) for b in boot]))
    t128 = crossing(series["tw128"][1], series["tw128"][0] * BURN["tw128"], lvl)
    reach = {k: float(np.mean(np.isfinite(vals[k][1]))) for k in vals}
    for k in vals:  # a level the point curve never reaches gets no interval (the draws that reach it are a biased subset)
        if not np.isfinite(vals[k][0]):
            vals[k] = (np.nan, np.full(len(vals[k][1]), np.nan))
    dp = vals["am"][1] - vals["tw"][1]
    ratio = (vals["am"][1] / BURN["am"]) / (vals["tw"][1] / BURN["tw"])
    land[lvl] = {"tw": vals["tw"][0], "am": vals["am"][0], "dp": vals["am"][0] - vals["tw"][0], "dp_ci": percentile_ci(dp),
                 "ratio": (vals["am"][0] / BURN["am"]) / (vals["tw"][0] / BURN["tw"]), "ratio_ci": percentile_ci(ratio)}
    land_rows.append({"r2_level": lvl, "p_tw32": vals["tw"][0], "p_tw32_low": percentile_ci(vals["tw"][1])[0], "p_tw32_high": percentile_ci(vals["tw"][1])[1],
                      "p_am32": vals["am"][0], "p_am32_low": percentile_ci(vals["am"][1])[0], "p_am32_high": percentile_ci(vals["am"][1])[1],
                      "p_tw128": t128, "turn_tw32": vals["tw"][0] / BURN["tw"], "turn_am32": vals["am"][0] / BURN["am"],
                      "p_diff_am_minus_tw": land[lvl]["dp"], "p_diff_low": land[lvl]["dp_ci"][0], "p_diff_high": land[lvl]["dp_ci"][1],
                      "turn_ratio": land[lvl]["ratio"], "ratio_low": land[lvl]["ratio_ci"][0], "ratio_high": land[lvl]["ratio_ci"][1],
                      "draws_reaching_tw32": reach["tw"], "draws_reaching_am32": reach["am"]})
landmarks = pd.DataFrame(land_rows)
r2_peak = {}
for k in ("tw", "am", "tw128"):
    turns, r2, _ = series[k]
    sm2 = pd.Series(r2, index=turns).rolling(2).mean()
    n_at = fits[k].set_index("turn").n
    r2_peak[k] = {"r2": float(sm2.max()), "turn": int(sm2.idxmax()), "p": float(sm2.idxmax() * BURN[k]), "n": int(n_at[sm2.idxmax()]),
                  "games": len(g_all[k])}
save_table(OUT_CTX, landmarks, "05_phase_landmarks", "Fire coverage at which McFadden R^2 (2-turn average) reaches each level")

# Alignment of beta(p): compare Tribal Wars turn t with Amazons turn 2t (same p) and with Amazons turn t (same turn)
beta_of = {k: coefs[k][coefs[k].identified].pivot(index="turn", columns="feature", values="beta") for k in ("tw", "am")}
r2_of = {k: fits[k][fits[k].reliable].set_index("turn").mcfadden_r2 for k in ("tw", "am")}
T_STAR = [t for t in beta_of["tw"].index if t in beta_of["am"].index and 2 * t in beta_of["am"].index]
T_R2 = [t for t in r2_of["tw"].index if t in r2_of["am"].index and 2 * t in r2_of["am"].index]


def mismatch(tw: dict, am: dict, ts: list[int]) -> tuple[float, float]:
    """Mean |TW(t) - AM(2t)| (same coverage) and mean |TW(t) - AM(t)| (same turn)."""
    a = np.array([[tw[t], am[2 * t], am[t]] for t in ts], float)
    return float(np.nanmean(np.abs(a[:, 0] - a[:, 1]))), float(np.nanmean(np.abs(a[:, 0] - a[:, 2])))


align_rows = []
for f in [*PT, "mcfadden_r2"]:
    if f == "mcfadden_r2":
        ts, tw, am = T_R2, r2_of["tw"].to_dict(), r2_of["am"].to_dict()
        btw = {t: br2["tw"][t] for t in ts}
        bam = {t: br2["am"][t] for t in {*ts, *[2 * t for t in ts]}}
    else:
        if f not in beta_of["tw"] or f not in beta_of["am"]:
            continue
        ts = [t for t in T_STAR if np.isfinite(beta_of["tw"].at[t, f]) and np.isfinite(beta_of["am"].at[t, f]) and np.isfinite(beta_of["am"].at[2 * t, f])]
        tw, am = beta_of["tw"][f].to_dict(), beta_of["am"][f].to_dict()
        j = PT.index(f)
        btw = {t: bbeta["tw"][t][:, j] for t in ts}
        bam = {t: bbeta["am"][t][:, j] for t in {*ts, *[2 * t for t in ts]}}
    if not ts:
        continue
    same_p, same_t = mismatch(tw, am, ts)
    boot = np.array([mismatch({t: btw[t][i] for t in ts}, {t: v[i] for t, v in bam.items()}, ts) for i in range(B_PT)])
    gain = boot[:, 1] - boot[:, 0]
    align_rows.append({"quantity": PT_LABEL.get(f, "McFadden R²"), "tw_turns": f"{min(ts)}–{max(ts)}", "points": len(ts),
                       "mismatch_same_coverage": same_p, "mismatch_same_turn": same_t, "improvement": same_t - same_p,
                       "improvement_low": percentile_ci(gain)[0], "improvement_high": percentile_ci(gain)[1]})
align = pd.DataFrame(align_rows)
save_table(OUT_CTX, align, "05_phase_alignment",
           "Mean absolute mismatch of beta(t) and R^2(t) between rulesets: aligned by fire coverage vs by turn")

# Dominant feature by coverage
dom = {}
for k in ("tw", "am"):
    c = coefs[k][coefs[k].identified].assign(a=lambda d: d.beta.abs())
    top = c.sort_values("a").groupby("turn").tail(1).sort_values("turn")
    dom[k] = [{"from_p": float(d.fire_coverage.iloc[0]), "to_p": float(d.fire_coverage.iloc[-1]), "feature": d.feature.iloc[0]}
              for _, d in top.groupby((top.feature != top.feature.shift()).cumsum())]
peaks = []
for k in ("tw", "am"):
    for f, d in coefs[k][coefs[k].identified].groupby("feature"):
        top = d.loc[d.beta.abs().idxmax()]
        peaks.append({"dataset": NAMES[k], "feature": f, "peak_p": top.fire_coverage, "peak_turn": int(top.turn), "beta": top.beta,
                      "ci_low": top.ci_low, "ci_high": top.ci_high, "identified_up_to_p": d.fire_coverage.max()})
peaks = pd.DataFrame(peaks)
save_table(OUT_CTX, peaks, "05_phase_peaks", "Peak standardized weight per feature and ruleset (identified turns only)")

fig, axes = plt.subplots(1, 3, figsize=(14, 4.2), sharey=True, layout="constrained")
for ax, f in zip(axes, PT):
    for k in ("tw", "am"):
        d = coefs[k][(coefs[k].feature == f) & coefs[k].identified]
        ax.plot(d.fire_coverage, d.beta, color=COLOR[k], label=NAMES[k])
        ax.fill_between(d.fire_coverage, d.ci_low, d.ci_high, color=COLOR[k], alpha=0.15, lw=0)
    ax.axhline(0, color=MUTED, lw=0.8)
    ax.set(xlabel="Fire coverage p", title=PT_LABEL[f])
axes[0].set_ylabel(r"Standardized weight $\beta_i(p)$, 95% CI")
axes[0].legend(loc="upper left")
save_figure(OUT_CTX, fig, "05_phase_weights")

fig, axes = plt.subplots(1, 2, figsize=(12, 4.2), sharey=True, layout="constrained")
for ax, axis in zip(axes, ("turn", "coverage")):
    for k in ("tw", "am"):
        f = fits[k][fits[k].reliable]
        x = f.turn if axis == "turn" else f.fire_coverage
        ax.plot(x, f.mcfadden_r2, color=COLOR[k], label=NAMES[k])
        mid = land[0.5][k]
        if np.isfinite(mid):
            ax.plot(mid / BURN[k] if axis == "turn" else mid, 0.5, "o", ms=7, color=COLOR[k], mec="white", mew=1.2, zorder=5)
    ax.axhline(0.5, color=MUTED, lw=0.8)
    ax.set(xlabel="Turn" if axis == "turn" else "Fire coverage p", ylim=(0, 1))
    ax.set_title("R² against turn" if axis == "turn" else "R² against fire coverage")
axes[0].set_ylabel("McFadden's $R^2$ (in-sample)")
axes[0].legend(loc="upper left")
save_figure(OUT_CTX, fig, "05_phase_r2")
R["phase"] = {"landmarks": land, "r2_peak": r2_peak, "alignment": align.to_dict("records"), "dominant": dom, "peaks": peaks.to_dict("records"),
              "reliable_turns": {k: [int(fits[k][fits[k].reliable].turn.min()), int(fits[k][fits[k].reliable].turn.max())] for k in fits},
              "identified_turns": {k: [int(beta_of[k].index.min()), int(beta_of[k].index.max())] for k in beta_of}}

# --------------------------------------------------------------------------- 3. opening geometry
log("3. opening geometry")
sc = load_scenarios(AM)


def hull_area(squares: list[str]) -> float:
    try:
        return float(ConvexHull(np.array([square(q) for q in squares], float)).volume)
    except QhullError:
        return 0.0


sc["centroid_diff"] = sc.centroid_distance_white - sc.centroid_distance_black
sc["hull_diff"] = sc.board_white.map(hull_area) - sc.board_black.map(hull_area)
GEO = ["centroid_diff", "hull_diff", "symmetry_index"]
GEO_LABEL = {"centroid_diff": "Centroid distance (W − B)", "hull_diff": "Convex hull area (W − B)", "symmetry_index": "Symmetry index"}
score = {k: g_all[k].groupby("scenario_id").white_win.mean() for k in NAMES}
geo_rows = []


def ols_rows(label: str, y: pd.Series, d: pd.DataFrame) -> None:
    z = (d[GEO] - d[GEO].mean()) / d[GEO].std()
    X = sm.add_constant(z)
    for name, cols in [("univariate", [f]) for f in GEO] + [("multivariate", GEO)]:
        m = sm.OLS(y.to_numpy(), X[["const", *cols]]).fit(cov_type="HC3")
        ci = np.asarray(m.conf_int())
        for j, f in enumerate(cols, start=1):
            geo_rows.append({"dataset": label, "model": name, "term": f, "slope_per_sd": m.params.iloc[j], "ci_low": ci[j, 0],
                             "ci_high": ci[j, 1], "p_value": m.pvalues.iloc[j], "n_scenarios": len(d), "r2": m.rsquared})


for k in ("tw128", "tw", "am"):
    d = sc[sc.scenario_id.isin(SCEN[k])].set_index("scenario_id").loc[SCEN[k]]
    ols_rows(NAMES[k], score[k].loc[SCEN[k]], d)
d32 = sc.set_index("scenario_id").loc[SHARED]
ols_rows("Difference AM − TW (paired)", score["am"].loc[SHARED] - score["tw"].loc[SHARED], d32)
geo = pd.DataFrame(geo_rows)
save_table(OUT_CTX, geo, "05_geometry_slopes", "Opening-geometry slopes on White's paired-swap score, per SD (HC3 errors)")

wr_point = (g_all["am"].white_win.mean(), g_all["tw"].white_win.mean())
ws_am = g_all["am"].groupby("scenario_id").white_win.agg(["sum", "size"]).reindex(SHARED).to_numpy()
ws_tw = g_all["tw"].groupby("scenario_id").white_win.agg(["sum", "size"]).reindex(SHARED).to_numpy()
wr_boot = np.array([(ws_am[d, 0].sum() / ws_am[d, 1].sum(), ws_tw[d, 0].sum() / ws_tw[d, 1].sum()) for d in DRAWS])
rho_sc = stats.spearmanr(score["tw"].loc[SHARED], score["am"].loc[SHARED])
r_sc = stats.pearsonr(score["tw"].loc[SHARED], score["am"].loc[SHARED])

# D4-pooled positional heatmaps (as in 02): win rate of the side starting on a square, first move removed
occ_all = {}
for k in NAMES:
    d = sc.set_index("scenario_id").loc[SCEN[k]]
    occ = np.zeros((len(d), 2, SIZE, SIZE))
    for i, r in enumerate(d.itertuples()):
        for side, squares in enumerate((r.board_white, r.board_black)):
            for q in squares:
                occ[i, side][square(q)] = 1
    sym = np.mean([np.rot90(o, kk, axes=(2, 3)) for o in (occ, occ[..., ::-1]) for kk in range(4)], axis=0)
    occ_all[k] = (sym[:, 0] - sym[:, 1], sym.sum((0, 1)))


def heat(k: str, s_: np.ndarray) -> np.ndarray:
    signed, w = occ_all[k]
    with np.errstate(invalid="ignore", divide="ignore"):
        return 0.5 + np.tensordot(s_ - s_.mean(), signed, axes=(0, 0)) / w


def spread(k: str, h: np.ndarray) -> float:
    w = occ_all[k][1]
    return float(np.nansum(w * (h - 0.5) ** 2) / w.sum())


heats, heat_p = {}, {}
for k in NAMES:
    s_ = score[k].loc[SCEN[k]].to_numpy()
    heats[k] = heat(k, s_)
    null = np.array([spread(k, heat(k, rng.permutation(s_))) for _ in range(B)])
    heat_p[k] = float((1 + (null >= spread(k, heats[k])).sum()) / (1 + B))
mask = np.isfinite(heats["tw"]) & np.isfinite(heats["am"])
w_cells = occ_all["am"][1][mask]
map_r = float(np.corrcoef(heats["tw"][mask], heats["am"][mask])[0, 1])
map_r_w = float(np.cov(heats["tw"][mask], heats["am"][mask], aweights=w_cells)[0, 1]
                / np.sqrt(np.cov(heats["tw"][mask], aweights=w_cells) * np.cov(heats["am"][mask], aweights=w_cells)))
s_tw, s_am = score["tw"].loc[SHARED].to_numpy(), score["am"].loc[SHARED].to_numpy()
map_null = []
for _ in range(B):
    perm = rng.permutation(len(SHARED))  # break the scenario link between the two games, keep each game's scores
    a, b = heat("tw", s_tw), heat("am", s_am[perm])
    map_null.append(np.corrcoef(a[mask], b[mask])[0, 1])
map_p = float((1 + (np.abs(map_null) >= abs(map_r)).sum()) / (1 + B))

lim = max(float(np.nanmax(np.abs(h - 0.5))) for h in heats.values())
fig, axes = plt.subplots(1, 3, figsize=(16, 5.4), layout="constrained")
files = list("abcdefghij")
for ax, k in zip(axes, ("tw128", "tw", "am")):
    h = heats[k]
    im = ax.pcolormesh(np.ma.masked_invalid(h) * 100, cmap=DIVERGING, vmin=50 - lim * 100, vmax=50 + lim * 100, edgecolors="white", linewidth=1.5)
    for r in range(SIZE):
        for c in range(SIZE):
            if np.isfinite(h[r, c]):
                ax.text(c + 0.5, r + 0.5, f"{h[r, c] * 100:.0f}", ha="center", va="center", fontsize=7.5, color=INK)
    ax.set(xticks=np.arange(SIZE) + 0.5, yticks=np.arange(SIZE) + 0.5, xticklabels=files, yticklabels=range(1, SIZE + 1), aspect="equal")
    ax.tick_params(length=0)
    ax.grid(False)
    for sp in ax.spines.values():
        sp.set_visible(False)
    ax.set_title(f"{NAMES[k]}\npermutation p = {heat_p[k]:.3f}")
fig.colorbar(im, ax=axes, shrink=0.8, label="Win rate of the side starting here (%), first move removed, pooled over symmetries")
fig.suptitle(f"Positional win rates; matched maps correlate r = {map_r:.2f} (scenario-permutation p = {map_p:.3f})", x=0.02, ha="left",
             fontweight="bold")
save_figure(OUT_CTX, fig, "05_positional_heatmaps")

fig, axes = plt.subplots(1, 4, figsize=(17, 4), layout="constrained")
for ax, f in zip(axes, GEO):
    for k in ("tw", "am"):
        x, y = d32[f], score[k].loc[SHARED] * 100
        ax.scatter(x, y, s=22, color=COLOR[k], alpha=0.7, edgecolor="white", linewidth=0.5, label=NAMES[k])
        b = np.polyfit(x, y, 1)
        xs = np.array([x.min(), x.max()])
        ax.plot(xs, np.polyval(b, xs), color=COLOR[k], lw=1.4)
    pd_ = geo[(geo.dataset == "Difference AM − TW (paired)") & (geo.model == "univariate") & (geo.term == f)].p_value.iloc[0]
    ax.set(xlabel=GEO_LABEL[f], title=f"slope difference p = {pd_:.2g}")
axes[0].set_ylabel("White score, paired swaps (%)")
axes[0].legend(fontsize=8)
ax = axes[3]
ax.scatter(s_tw * 100, s_am * 100, s=26, color=INK, alpha=0.7, edgecolor="white", linewidth=0.5)
ax.plot([20, 80], [20, 80], color=MUTED, lw=0.8)
ax.set(xlabel="White score, Tribal Wars (%)", ylabel="White score, Amazons (%)", title=f"Same scenario: Spearman ρ = {rho_sc.statistic:.2f} (p = {rho_sc.pvalue:.2g})")
save_figure(OUT_CTX, fig, "05_geometry_slopes")
R["geometry"] = {"slopes": geo.to_dict("records"), "white_rate_am": wr_point[0], "white_rate_tw32": wr_point[1],
                 "white_rate_am_ci": percentile_ci(wr_boot[:, 0]), "white_rate_tw32_ci": percentile_ci(wr_boot[:, 1]),
                 "white_rate_diff": wr_point[0] - wr_point[1], "white_rate_diff_ci": percentile_ci(wr_boot[:, 0] - wr_boot[:, 1]),
                 "white_rate_tw128": g_all["tw128"].white_win.mean(),
                 "scenario_score_spearman": rho_sc.statistic, "scenario_score_spearman_p": rho_sc.pvalue,
                 "scenario_score_pearson": r_sc.statistic, "scenario_score_pearson_p": r_sc.pvalue,
                 "heatmap_p": heat_p, "map_r": map_r, "map_r_weighted": map_r_w, "map_p": map_p,
                 "score_sd": {k: float(score[k].std()) for k in NAMES}}

# --------------------------------------------------------------------------- 4. agent rankings
log("4. agent rankings")
ELO = 400 / np.log(10)
AGENTS = sorted(TW.config["agents"])
if sorted(AM.config["agents"]) != AGENTS:
    raise SystemExit("the two datasets use different agents")
KA = len(AGENTS)
aidx = {a: i for i, a in enumerate(AGENTS)}
CELLS = [(i, j) for i in range(KA) for j in range(KA) if i != j]
cell_of = {c: n for n, c in enumerate(CELLS)}
XBT = np.zeros((len(CELLS), KA + 1))
for n, (i, j) in enumerate(CELLS):
    XBT[n, [i, j, KA]] = 1, -1, 1


def bt_tables(k: str) -> tuple[np.ndarray, np.ndarray]:
    g = g_all[k]
    w, n = np.zeros((len(SCEN[k]), len(CELLS))), np.zeros((len(SCEN[k]), len(CELLS)))
    si = np.searchsorted(SCEN[k], g.scenario_id)
    ci = np.array([cell_of[aidx[a], aidx[b]] for a, b in zip(g.agent_white, g.agent_black)])
    np.add.at(w, (si, ci), g.white_win)
    np.add.at(n, (si, ci), 1)
    return w, n


def bt_fit(w: np.ndarray, n: np.ndarray) -> np.ndarray:
    beta, _, ok = logit_fit(XBT, w / n, n)
    if not ok:
        raise RuntimeError("Bradley-Terry fit did not converge")
    beta[:KA] -= beta[:KA].mean()
    return beta * ELO


def pair_scores(w: np.ndarray, n: np.ndarray) -> np.ndarray:
    """Row agent's score against column agent over both colours, for the 36 pairs i < j."""
    return np.array([(w[cell_of[i, j]] + n[cell_of[j, i]] - w[cell_of[j, i]]) / (n[cell_of[i, j]] + n[cell_of[j, i]])
                     for i in range(KA) for j in range(i + 1, KA)])


tabs = {k: bt_tables(k) for k in NAMES}
elo = {k: bt_fit(tabs[k][0].sum(0), tabs[k][1].sum(0)) for k in NAMES}
eboot = {k: np.stack([bt_fit(tabs[k][0][d].sum(0), tabs[k][1][d].sum(0)) for d in draws_of[k]]) for k in NAMES}
PERMS = np.array(list(itertools.permutations(range(KA))), dtype=np.int8)


def ranks(x: np.ndarray) -> np.ndarray:
    return stats.rankdata(-np.asarray(x))


def spearman_exact(x: np.ndarray, y: np.ndarray) -> tuple[float, float]:
    """Spearman rho with the exact two-sided permutation p-value (all 9! orderings, no ties)."""
    rx, ry = ranks(x) - 1, ranks(y) - 1
    rho = 1 - 6 * np.sum((rx - ry) ** 2) / (KA * (KA**2 - 1))
    null = 1 - 6 * ((rx[PERMS] - ry) ** 2).sum(1) / (KA * (KA**2 - 1))
    return float(rho), float(np.mean(np.abs(null) >= abs(rho) - 1e-12))


corr_rows = []
for a, b in (("tw", "am"), ("tw128", "am"), ("tw128", "tw")):
    x, y = elo[a][:KA], elo[b][:KA]
    rho, p_rho = spearman_exact(x, y)
    tau = stats.kendalltau(x, y, method="exact")
    row = {"comparison": f"{NAMES[a]} vs {NAMES[b]}", "spearman_rho": rho, "spearman_p_exact": p_rho, "kendall_tau": tau.statistic,
           "kendall_p_exact": tau.pvalue, "elo_pearson_r": float(np.corrcoef(x, y)[0, 1])}
    ps_a, ps_b = pair_scores(*(t.sum(0) for t in tabs[a])), pair_scores(*(t.sum(0) for t in tabs[b]))
    row["pairwise_score_r"] = float(np.corrcoef(ps_a, ps_b)[0, 1])
    row["pairwise_same_winner"] = float(np.mean(np.sign(ps_a - 0.5) == np.sign(ps_b - 0.5)))
    if (a, b) == ("tw", "am"):  # joint bootstrap is only defined on the shared scenarios
        bs = np.array([(stats.spearmanr(eboot["tw"][i, :KA], eboot["am"][i, :KA]).statistic,
                        stats.kendalltau(eboot["tw"][i, :KA], eboot["am"][i, :KA]).statistic) for i in range(B)])
        row |= {"rho_low": percentile_ci(bs[:, 0])[0], "rho_high": percentile_ci(bs[:, 0])[1],
                "tau_low": percentile_ci(bs[:, 1])[0], "tau_high": percentile_ci(bs[:, 1])[1]}
    corr_rows.append(row)
corr = pd.DataFrame(corr_rows)
save_table(OUT_CTX, corr, "05_rank_correlations", "Rank correlation of Bradley-Terry Elo across rulesets (exact p-values)")

delta = eboot["am"][:, :KA] - eboot["tw"][:, :KA]
order = np.argsort(-elo["tw"][:KA])
elo_rows = [{"agent": AGENTS[i], "elo_tw128": 1500 + elo["tw128"][i], "elo_tw32": 1500 + elo["tw"][i],
             "tw32_low": 1500 + percentile_ci(eboot["tw"][:, i])[0], "tw32_high": 1500 + percentile_ci(eboot["tw"][:, i])[1],
             "elo_am32": 1500 + elo["am"][i], "am32_low": 1500 + percentile_ci(eboot["am"][:, i])[0], "am32_high": 1500 + percentile_ci(eboot["am"][:, i])[1],
             "delta_am_minus_tw32": elo["am"][i] - elo["tw"][i], "delta_low": percentile_ci(delta[:, i])[0], "delta_high": percentile_ci(delta[:, i])[1],
             "rank_tw128": int(ranks(elo["tw128"][:KA])[i]), "rank_tw32": int(ranks(elo["tw"][:KA])[i]), "rank_am32": int(ranks(elo["am"][:KA])[i])}
            for i in order]
elo_tab = pd.DataFrame(elo_rows)
elo_tab["delta_significant"] = (elo_tab.delta_low > 0) | (elo_tab.delta_high < 0)
save_table(OUT_CTX, elo_tab, "05_elo_comparison", "Bradley-Terry Elo by ruleset; delta = Amazons minus Tribal Wars on the shared scenarios")
first_move = {k: (elo[k][KA], *percentile_ci(eboot[k][:, KA])) for k in NAMES}
spread_ = {k: float(elo[k][:KA].max() - elo[k][:KA].min()) for k in NAMES}

fig, axes = plt.subplots(1, 2, figsize=(13, 5.2), layout="constrained", gridspec_kw={"width_ratios": [1.25, 1]})
ax = axes[0]
x, y = 1500 + elo["tw"][:KA], 1500 + elo["am"][:KA]
xe = np.abs(np.array([percentile_ci(eboot["tw"][:, i]) for i in range(KA)]).T + 1500 - x)
ye = np.abs(np.array([percentile_ci(eboot["am"][:, i]) for i in range(KA)]).T + 1500 - y)
ax.errorbar(x, y, xerr=xe, yerr=ye, fmt="o", ms=7, color=SERIES[0], ecolor=SERIES[0], elinewidth=1, mec="white", mew=1.2, capsize=0)
lo_, hi_ = min(x.min(), y.min()) - 60, max(x.max(), y.max()) + 60
ax.plot([lo_, hi_], [lo_, hi_], color=MUTED, lw=0.8)
placed: list[int] = []
for i in np.argsort(-y):  # stack labels of agents whose points sit close together
    near = sum(abs(x[i] - x[j]) < 70 and abs(y[i] - y[j]) < 40 for j in placed)
    placed.append(i)
    ax.annotate(AGENTS[i], (x[i], y[i]), xytext=(8, 4 - 12 * near), textcoords="offset points", fontsize=8, color=INK,
                arrowprops={"arrowstyle": "-", "color": MUTED, "lw": 0.5} if near else None)
c0 = corr.iloc[0]
ax.set(xlabel="Elo, Tribal Wars (matched 32 scenarios)", ylabel="Elo, standard Amazons (32 scenarios)", xlim=(lo_, hi_), ylim=(lo_, hi_),
       title=f"Spearman ρ = {c0.spearman_rho:.2f}, Kendall τ = {c0.kendall_tau:.2f} (95% CI)")
ax = axes[1]
r_tw, r_am = ranks(elo["tw"][:KA]), ranks(elo["am"][:KA])
for i in range(KA):
    moved = r_tw[i] != r_am[i]
    ax.plot([0, 1], [r_tw[i], r_am[i]], "-o", color=SERIES[1] if moved else SERIES[0], lw=1.6, ms=6, mec="white")
    ax.text(-0.04, r_tw[i], AGENTS[i], ha="right", va="center", fontsize=8.5)
    ax.text(1.04, r_am[i], AGENTS[i], ha="left", va="center", fontsize=8.5)
ax.set(xlim=(-0.75, 1.75), ylim=(KA + 0.5, 0.5), xticks=[0, 1], xticklabels=["Tribal Wars", "Amazons"], yticks=range(1, KA + 1),
       ylabel="Rank", title="Rank changes (orange = moved)")
ax.grid(axis="x", visible=False)
save_figure(OUT_CTX, fig, "05_elo_comparison")
R["rankings"] = {"elo": elo_tab.to_dict("records"), "correlations": corr.to_dict("records"), "first_move_elo": first_move, "elo_spread": spread_}
save_results(OUT_CTX, "05_cross_game", R)
log("tables, figures and results written")

# --------------------------------------------------------------------------- report


def md(df: pd.DataFrame) -> str:
    rows = [list(df.columns), ["---"] * df.shape[1], *[[fmt(v) for v in r] for r in df.itertuples(index=False)]]
    return "\n".join("| " + " | ".join(str(x).replace("|", "\\|") for x in r) + " |" for r in rows)


def ci(lo: float, hi: float, f=lambda v: f"{v:.3f}") -> str:
    return f"[{f(lo)}, {f(hi)}]"


def scale_verdict(r: float, lo: float, hi: float) -> str:
    if not np.isfinite(r):
        return "not estimable"
    if lo <= 2 <= hi:
        return "consistent with pure coverage scaling (ratio 2)"
    if lo <= 1 <= hi:
        return "consistent with turn scaling (ratio 1), not coverage scaling"
    if 1.5 <= r < 2:
        return f"close to coverage scaling but significantly below 2: the event comes at {100 * (1 - r / 2):.0f}% less coverage in Amazons"
    if 1 < r < 1.5:
        return "closer to turn scaling than to coverage scaling"
    return "beyond coverage scaling (> 2): the event needs more coverage in Amazons" if r > 2 else "below turn scaling (< 1)"


pc_row = lambda k, ev: thr[(thr.dataset == NAMES[k]) & (thr.event == EVENT_TEXT[ev])].iloc[0]
fd_row = lambda k, w: fdec[(fdec.dataset == NAMES[k]) & (fdec.window == w)].iloc[0]
pr = {r["event"]: r for r in pdiff.to_dict("records")}
geo_uni = geo[geo.model == "univariate"]
gtab = geo_uni.pivot(index="term", columns="dataset", values="slope_per_sd")
gp = geo_uni.pivot(index="term", columns="dataset", values="p_value")
geo_view = pd.DataFrame({"term": [GEO_LABEL[t] for t in GEO]}
                        | {f"{NAMES[k]} slope (p)": [f"{gtab.at[t, NAMES[k]]:+.3f} ({gp.at[t, NAMES[k]]:.2g})" for t in GEO] for k in ("tw128", "tw", "am")}
                        | {"AM − TW slope (p)": [f"{gtab.at[t, 'Difference AM − TW (paired)']:+.3f} ({gp.at[t, 'Difference AM − TW (paired)']:.2g})" for t in GEO]})
G = R["geometry"]
c_main = corr.iloc[0]
moved = elo_tab[elo_tab.rank_tw32 != elo_tab.rank_am32]
sig_delta = elo_tab[elo_tab.delta_significant]
dom_txt = {k: "; ".join(f"p {d['from_p']:.2f}–{d['to_p']:.2f} `{d['feature']}`" for d in dom[k]) for k in dom}

def summary_lines() -> list[str]:
    part, sep, end = (pr[EVENT_TEXT["partition"]], pr[EVENT_TEXT["separated"]], pr["Game end (no legal move)"])
    al = align.set_index("quantity")
    better = [q for q in al.index if al.at[q, "improvement_low"] > 0]
    unclear = [q for q in al.index if al.at[q, "improvement_low"] <= 0 <= al.at[q, "improvement_high"]]
    l5 = land[0.5]
    return [
        f"1. **Percolation scales with fire coverage, not with turns, to within about 10%.** Turn ratios AM/TW are {part['turn_ratio_am_over_tw']:.2f} "
        f"{ci(part['ratio_low'], part['ratio_high'], lambda v: f'{v:.2f}')} for the first cut-off pocket, {sep['turn_ratio_am_over_tw']:.2f} "
        f"{ci(sep['ratio_low'], sep['ratio_high'], lambda v: f'{v:.2f}')} for army separation and {end['turn_ratio_am_over_tw']:.2f} "
        f"{ci(end['ratio_low'], end['ratio_high'], lambda v: f'{v:.2f}')} for the end of the game; pure coverage scaling predicts 2, turn scaling 1. "
        f"Both connectivity events come slightly earlier in coverage in Amazons (Δp_c {part['p_c_diff_am_minus_tw']:+.3f} and {sep['p_c_diff_am_minus_tw']:+.3f}), "
        f"and λ₂ decays {R['percolation']['k_ratio_common']:.2f}× as fast per unit of coverage (k = {fd_row('am', 'common').k_per_coverage:.1f} vs "
        f"{fd_row('tw', 'common').k_per_coverage:.1f}), against 0.5× if the clock were turns. "
        f"Only {pc_row('tw', 'separated').share_reaching:.0%} of Tribal Wars games ever separate the armies, against {pc_row('am', 'separated').share_reaching:.0%} in Amazons.",
        f"2. **The phase transition aligns better by coverage than by turn, but Tribal Wars is decided later and less completely.** "
        f"Aligning by coverage reduces the mismatch significantly for {', '.join(better) or 'no quantity'}"
        f"{'; the difference is not significant for ' + ', '.join(unclear) if unclear else ''}. "
        f"R² reaches 0.5 at p = {l5['tw']:.2f} in Tribal Wars and {l5['am']:.2f} in Amazons (turn ratio {l5['ratio']:.2f} {ci(*l5['ratio_ci'], lambda v: f'{v:.2f}')}). "
        f"R² peaks at {r2_peak['tw']['r2']:.2f} in Tribal Wars against {r2_peak['am']['r2']:.2f} in Amazons (both peaks are computed on the games still running). "
        f"The king-distance Voronoi margin is the strongest predictor in both games over the identified range.",
        f"3. **Opening geometry generalizes only weakly.** The same scenarios favour the same side (Spearman ρ = {G['scenario_score_spearman']:.2f}, p = {G['scenario_score_spearman_p']:.2g}). "
        f"No geometry slope differs significantly between the rulesets, but at n = 32 none of the three is significant in both games either. "
        f"Centroid distance has the same sign in all three samples and is clear in TW-128 ({gtab.at['centroid_diff', NAMES['tw128']]:+.3f} per SD, p = {gp.at['centroid_diff', NAMES['tw128']]:.2g}): "
        f"the side whose totems start further from the centre does worse. "
        f"The first-move advantage is larger in Tribal Wars (White wins {G['white_rate_tw32']:.1%} vs {G['white_rate_am']:.1%}, AM − TW = {100 * G['white_rate_diff']:+.1f} pp "
        f"{ci(*G['white_rate_diff_ci'], lambda v: f'{100 * v:+.1f}')}), and scenarios matter about {G['score_sd']['tw'] / G['score_sd']['am']:.1f}× more (SD of White's score).",
        f"4. **Agent strength generalizes.** Spearman ρ = {c_main.spearman_rho:.2f} (exact p = {c_main.spearman_p_exact:.2g}), Kendall τ = {c_main.kendall_tau:.2f} "
        f"(exact p = {c_main.kendall_p_exact:.2g}). The same agent wins {c_main.pairwise_same_winner:.0%} of the 36 head-to-heads in both games. "
        f"The Elo spread is {spread_['am'] / spread_['tw']:.1f}× wider in Amazons ({spread_['am']:.0f} vs {spread_['tw']:.0f}), mostly because mg-peo-mcts gains "
        f"{elo_tab.set_index('agent').at['mg-peo-mcts', 'delta_am_minus_tw32']:+.0f} Elo.",
    ]


report = f"""# Cross-game report: Tribal Wars vs standard Amazons

Generated by `analysis/05_cross_game_comparison.py` (bootstrap B = {B}; phase-transition bootstrap B = {B_PT}).

## Summary of findings

""" + "\n".join(summary_lines()) + f"""

## Design

| dataset | folder | games | scenarios | positions | fire per turn | mean game length (turns) |
| --- | --- | --- | --- | --- | --- | --- |
""" + "\n".join(f"| {NAMES[k]} | `{R['datasets'][k]['folder']}` | {R['datasets'][k]['games']:,} | {R['datasets'][k]['scenarios']} | {R['datasets'][k]['positions']:,} | {int(round(BURN[k] * 100))} | {R['datasets'][k]['mean_turns']:.1f} |" for k in ("tw128", "tw", "am")) + f"""

- The Amazons pilot uses {len(SHARED)} of the 128 Tribal Wars scenarios (every 4th) with the same 9 bots, 36 pairs, colour swaps and 3,500 ms budget. Every Amazons game has a Tribal Wars twin with the same `game_id` and agents.
- **Primary comparison: Tribal Wars on the same {len(SHARED)} scenarios ("TW-32") against Amazons ("AM-32")**, with both resampled together by scenario. Every difference below has a joint 95% CI from that bootstrap. Full Tribal Wars ("TW-128") is shown only as a reference.
- Fire coverage p = fires / 100 is exactly {BURN['tw']:.2f} × turn in Tribal Wars and {BURN['am']:.2f} × turn in Amazons. **Test used throughout:** if a landmark depends on the fraction of the board burnt, it occurs twice as many turns later in Amazons (turn ratio AM / TW = 2). If it depends on the number of moves, the ratio is 1.
- With 32 scenarios, the effective sample for anything that varies between scenarios (geometry, positional maps) is 32, not 2,304.

## 1. Percolation dynamics

{md(thr[["dataset", "event", "p_c", "ci_low", "ci_high", "turn_at_p_c", "share_reaching", "coverage_median", "coverage_q25", "coverage_q75"]])}

Paired twin games (AM − TW-32):

{md(pdiff.rename(columns={"turn_ratio_am_over_tw": "turn ratio AM/TW", "coverage_diff_am_minus_tw": "Δ coverage at event", "p_c_diff_am_minus_tw": "Δ p_c"}))}

- **Pocket cut-off (λ₂ < 0.01):** p_c = {pc_row('tw', 'partition').p_c:.3f} in Tribal Wars vs {pc_row('am', 'partition').p_c:.3f} in Amazons, Δp_c = {pr[EVENT_TEXT['partition']]['p_c_diff_am_minus_tw']:+.3f} {ci(pr[EVENT_TEXT['partition']]['pc_low'], pr[EVENT_TEXT['partition']]['pc_high'])}. Turn ratio {pr[EVENT_TEXT['partition']]['turn_ratio_am_over_tw']:.2f} {ci(pr[EVENT_TEXT['partition']]['ratio_low'], pr[EVENT_TEXT['partition']]['ratio_high'], lambda v: f'{v:.2f}')}: {scale_verdict(pr[EVENT_TEXT['partition']]['turn_ratio_am_over_tw'], pr[EVENT_TEXT['partition']]['ratio_low'], pr[EVENT_TEXT['partition']]['ratio_high'])}.
- **Army separation:** p_c = {pc_row('tw', 'separated').p_c:.3f} vs {pc_row('am', 'separated').p_c:.3f}, Δp_c = {pr[EVENT_TEXT['separated']]['p_c_diff_am_minus_tw']:+.3f} {ci(pr[EVENT_TEXT['separated']]['pc_low'], pr[EVENT_TEXT['separated']]['pc_high'])}. Turn ratio {pr[EVENT_TEXT['separated']]['turn_ratio_am_over_tw']:.2f} {ci(pr[EVENT_TEXT['separated']]['ratio_low'], pr[EVENT_TEXT['separated']]['ratio_high'], lambda v: f'{v:.2f}')}: {scale_verdict(pr[EVENT_TEXT['separated']]['turn_ratio_am_over_tw'], pr[EVENT_TEXT['separated']]['ratio_low'], pr[EVENT_TEXT['separated']]['ratio_high'])}. Reached by {pc_row('tw', 'separated').share_reaching:.1%} of Tribal Wars games and {pc_row('am', 'separated').share_reaching:.1%} of Amazons games.
- The paired coverage difference for separation uses the {pr[EVENT_TEXT['separated']]['paired_games']:,} twins where both games separated; p_c counts every game (a game that never separates counts as "not yet").
- **Game end:** turn ratio {pr['Game end (no legal move)']['turn_ratio_am_over_tw']:.2f} {ci(pr['Game end (no legal move)']['ratio_low'], pr['Game end (no legal move)']['ratio_high'], lambda v: f'{v:.2f}')}, final coverage Δ = {pr['Game end (no legal move)']['coverage_diff_am_minus_tw']:+.3f} {ci(pr['Game end (no legal move)']['cov_low'], pr['Game end (no legal move)']['cov_high'])}.

**Fiedler decay** λ₂ ≈ λ₀ e^(−k p):

{md(fdec)}

- At p = 0 both games start from the same boards (mean λ₂ = {fied['tw']['lam'][0]:.3f} vs {fied['am']['lam'][0]:.3f}).
- On the common window p ≤ {COMMON_P:.2f}: k(AM) − k(TW) = {dk_point:+.2f} {ci(*percentile_ci(dk), lambda v: f'{v:+.2f}')}, ratio k(AM)/k(TW) = {R['percolation']['k_ratio_common']:.2f} {ci(*R['percolation']['k_ratio_ci'], lambda v: f'{v:.2f}')}. A ratio of 1 means the same decay per unit of coverage. A ratio of 0.5 would mean the same decay per turn.

![percolation](figures/05_percolation_curves.png)
![event distributions](figures/05_event_distributions.png)
![fiedler](figures/05_fiedler_decay.png)

## 2. Phase transition on the coverage scale

Logistic regression of White's win on the three standardized features at every turn (terminal positions excluded, errors clustered by scenario). Weights are read only while VIF < {MAX_VIF}: turns {R['phase']['identified_turns']['tw'][0]}–{R['phase']['identified_turns']['tw'][1]} in TW-32 (p ≤ {R['phase']['identified_turns']['tw'][1] * BURN['tw']:.2f}), turns {R['phase']['identified_turns']['am'][0]}–{R['phase']['identified_turns']['am'][1]} in AM-32 (p ≤ {R['phase']['identified_turns']['am'][1] * BURN['am']:.2f}).

**When does the position explain the result?** Fire coverage at which McFadden R² (2-turn average) first reaches each level:

{md(landmarks[["r2_level", "p_tw32", "p_tw32_low", "p_tw32_high", "p_am32", "p_am32_low", "p_am32_high", "p_tw128", "turn_ratio", "ratio_low", "ratio_high", "draws_reaching_tw32", "draws_reaching_am32"]])}

""" + "\n".join(f"- R² = {lvl}: Δp = {land[lvl]['dp']:+.3f} {ci(*land[lvl]['dp_ci'])}; turn ratio {land[lvl]['ratio']:.2f} {ci(*land[lvl]['ratio_ci'], lambda v: f'{v:.2f}')}, {scale_verdict(land[lvl]['ratio'], *land[lvl]['ratio_ci'])}." for lvl in LEVELS if np.isfinite(land[lvl]['dp'])) + f"""

- Peak R² (2-turn average): TW-32 {r2_peak['tw']['r2']:.2f} at p = {r2_peak['tw']['p']:.2f} (turn {r2_peak['tw']['turn']}, {r2_peak['tw']['n']:,} of {r2_peak['tw']['games']:,} games still running); TW-128 {r2_peak['tw128']['r2']:.2f} at p = {r2_peak['tw128']['p']:.2f}; AM-32 {r2_peak['am']['r2']:.2f} at p = {r2_peak['am']['p']:.2f} (turn {r2_peak['am']['turn']}, {r2_peak['am']['n']:,} of {r2_peak['am']['games']:,}). A landmark the point curve never reaches is left blank ("–"); `draws_reaching_*` is the share of bootstrap draws that reach it.

**Do the weight curves line up better by coverage or by turn?** Mean |TW(t) − AM(2t)| (same coverage) against mean |TW(t) − AM(t)| (same turn). A positive improvement means coverage alignment fits better:

{md(align)}

- Dominant feature (largest |β|) by coverage. TW-32: {dom_txt['tw']}. AM-32: {dom_txt['am']}.

{md(peaks)}

![weights](figures/05_phase_weights.png)
![R2](figures/05_phase_r2.png)

## 3. Opening geometry

- First-move advantage: White wins {G['white_rate_tw32']:.1%} {ci(*G['white_rate_tw32_ci'], lambda v: f'{v:.1%}')} in TW-32 ({G['white_rate_tw128']:.1%} in TW-128) and {G['white_rate_am']:.1%} {ci(*G['white_rate_am_ci'], lambda v: f'{v:.1%}')} in Amazons. Difference {G['white_rate_diff']:+.1%} {ci(*G['white_rate_diff_ci'], lambda v: f'{v:+.1%}')}.
- Does the same opening favour White in both games? Per-scenario White score: Spearman ρ = {G['scenario_score_spearman']:.2f} (p = {G['scenario_score_spearman_p']:.2g}), Pearson r = {G['scenario_score_pearson']:.2f} (p = {G['scenario_score_pearson_p']:.2g}), n = {len(SHARED)}. Between-scenario SD of White's score: TW-32 {G['score_sd']['tw']:.3f}, AM-32 {G['score_sd']['am']:.3f}.

Univariate slope per SD of the feature on White's paired-swap score (HC3 p-value). The last column regresses the per-scenario difference AM − TW on the feature, which tests directly whether the slope differs between the rulesets:

{md(geo_view)}

- Positional maps (pooled over the 8 board symmetries). Permutation p: TW-128 {G['heatmap_p']['tw128']:.3f}, TW-32 {G['heatmap_p']['tw']:.3f}, AM-32 {G['heatmap_p']['am']:.3f}. The matched maps correlate r = {G['map_r']:.2f} (occupancy-weighted {G['map_r_weighted']:.2f}); a null that breaks the scenario link gives p = {G['map_p']:.3f}.

![heatmaps](figures/05_positional_heatmaps.png)
![geometry](figures/05_geometry_slopes.png)

## 4. Agent ranking generalization

{md(elo_tab[["agent", "elo_tw128", "elo_tw32", "elo_am32", "delta_am_minus_tw32", "delta_low", "delta_high", "rank_tw128", "rank_tw32", "rank_am32"]])}

{md(corr)}

- TW-32 vs AM-32: Spearman ρ = {c_main.spearman_rho:.3f} (exact p = {c_main.spearman_p_exact:.2g}, 95% CI {ci(c_main.rho_low, c_main.rho_high, lambda v: f'{v:.2f}')}), Kendall τ = {c_main.kendall_tau:.3f} (exact p = {c_main.kendall_p_exact:.2g}, 95% CI {ci(c_main.tau_low, c_main.tau_high, lambda v: f'{v:.2f}')}).
- Across the 36 pairs, the same agent wins the head-to-head in both rulesets in {c_main.pairwise_same_winner:.0%} of pairs (pairwise score r = {c_main.pairwise_score_r:.2f}).
- Agents whose rank changes: {', '.join(f"{r.agent} ({r.rank_tw32} → {r.rank_am32})" for r in moved.itertuples()) or 'none'}. Elo change with a CI excluding 0: {', '.join(f"{r.agent} ({r.delta_am_minus_tw32:+.0f})" for r in sig_delta.itertuples()) or 'none'}.
- Elo spread (best − worst): TW-32 {spread_['tw']:.0f}, AM-32 {spread_['am']:.0f}. First-move value: TW-32 {first_move['tw'][0]:.1f} Elo {ci(*first_move['tw'][1:], lambda v: f'{v:.1f}')}, AM-32 {first_move['am'][0]:.1f} {ci(*first_move['am'][1:], lambda v: f'{v:.1f}')}.

![elo](figures/05_elo_comparison.png)

## Limits

- The Amazons data are a pilot: 32 scenarios. Scenario-level conclusions (geometry, maps, first-move advantage) have little power, and a non-significant difference there is not evidence of equality.
- Coverage and turn are exact multiples of each other inside one game. Only the comparison between the two rulesets can separate "coverage" from "turn".
- Late-game averages describe the games still running (survivor composition). Fiedler fits stop where mean λ₂ falls below 0.05, and weights stop where the Voronoi margins become collinear.
- The bots come from Amazons papers adapted to Tribal Wars, with one shared core (`evalUtils.ts`, `search.ts`). A shared ranking partly reflects shared search machinery and tuning, not only game structure.
- R² peaks are compared between games still running. Tribal Wars games end over a wider range (from turn 19, p = 0.38), so its late R² is computed on fewer, closer games.

Tables: `tables/05_*.csv` (full precision) and `.tex` (booktabs). Machine-readable results: `results/05_cross_game.json`.
"""
(OUT / "CROSS_GAME_REPORT.md").write_text(report)
log(f"wrote {OUT / 'CROSS_GAME_REPORT.md'}")
