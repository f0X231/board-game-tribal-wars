"""Percolation of the empty region under fire, and whether the winner is locked in afterwards.

Three events, from weakest to strongest:
  partition   any empty pocket is cut off (Fiedler value < threshold; the dataset's is_partitioned)
  fragmented  the largest connected region holds under half of the empty squares
  separated   no empty region is bordered by both armies, so neither side can interfere again
"""
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from common import (INK, LINESTYLES, MUTED, SEED, SERIES, cluster_mean, get_context, load_games, load_spatial,
                    load_trajectories, logit_fit, percentile_ci, region_metrics, save_figure, save_results,
                    save_table, square)

LOCK_IN = 0.95  # "locked in" = the territory leader wins at least this often (lower CI bound)
ctx = get_context("03 percolation")
rng = np.random.default_rng(SEED)
g = load_games(ctx)
s = load_spatial(ctx, g)

# Region structure of every position, including the final one (last board + last action)
t, boards = load_trajectories(ctx)
last = t.groupby("game_id").turn.transform("max") == t.turn
final = boards[last.to_numpy()].copy()
for b, r in zip(final, t[last].itertuples(index=False)):
    src, dst, shot = (square(getattr(r, k)) for k in ("_10", "to", "shoot"))  # "from" is a keyword -> positional name
    b[dst] = b[src]
    b[src] = 3 if ctx.config["burn_origin_square"] else 0
    b[shot] = 3
keys = pd.concat([t[["game_id", "turn"]].assign(turn=t.turn - 1), t.loc[last, ["game_id", "turn"]]], ignore_index=True)
s = s.merge(pd.concat([keys, region_metrics(np.concatenate([boards, final]))], axis=1), on=["game_id", "turn"], validate="one_to_one")
s["partition"], s["fragmented"], s["separated"] = s.is_partitioned, s.largest_share < 0.5, s.contested == 0

# First-passage curves: a game that ends without the event counts as "not yet", so no survivor bias
EVENTS = ["partition", "fragmented", "separated"]
T = int(g.total_turns.max())
grid = np.arange(T + 1) * ctx.burn_per_turn
scen = np.sort(g.scenario_id.unique())
games = g.set_index("game_id")[["scenario_id", "total_turns"]]
n_per = g.groupby("scenario_id").size().reindex(scen).to_numpy(float)
draws = rng.integers(0, len(scen), (ctx.bootstrap, len(scen)))


def midpoint(counts: np.ndarray, n: float) -> tuple[float, float]:
    """(midpoint, width) of P(event by p) = logistic((p - midpoint) / width); used for the width."""
    (a, b), _, _ = logit_fit(np.column_stack([np.ones(T + 1), grid]), counts / n, np.full(T + 1, n))
    return -a / b, 1 / b


def median_crossing(counts: np.ndarray, n: float) -> float:
    """Model-free p_c: coverage at which half of all games have had the event (linear interpolation)."""
    cdf = counts / n
    i = int(np.argmax(cdf >= 0.5))
    if cdf[i] < 0.5:
        return np.nan
    return grid[i] if i == 0 else float(np.interp(0.5, cdf[i - 1:i + 1], grid[i - 1:i + 1]))


curves, thresholds = {}, []
for ev in EVENTS:
    first = s[s[ev]].groupby("game_id").turn.min()
    games[ev] = first
    by = np.zeros((len(scen), T + 1))
    hit = games.dropna(subset=ev)
    np.add.at(by, (np.searchsorted(scen, hit.scenario_id), hit[ev].astype(int)), 1)
    by = by.cumsum(1)
    tot, n = by.sum(0), n_per.sum()
    mid, width = midpoint(tot, n)
    pc = median_crossing(tot, n)
    boot = np.array([(*midpoint(by[d].sum(0), n_per[d].sum()), median_crossing(by[d].sum(0), n_per[d].sum())) for d in draws])
    curves[ev] = (tot / n, by, pc)
    after = s[s.turn >= s.game_id.map(first)]
    lo, hi = percentile_ci(boot[:, 2])
    wl, wh = percentile_ci(boot[:, 1])
    ml, mh = percentile_ci(boot[:, 0])
    remaining = (games.total_turns - games[ev]).dropna()
    thresholds.append({"event": ev, "p_c": pc, "ci_low": lo, "ci_high": hi, "turn_at_p_c": pc / ctx.burn_per_turn,
                       "width": width, "width_low": wl, "width_high": wh, "logistic_midpoint": mid,
                       "logistic_low": ml, "logistic_high": mh, "games_reaching": len(hit),
                       "persistence": after[ev].mean(), "median_turns_left": remaining.median()})
thr = pd.DataFrame(thresholds)
save_table(ctx, thr, "03_thresholds", "Empirical percolation thresholds (scenario-cluster bootstrap 95% CI)")

# Fiedler decay: log-linear fit of the mean while it is clearly above zero
mean_f = s.pivot_table(index="scenario_id", columns="turn", values="fiedler_value", aggfunc="sum").reindex(scen).fillna(0).to_numpy()
n_f = s.pivot_table(index="scenario_id", columns="turn", values="fiedler_value", aggfunc="size").reindex(scen).fillna(0).to_numpy()
lam = mean_f.sum(0) / n_f.sum(0)
below = np.flatnonzero(lam < 0.05)
use = np.arange(below[0] if len(below) else len(lam))


def decay(l: np.ndarray) -> tuple[float, float, float]:
    slope, icpt = np.polyfit(grid[use], np.log(l[use]), 1)
    res = np.log(l[use]) - (icpt + slope * grid[use])
    return -slope, np.exp(icpt), 1 - res.var() / np.log(l[use]).var()


rate, lam0, decay_r2 = decay(lam)
rate_ci = percentile_ci([decay(mean_f[d][:, use].sum(0) / n_f[d][:, use].sum(0))[0] for d in draws])
local = -np.gradient(np.log(lam[use]), grid[use])  # constant if the decay were truly exponential

# Lock-in: does the side with more king-distance territory go on to win?
s["leader_wins"] = np.where(s.voronoi_king_margin == 0, np.nan, (s.voronoi_king_margin > 0) == (s.white_win == 1))
live = s[~s.terminal]
prev = live.groupby("game_id").voronoi_king_margin.shift()
live = live.assign(flip=np.where(prev.isna(), np.nan, np.sign(prev) * np.sign(live.voronoi_king_margin) < 0))


def same_turn_effect(d: pd.DataFrame, after: pd.Series) -> tuple[float, float, float]:
    """Leader win-rate gap, event vs no event yet, between positions at the same turn (overlap weights).

    Removes the trivial part of lock-in: leads become more reliable with time in every game.
    """
    sums = np.zeros((len(scen), T + 1, 2, 2))
    np.add.at(sums, (np.searchsorted(scen, d.scenario_id), d.turn.to_numpy(), after.astype(int).to_numpy()),
              np.column_stack([d.leader_wins.astype(float), np.ones(len(d))]))

    def gap(a: np.ndarray) -> float:
        n0, n1 = a[:, 0, 1], a[:, 1, 1]
        k = (n0 > 0) & (n1 > 0)
        w = n0[k] * n1[k] / (n0[k] + n1[k])
        return float(np.average(a[k, 1, 0] / n1[k] - a[k, 0, 0] / n0[k], weights=w))

    return (gap(sums.sum(0)), *percentile_ci([gap(sums[i].sum(0)) for i in draws]))


lock, rel = [], []
decided = live.dropna(subset="leader_wins")
for ev in EVENTS:
    d = live.assign(offset=live.turn - live.game_id.map(games[ev])).dropna(subset=["offset"])
    at = d[d.offset == 0]
    dec = at.dropna(subset="leader_wins")
    acc = cluster_mean(dec.leader_wins, dec.scenario_id, ctx.bootstrap, rng)
    pre, post = d[d.offset <= 0].flip.dropna(), d[d.offset > 0].flip.dropna()
    effect = same_turn_effect(decided, decided.turn >= decided.game_id.map(games[ev]))
    lock.append({"event": ev, "games": len(at), "tied_margin": len(at) - len(dec), "leader_win_rate": acc[0], "ci_low": acc[1],
                 "ci_high": acc[2], "lead_flips_per_turn_before": pre.mean(), "lead_flips_per_turn_after": post.mean(),
                 "games_flipping_after": d[d.offset > 0].groupby("game_id").flip.max().mean(), "same_turn_gain": effect[0], "gain_low": effect[1], "gain_high": effect[2], "locked_in": acc[1] >= LOCK_IN})
    for off, e in d[d.offset.between(-12, 12)].dropna(subset="leader_wins").groupby("offset"):
        if len(e) >= 200:
            rel.append({"event": ev, "offset": int(off), "n": len(e), "leader_win_rate": e.leader_wins.mean()})
lock, rel = pd.DataFrame(lock), pd.DataFrame(rel)
save_table(ctx, lock, "03_lock_in", "Territory leader's win rate at each event")
save_table(ctx, rel, "03_lock_in_by_offset", "Territory leader's win rate by turns relative to each event")
sep = live[live.turn == live.game_id.map(games.separated)]
bins = pd.cut(sep.voronoi_king_margin.abs(), [-1, 0, 1, 2, 4, 8, 100], labels=["0", "1", "2", "3-4", "5-8", "9+"])
by_margin = [{"abs_margin": k, "games": len(d), "leader_win_rate": d.leader_wins.mean()}
             for k, d in sep.groupby(bins, observed=True)]
save_table(ctx, pd.DataFrame(by_margin), "03_lock_in_by_margin", "Win rate at army separation by territory lead")

# Figures
names = {"partition": r"Any pocket cut off ($\lambda_2 < 0.01$)", "fragmented": "Largest region < 50% of empties", "separated": "Armies fully separated"}
fig, ax = plt.subplots(figsize=(8, 4.6))
for ev, color, ls in zip(EVENTS, SERIES, LINESTYLES):
    cdf, by, pc = curves[ev]
    band = np.percentile([by[d].sum(0) / n_per[d].sum() for d in draws], [2.5, 97.5], axis=0)
    ax.fill_between(grid, *band, color=color, alpha=0.18, lw=0)
    ax.plot(grid, cdf, color=color, ls=ls, label=f"{names[ev]}: $p_c$ = {pc:.3f}")
    ax.plot(pc, 0.5, "o", ms=8, color=color, mec="white", mew=1.5, zorder=5)
ax.axhline(0.5, color=MUTED, lw=0.8)
ax.set(xlabel="Fire coverage p", ylabel="Share of games", xlim=(0, grid[-1]), ylim=(0, 1.02))
ax.set_title("Percolation curves (95% CI)")
ax.legend(loc="upper left", bbox_to_anchor=(0, -0.14))
save_figure(ctx, fig, "03_percolation_curves")

fig, axes = plt.subplots(1, 2, figsize=(11, 4.2), layout="constrained")
q = s.groupby("turn").fiedler_value.quantile([0.25, 0.75]).unstack()
axes[0].fill_between(grid[: len(q)], q[0.25], q[0.75], color=SERIES[0], alpha=0.18, lw=0, label="Middle 50% of games")
axes[0].plot(grid[: len(lam)], lam, color=SERIES[0], label="Mean")
axes[0].set(xlabel="Fire coverage p", ylabel=r"Fiedler value $\lambda_2$", xlim=(0, 0.5), ylim=(0, None))
axes[0].set_title("Algebraic connectivity decays with fire")
axes[0].legend()
axes[1].plot(grid[use], lam[use], "o", ms=5, color=SERIES[0], label="Mean")
axes[1].plot(grid[use], lam0 * np.exp(-rate * grid[use]), color=INK, lw=1.4, label=rf"${lam0:.1f}\,e^{{-{rate:.1f}p}}$ ($R^2$ = {decay_r2:.3f})")
axes[1].set(xlabel="Fire coverage p", ylabel=r"Mean $\lambda_2$ (log scale)", yscale="log")
axes[1].set_title("Log scale with exponential fit")
axes[1].legend()
save_figure(ctx, fig, "03_fiedler_decay")

fig, ax = plt.subplots(figsize=(8, 4.4))
for ev, color, ls in zip(EVENTS, SERIES, LINESTYLES):
    d = rel[rel.event == ev]
    ax.plot(d.offset, d.leader_win_rate * 100, color=color, ls=ls, label=names[ev])
ax.axvline(0, color=MUTED, lw=0.8)
ax.axhline(LOCK_IN * 100, color=MUTED, lw=0.8)
ax.text(12, LOCK_IN * 100 + 0.6, f"{LOCK_IN:.0%} lock-in criterion", ha="right", va="bottom", fontsize=8, color=MUTED)
ax.set(xlabel="Turns relative to the event", ylabel="Territory leader goes on to win (%)", ylim=(50, 101))
ax.set_title("Is the winner locked in after the event?")
ax.legend(loc="lower right")
save_figure(ctx, fig, "03_lock_in")

save_results(ctx, "03_percolation", {
    "thresholds": thresholds, "lock_in": lock.to_dict("records"), "by_margin": by_margin, "lock_in_criterion": LOCK_IN,
    "fiedler": {"initial": lam[0], "rate": rate, "rate_ci": rate_ci, "r2": decay_r2, "fit_max_p": grid[use[-1]],
                "local_rate_start": local[0], "local_rate_end": local[-1]},
})
print(thr.to_string(index=False), lock.to_string(index=False), pd.DataFrame(by_margin), f"decay {rate:.2f} {rate_ci} R2={decay_r2:.4f} local {local[0]:.1f}->{local[-1]:.1f}", sep="\n")
