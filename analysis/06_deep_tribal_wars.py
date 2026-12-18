"""Deep dive on Tribal Wars v1.0: self-trapping, first-move fairness frontier, 3-regime taxonomy, complexity.

1. Self-trapping. A totem is trapped when no empty square touches it (no Queen move is possible). Every turn is
   replayed on the board before it, so each new trap is attributed to the side whose move created it:
   self-inflicted (own move: the moved totem walked into a dead end, or the trail/arrow sealed a team-mate) or
   inflicted by the opponent. Bot-level associations use exact Spearman tests (all 9! orderings), Holm-adjusted;
   within-agent associations use OLS with agent and opponent fixed effects and scenario-clustered errors.
2. Fairness frontier. Game-level logit P(White wins) = sigmoid(gamma + theta_W - theta_B + b_c dC + b_h dH)
   with dC, dH = White minus Black centroid distance (squares) and convex-hull area (squares^2). The equilibrium
   compensation curve is the line gamma + b_c dC + b_h dH = 0. Geometry varies only between the 128 scenarios,
   so all intervals resample scenarios.
3. Regimes. I: p < p_c(partition); II: p_c(partition) <= p < p_c(separation); III: p >= p_c(separation), with p_c
   from 03_percolation. Pooled logits per regime on within-turn standardized features (terminal positions excluded).
   Robustness: regimes defined by each game's own partition / separation turns.
4. Complexity: state-space upper bounds and empirical branching (Tribal Wars, and standard Amazons if present).

Usage: analysis/.venv/bin/python analysis/06_deep_tribal_wars.py [--version v1.0] [--bootstrap 1000]
Needs analysis/output/<version>/results/03_percolation.json and 04_leaderboard.json (run run_all.py first).
"""
from __future__ import annotations

import argparse
import itertools
import json
import math
import time

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy import ndimage, stats
from scipy.spatial import ConvexHull, QhullError
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import GroupKFold

from common import (BENCHMARK_DIR, INK, LINESTYLES, MUTED, ROOT, SEED, SERIES, SIZE, VERSION_ALIASES, Context, holm,
                    load_games, load_scenarios, load_spatial, load_trajectories, logit_fit, percentile_ci, region_metrics,
                    save_figure, save_results, save_table, square, style)

ap = argparse.ArgumentParser(description="06 deep dive")
ap.add_argument("--version", default="v1.0")
ap.add_argument("--amazons-version", default="v1.0-amazons", help="used only for the complexity comparison, if present")
ap.add_argument("--bootstrap", type=int, default=1000)
args = ap.parse_args()
T0 = time.time()


def log(msg: str) -> None:
    print(f"[{time.time() - T0:6.1f} s] {msg}", flush=True)


def resolve(version: str):
    d = BENCHMARK_DIR / version
    if not d.is_dir() and version in VERSION_ALIASES:
        d = BENCHMARK_DIR / VERSION_ALIASES[version]
    return d if d.is_dir() else None


DATA = resolve(args.version)
if DATA is None:
    raise SystemExit(f"dataset {args.version} not found")
PREV = ROOT / "output" / args.version / "results"
for need in ("03_percolation", "04_leaderboard"):
    if not (PREV / f"{need}.json").exists():
        raise SystemExit(f"{PREV / need}.json missing: run analysis/run_all.py --version {args.version} first")
OUT = ROOT / "output" / args.version / "deep_dive"
for sub in ("figures", "tables", "results"):
    (OUT / sub).mkdir(parents=True, exist_ok=True)
ctx = Context(args.version, DATA, OUT, json.loads((DATA / "experiment_config.json").read_text()), args.bootstrap)
if not ctx.config["burn_origin_square"]:
    raise SystemExit("06 analyses the Tribal Wars ruleset (burn_origin_square = true)")
style()
rng = np.random.default_rng(SEED)
B = args.bootstrap
BURN = ctx.burn_per_turn
perc = json.loads((PREV / "03_percolation.json").read_text())
board04 = pd.DataFrame(json.loads((PREV / "04_leaderboard.json").read_text())["leaderboard"]).set_index("agent")
PC = {r["event"]: r for r in perc["thresholds"]}
P1, P2 = PC["partition"]["p_c"], PC["separated"]["p_c"]
R: dict = {"dataset": DATA.name, "p_c_partition": P1, "p_c_separation": P2,
           "p_c_partition_ci": [PC["partition"]["ci_low"], PC["partition"]["ci_high"]],
           "p_c_separation_ci": [PC["separated"]["ci_low"], PC["separated"]["ci_high"]]}

# --------------------------------------------------------------------------- load and replay every action
log("loading")
g = load_games(ctx)
s = load_spatial(ctx, g)
t, boards = load_trajectories(ctx)
extra = []
with open(DATA / "trajectories.jsonl") as fh:
    for line in fh:
        r = json.loads(line)
        extra.append((r["simulations"], r["search_nodes"]))
t["simulations"] = [e[0] for e in extra]
t["search_nodes"] = [e[1] for e in extra]
t = t.merge(g[["game_id", "scenario_id", "white_win", "total_turns"]], on="game_id", validate="many_to_one")
n = len(t)
ii = np.arange(n)
fr = np.array([square(q) for q in t["from"]])
to = np.array([square(q) for q in t["to"]])
sh = np.array([square(q) for q in t["shoot"]])
mover = np.where(t.player == "white", 1, 2).astype(np.uint8)
opp = 3 - mover
if not ((boards[ii, fr[:, 0], fr[:, 1]] == mover).all() and (boards[ii, to[:, 0], to[:, 1]] == 0).all()
        and (boards[ii, sh[:, 0], sh[:, 1]] == 0).all() and ((sh != fr).any(1)).all()):
    raise SystemExit("replay check failed: an action does not fit the board before it")
after = boards.copy()
after[ii, fr[:, 0], fr[:, 1]] = 3
after[ii, to[:, 0], to[:, 1]] = mover
after[ii, sh[:, 0], sh[:, 1]] = 3
KERNEL = np.ones((1, 3, 3), np.int16)
KERNEL[0, 1, 1] = 0


def empty_neighbours(b: np.ndarray) -> np.ndarray:
    return ndimage.convolve((b == 0).astype(np.int16), KERNEL, mode="constant", cval=0)


def side_stats(b: np.ndarray, nb: np.ndarray, side: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    mine = b == side[:, None, None]
    return (mine * nb).sum((1, 2)), (mine & (nb == 0)).sum((1, 2))


nb0, nb1 = empty_neighbours(boards), empty_neighbours(after)
lib_own0, trap_own0 = side_stats(boards, nb0, mover)
lib_own1, trap_own1 = side_stats(after, nb1, mover)
lib_opp0, trap_opp0 = side_stats(boards, nb0, opp)
lib_opp1, trap_opp1 = side_stats(after, nb1, opp)
padded = np.pad(after, ((0, 0), (1, 1), (1, 1)), constant_values=3)
OFFS = [(dr, dc) for dr in (-1, 0, 1) for dc in (-1, 0, 1) if (dr, dc) != (0, 0)]


def around(cell: np.ndarray, side: np.ndarray) -> np.ndarray:
    return sum((padded[ii, cell[:, 0] + 1 + dr, cell[:, 1] + 1 + dc] == side) for dr, dc in OFFS)


A = pd.DataFrame({
    "game_id": t.game_id, "scenario_id": t.scenario_id, "turn": t.turn, "player": t.player, "agent": t.agent,
    "move_dist": np.abs(to - fr).max(1), "arrow_dist": np.abs(sh - to).max(1),
    "own_lib_loss": lib_own0 - lib_own1, "opp_lib_loss": lib_opp0 - lib_opp1,
    "self_traps": trap_own1 - trap_own0, "traps_dealt": trap_opp1 - trap_opp0,
    "deadend_move": (nb1[ii, to[:, 0], to[:, 1]] == 0).astype(int),
    "trail_own_adj": around(fr, mover), "trail_opp_adj": around(fr, opp),
    "arrow_own_adj": around(sh, mover), "arrow_opp_adj": around(sh, opp),
    "mob_share": t.mobility_current / (t.mobility_current + t.mobility_opponent),
    "mobility": t.mobility_current, "legal": t.legal_actions_count, "mcts_turn": t.simulations.notna(),
    "won": np.where(t.player == "white", t.white_win, 1 - t.white_win),
})
A["teammate_traps"] = A.self_traps - A.deadend_move
A["lib_exchange"] = A.opp_lib_loss - A.own_lib_loss

# Invariants of the ruleset, checked on the data
sp = s.sort_values(["game_id", "turn"])
mono = (sp.groupby("game_id")[["trapped_white", "trapped_black"]].diff().dropna() < 0).to_numpy().sum()
check = t[["game_id", "turn"]].assign(turn=t.turn - 1, tw=np.where(mover == 1, trap_own0, trap_opp0),
                                      tb=np.where(mover == 2, trap_own0, trap_opp0)).merge(s[["game_id", "turn", "trapped_white", "trapped_black"]], on=["game_id", "turn"])
agree = float(((check.tw == check.trapped_white) & (check.tb == check.trapped_black)).mean())
cov_exact = float(np.abs(s.fire_coverage_ratio - BURN * s.turn).max())
part = s[s.is_partitioned]
R["invariants"] = {"trapped_decreases": int(mono), "trapped_recomputed_agreement": agree, "max_coverage_deviation": cov_exact,
                   "partition_positions": len(part), "partition_positions_lambda2_zero": int((part.fiedler_value == 0).sum()),
                   "partition_positions_lambda2_positive": int((part.fiedler_value > 0).sum()),
                   "negative_self_trap_events": int((A.self_traps < 0).sum())}
log(f"replayed {n:,} actions; invariants {R['invariants']}")

# --------------------------------------------------------------------------- 1. self-trapping and attrition
log("1. self-trapping")
first_part = s[s.is_partitioned].groupby("game_id").turn.min()
A["partition_turn"] = A.game_id.map(first_part)
A["premature"] = A.turn < A.partition_turn
EARLY = A.turn <= 10
side_keys = ["game_id", "player"]
sides = A.groupby(side_keys).agg(agent=("agent", "first"), scenario_id=("scenario_id", "first"), won=("won", "first"),
                                 self_traps=("self_traps", "sum"), deadend=("deadend_move", "sum"),
                                 teammate_traps=("teammate_traps", "sum"), traps_dealt=("traps_dealt", "sum"))
sides["premature_self_traps"] = A[A.premature].groupby(side_keys).self_traps.sum().reindex(sides.index).fillna(0)
early = A[EARLY].groupby(side_keys)[["move_dist", "arrow_dist", "own_lib_loss", "opp_lib_loss", "lib_exchange", "trail_own_adj",
                                     "arrow_opp_adj", "arrow_own_adj"]].mean().add_prefix("early_")
sides = sides.join(early)
mid = A[A.turn <= 2 * round(P2 / BURN / 2)]  # own turns in regimes I-II
sides["mob_share"] = mid.groupby(side_keys).mob_share.mean()
first_mob = A.sort_values("turn").groupby(side_keys).mobility.first()
sides["mob_retention"] = (mid.groupby(side_keys).mobility.mean() / first_mob).reindex(sides.index)
sides = sides.reset_index()
other = list(zip(sides.game_id, sides.player.map({"white": "black", "black": "white"})))
by_side = sides.set_index(["game_id", "player"])
sides["opponent"] = by_side.agent.reindex(other).to_numpy()
sides["traps_suffered"] = by_side.traps_dealt.reindex(other).to_numpy()
save_table(ctx, A.groupby("turn")[["self_traps", "traps_dealt", "deadend_move", "teammate_traps", "own_lib_loss", "opp_lib_loss"]].mean().reset_index(),
           "06_trap_events_by_turn", "Mean trap events and liberty changes per action, by turn")

# Search family from the data: MCTS bots report Monte-Carlo playouts on their turns
fam_share = A.groupby("agent").mcts_turn.mean()
FAMILY = {a: ("MCTS" if v > 0.5 else "Alpha-beta") for a, v in fam_share.items()}
METRICS = {"self_traps": "Self-inflicted traps / game", "premature_self_traps": "Self-traps before partition / game",
           "deadend": "Moves into a dead end / game", "teammate_traps": "Team-mates sealed by own trail/arrow / game",
           "traps_dealt": "Traps inflicted on opponent / game", "early_move_dist": "Queen move distance, turns 1-10",
           "early_arrow_dist": "Arrow distance, turns 1-10", "early_own_lib_loss": "Own liberties lost per move, turns 1-10",
           "early_opp_lib_loss": "Opponent liberties removed per move, turns 1-10", "early_lib_exchange": "Liberty exchange (opp - own), turns 1-10",
           "early_trail_own_adj": "Own totems next to the trail, turns 1-10", "early_arrow_opp_adj": "Opponent totems next to the arrow, turns 1-10",
           "mob_share": "Own mobility share, regimes I-II", "mob_retention": "Own mobility / initial, regimes I-II", "won": "Win rate"}
bots = sides.groupby("agent")[list(METRICS)].mean()
bots["elo"] = board04.elo
bots["family"] = bots.index.map(FAMILY)
bots["mcts_turn_share"] = fam_share
bots["think_ms_median"] = t.groupby("agent").think_ms.median()
bots = bots.sort_values("elo", ascending=False)
save_table(ctx, bots.reset_index(), "06_bot_behaviour", "Per-bot behaviour (means over 2,048 games per bot), with Bradley-Terry Elo")

KA = len(bots)
PERMS = np.array(list(itertools.permutations(range(KA))), dtype=np.int8)


def spearman_exact(x, y) -> tuple[float, float]:
    rx, ry = stats.rankdata(x) - 1, stats.rankdata(y) - 1
    if len(set(rx)) < KA or len(set(ry)) < KA:  # ties: fall back to the permutation distribution of the statistic itself
        rho = stats.spearmanr(x, y).statistic
        null = np.array([stats.spearmanr(rx[p], ry).statistic for p in PERMS[:: max(1, len(PERMS) // 20000)]])
        return float(rho), float(np.mean(np.abs(null) >= abs(rho) - 1e-12))
    rho = 1 - 6 * np.sum((rx - ry) ** 2) / (KA * (KA**2 - 1))
    null = 1 - 6 * ((rx[PERMS] - ry) ** 2).sum(1) / (KA * (KA**2 - 1))
    return float(rho), float(np.mean(np.abs(null) >= abs(rho) - 1e-12))


HYP = [("early_move_dist", "self_traps"), ("early_arrow_dist", "self_traps"), ("early_move_dist", "premature_self_traps"),
       ("early_arrow_dist", "premature_self_traps"), ("mob_share", "elo"), ("mob_retention", "elo"), ("self_traps", "elo"),
       ("early_lib_exchange", "elo"), ("traps_dealt", "elo"), ("early_own_lib_loss", "elo")]
corr = []
for x, y in HYP:
    rho, p = spearman_exact(bots[x], bots[y])
    corr.append({"x": METRICS.get(x, x), "y": METRICS.get(y, "Elo") if y != "elo" else "Elo", "spearman_rho": rho, "p_exact": p,
                 "pearson_r": float(np.corrcoef(bots[x], bots[y])[0, 1])})
corr = pd.DataFrame(corr)
corr["p_holm"] = holm(corr.p_exact)
save_table(ctx, corr, "06_bot_correlations", "Bot-level rank correlations (n = 9 bots, exact permutation p, Holm over the 10 tests)")

# Sensitivity: mobility share vs Elo by game phase (descriptive; late mobility is partly a consequence of winning)
mob_rows = []
for name, (lo, hi) in {"I": (1, round(P1 / BURN - 0.5)), "II": (round(P1 / BURN + 0.5), round(P2 / BURN - 0.5)),
                       "III": (round(P2 / BURN + 0.5), 999), "whole game": (1, 999)}.items():
    v = A[(A.turn >= lo) & (A.turn <= hi)].groupby("agent").mob_share.mean().reindex(bots.index)
    rho, p = spearman_exact(v, bots.elo)
    mob_rows.append({"turns": name, "spearman_rho_with_elo": rho, "p_exact": p, "mcts_mean": v[bots.family == "MCTS"].mean(),
                     "alphabeta_mean": v[bots.family == "Alpha-beta"].mean()})
mob = pd.DataFrame(mob_rows)
save_table(ctx, mob, "06_mobility_by_regime", "Own mobility share vs Elo by game phase (sensitivity, not part of the Holm family)")

# Within-agent association (style vs outcome for the same bot): agent + opponent fixed effects, scenario-clustered errors
within = []
for y in ("premature_self_traps", "self_traps"):
    d = sides.dropna(subset=["early_move_dist", "early_arrow_dist"])
    X = pd.get_dummies(d[["agent", "opponent"]], drop_first=True, dtype=float)
    X[["early_move_dist", "early_arrow_dist"]] = d[["early_move_dist", "early_arrow_dist"]].to_numpy()
    m = sm.OLS(d[y].to_numpy(float), sm.add_constant(X)).fit(cov_type="cluster", cov_kwds={"groups": d.scenario_id.astype("category").cat.codes})
    for f in ("early_move_dist", "early_arrow_dist"):
        lo, hi = m.conf_int().loc[f]
        within.append({"outcome": METRICS[y], "term": METRICS[f], "slope_per_square": m.params[f], "ci_low": lo, "ci_high": hi,
                       "p_value": m.pvalues[f], "n_sides": int(m.nobs)})
within = pd.DataFrame(within)
within["p_holm"] = holm(within.p_value)
save_table(ctx, within, "06_within_agent_traps", "Within-agent effect of early move/arrow distance on self-trapping (agent + opponent FE)")

# Family contrast at the bot level: exact permutation over the C(9, k) family labellings
labels = bots.family.eq("MCTS").to_numpy()
combos = [np.isin(np.arange(KA), c) for c in itertools.combinations(range(KA), int(labels.sum()))]
fam_rows = []
for mtr in [*METRICS, "elo"]:
    v = bots[mtr].to_numpy(float)
    diff = v[labels].mean() - v[~labels].mean()
    null = np.array([v[c].mean() - v[~c].mean() for c in combos])
    fam_rows.append({"metric": METRICS.get(mtr, "Elo"), "mcts_mean": v[labels].mean(), "alphabeta_mean": v[~labels].mean(), "difference": diff,
                     "effect_size": diff / np.sqrt((v[labels].var(ddof=1) + v[~labels].var(ddof=1)) / 2),
                     "p_exact": float(np.mean(np.abs(null) >= abs(diff) - 1e-12)), "labellings": len(combos)})
fam = pd.DataFrame(fam_rows)
fam["p_holm"] = holm(fam.p_exact)
save_table(ctx, fam, "06_family_contrast", "MCTS vs alpha-beta bots (bot-level means, exact permutation over family labellings, Holm)")

# Figures
fig, axes = plt.subplots(1, 3, figsize=(15, 4.4), layout="constrained")
for ax, (x, y) in zip(axes, (("early_move_dist", "self_traps"), ("early_arrow_dist", "self_traps"), ("mob_share", "elo"))):
    for famname, color in (("MCTS", SERIES[0]), ("Alpha-beta", SERIES[1])):
        d = bots[bots.family == famname]
        ax.scatter(d[x], d[y], s=60, color=color, edgecolor="white", linewidth=1, label=famname, zorder=3)
    for a, r in bots.iterrows():
        ax.annotate(a, (r[x], r[y]), xytext=(5, 3), textcoords="offset points", fontsize=7.5, color=INK)
    c = corr[(corr.x == METRICS[x]) & (corr.y == (METRICS[y] if y != "elo" else "Elo"))].iloc[0]
    ax.set(xlabel=METRICS[x], ylabel=METRICS[y] if y != "elo" else "Bradley-Terry Elo",
           title=f"Spearman ρ = {c.spearman_rho:+.2f} (exact p = {c.p_exact:.3f}, Holm {c.p_holm:.3f})")
axes[0].legend()
save_figure(ctx, fig, "06_self_trapping")

fig, axes = plt.subplots(1, 3, figsize=(15, 4.2), layout="constrained")
A["family"] = A.agent.map(FAMILY)
for ax, (col, label) in zip(axes, (("mob_share", "Own mobility share at own move"), ("lib_exchange", "Liberty exchange per move (opp − own)"),
                                   ("self_traps", "Self-inflicted traps per move"))):
    for famname, color, ls in (("MCTS", SERIES[0], "-"), ("Alpha-beta", SERIES[1], "--")):
        d = A[(A.family == famname) & (A.turn <= 40)].groupby("turn")[col].agg(["mean", "sem"])
        ax.plot(d.index * BURN, d["mean"], color=color, ls=ls, label=famname)
        ax.fill_between(d.index * BURN, d["mean"] - 1.96 * d["sem"], d["mean"] + 1.96 * d["sem"], color=color, alpha=0.15, lw=0)
    for p_ in (P1, P2):
        ax.axvline(p_, color=MUTED, lw=0.8, ls=":")
    ax.set(xlabel="Fire coverage p", ylabel=label)
axes[0].legend()
axes[0].set_title("Dotted lines: p_c of partition and separation")
save_figure(ctx, fig, "06_family_dynamics")

fig, ax = plt.subplots(figsize=(8, 4.2))
by = A.groupby("turn")[["deadend_move", "teammate_traps", "traps_dealt"]].sum() / g.shape[0]
ax.plot(by.index * BURN, by.deadend_move, color=SERIES[0], label="Own totem moved into a dead end")
ax.plot(by.index * BURN, by.teammate_traps, color=SERIES[1], ls="--", label="Own team-mate sealed by own trail/arrow")
ax.plot(by.index * BURN, by.traps_dealt, color=SERIES[2], ls="-.", label="Opponent totem trapped")
for p_ in (P1, P2):
    ax.axvline(p_, color=MUTED, lw=0.8, ls=":")
ax.set(xlabel="Fire coverage p", ylabel="Trap events per game", title="When totems get trapped, and by whom")
ax.legend()
save_figure(ctx, fig, "06_trap_timing")
R["self_trapping"] = {"bots": bots.reset_index().to_dict("records"), "correlations": corr.to_dict("records"), "mobility_by_regime": mob.to_dict("records"),
                      "within_agent": within.to_dict("records"), "family": fam.to_dict("records"), "family_of": FAMILY,
                      "family_mcts_turn_share": fam_share.to_dict(),
                      "totals": {"self_traps": int(A.self_traps.sum()), "traps_dealt": int(A.traps_dealt.sum()),
                                 "deadend": int(A.deadend_move.sum()), "teammate": int(A.teammate_traps.sum()),
                                 "premature_self_traps": int(A[A.premature].self_traps.sum()),
                                 "sides_with_premature_self_trap": float((sides.premature_self_traps > 0).mean()),
                                 "games": len(g), "sides": len(sides)}}

# --------------------------------------------------------------------------- 2. fairness frontier
log("2. fairness frontier")
sc = load_scenarios(ctx)


def hull_area(sq: list[str]) -> float:
    try:
        return float(ConvexHull(np.array([square(q) for q in sq], float)).volume)
    except QhullError:
        return 0.0


sc["dC"] = sc.centroid_distance_white - sc.centroid_distance_black
sc["dH"] = sc.board_white.map(hull_area) - sc.board_black.map(hull_area)
gg = g.merge(sc[["scenario_id", "dC", "dH", "symmetry_index"]], on="scenario_id")
AG = sorted(ctx.config["agents"])
REF = AG[-1]
Xa = np.zeros((len(gg), len(AG) - 1))
for j, a in enumerate(AG[:-1]):
    Xa[:, j] = (gg.agent_white == a).astype(float) - (gg.agent_black == a).astype(float)
ELO = 400 / np.log(10)
y = gg.white_win.to_numpy(float)
scen = np.sort(gg.scenario_id.unique())
gi = np.searchsorted(scen, gg.scenario_id)
counts = np.stack([np.bincount(d, minlength=len(scen)) for d in rng.integers(0, len(scen), (B, len(scen)))]).astype(float)


def design(cols: list[str]) -> np.ndarray:
    return np.column_stack([np.ones(len(gg)), gg[cols].to_numpy(float), Xa])


models = {"M0: first move only": [], "M1: + centroid": ["dC"], "M2: + centroid + hull": ["dC", "dH"],
          "M3: + centroid + hull + symmetry": ["dC", "dH", "symmetry_index"]}
fair_rows, fits = [], {}
for name, cols in models.items():
    X = design(cols)
    m = sm.Logit(y, X).fit(disp=0, cov_type="cluster", cov_kwds={"groups": gi})
    fits[name] = (m, cols)
    ci = m.conf_int()
    for j, term in enumerate(["first_move", *cols]):
        fair_rows.append({"model": name, "term": term, "coef_logit": m.params[j], "ci_low": ci[j, 0], "ci_high": ci[j, 1], "p_value": m.pvalues[j],
                          "coef_elo": m.params[j] * ELO, "elo_low": ci[j, 0] * ELO, "elo_high": ci[j, 1] * ELO, "loglik": m.llf, "n_games": int(m.nobs)})
fair = pd.DataFrame(fair_rows)
save_table(ctx, fair, "06_first_move_models", "Joint Bradley-Terry + geometry logit (agent effects not shown), scenario-clustered errors")
lr = {f"{a} vs {b}": float(stats.chi2.sf(2 * (fits[b][0].llf - fits[a][0].llf), len(fits[b][1]) - len(fits[a][1])))
      for a, b in (("M0: first move only", "M1: + centroid"), ("M1: + centroid", "M2: + centroid + hull"),
                   ("M2: + centroid + hull", "M3: + centroid + hull + symmetry"))}  # naive LR (ignores clustering), for reference

# Compensation: gamma + b_c dC + b_h dH = 0, bootstrap over scenarios
X2 = design(["dC", "dH"])
X1 = design(["dC"])
b2 = fits["M2: + centroid + hull"][0].params
b1 = fits["M1: + centroid"][0].params
boot2 = np.stack([logit_fit(X2, y, c[gi])[0][:3] for c in counts])
boot1 = np.stack([logit_fit(X1, y, c[gi])[0][:2] for c in counts])
comp_c = -b1[0] / b1[1]
comp_c_boot = -boot1[:, 0] / boot1[:, 1]
comp_c2 = -b2[0] / b2[1]
comp_c2_boot = -boot2[:, 0] / boot2[:, 1]
comp_h2 = -b2[0] / b2[2]
comp_h2_boot = -boot2[:, 0] / boot2[:, 2]
sd = sc[["dC", "dH"]].std()
frontier = pd.DataFrame([
    {"quantity": "Centroid offset dC* (squares), model M1", "estimate": comp_c, "ci_low": percentile_ci(comp_c_boot)[0], "ci_high": percentile_ci(comp_c_boot)[1],
     "share_of_draws_with_negative_slope": float(np.mean(boot1[:, 1] < 0))},
    {"quantity": "Centroid offset dC* (squares) at dH = 0, model M2", "estimate": comp_c2, "ci_low": percentile_ci(comp_c2_boot)[0], "ci_high": percentile_ci(comp_c2_boot)[1],
     "share_of_draws_with_negative_slope": float(np.mean(boot2[:, 1] < 0))},
    {"quantity": "Hull offset dH* (squares^2) at dC = 0, model M2", "estimate": comp_h2, "ci_low": percentile_ci(comp_h2_boot)[0], "ci_high": percentile_ci(comp_h2_boot)[1],
     "share_of_draws_with_negative_slope": float(np.mean(boot2[:, 2] < 0))},
    {"quantity": "Elo per square of centroid difference, M1", "estimate": b1[1] * ELO, "ci_low": percentile_ci(boot1[:, 1] * ELO)[0],
     "ci_high": percentile_ci(boot1[:, 1] * ELO)[1], "share_of_draws_with_negative_slope": float(np.mean(boot1[:, 1] < 0))},
    {"quantity": "First-move advantage at dC = dH = 0 (Elo), M2", "estimate": b2[0] * ELO, "ci_low": percentile_ci(boot2[:, 0] * ELO)[0],
     "ci_high": percentile_ci(boot2[:, 0] * ELO)[1], "share_of_draws_with_negative_slope": np.nan},
])
frontier["estimate_in_sd"] = [comp_c / sd.dC, comp_c2 / sd.dC, comp_h2 / sd.dH, np.nan, np.nan]
save_table(ctx, frontier, "06_compensation", "Equilibrium compensation: geometry offset that cancels White's first move (scenario bootstrap)")
sc_score = g.groupby("scenario_id").white_win.mean()
sc["white_score"] = sc.scenario_id.map(sc_score)
lin = b2[0] + b2[1] * sc.dC + b2[2] * sc.dH
sc["white_side_of_frontier"] = lin > 0
R["fairness"] = {"models": fair.to_dict("records"), "lr_p_naive": lr, "compensation": frontier.to_dict("records"),
                 "dC_sd": float(sd.dC), "dH_sd": float(sd.dH), "dC_range": [float(sc.dC.min()), float(sc.dC.max())],
                 "scenarios_white_side": int(sc.white_side_of_frontier.sum()), "scenarios": len(sc), "reference_agent": REF,
                 "gamma_m0_elo": float(fits["M0: first move only"][0].params[0] * ELO)}

fig, axes = plt.subplots(1, 2, figsize=(13, 5), layout="constrained")
ax = axes[0]
sct = ax.scatter(sc.dC, sc.dH, c=sc.white_score * 100, cmap="RdBu", vmin=10, vmax=90, s=40, edgecolor="white", linewidth=0.6)
xs = np.linspace(sc.dC.min() - 0.2, sc.dC.max() + 0.2, 200)
lines = np.stack([-(bb[0] + bb[1] * xs) / bb[2] for bb in boot2 if bb[2] != 0])
ax.plot(xs, -(b2[0] + b2[1] * xs) / b2[2], color=INK, lw=1.6, label="Fairness frontier (equal win chances)")
ax.fill_between(xs, *np.nanpercentile(lines, [2.5, 97.5], axis=0), color=MUTED, alpha=0.2, lw=0, label="95% band (scenario bootstrap)")
ax.axvline(0, color=MUTED, lw=0.6)
ax.axhline(0, color=MUTED, lw=0.6)
ax.set(xlabel="Centroid distance from centre, White − Black (squares)", ylabel="Convex hull area, White − Black (squares²)",
       ylim=(sc.dH.min() - 3, sc.dH.max() + 3), title="Scenarios coloured by White's paired-swap score")
ax.legend(loc="upper left", fontsize=8)
fig.colorbar(sct, ax=ax, label="White score (%)")
ax = axes[1]
bins = pd.qcut(sc.dC, 8)
obs = sc.groupby(bins, observed=True).agg(x=("dC", "mean"), y=("white_score", "mean"), n=("dC", "size"))
grid = np.linspace(sc.dC.min(), sc.dC.max(), 100)
curve = 1 / (1 + np.exp(-(b1[0] + b1[1] * grid)))
cb = np.stack([1 / (1 + np.exp(-(bb[0] + bb[1] * grid))) for bb in boot1])
ax.fill_between(grid, *np.percentile(cb, [2.5, 97.5], axis=0) * 100, color=SERIES[0], alpha=0.2, lw=0)
ax.plot(grid, curve * 100, color=SERIES[0], label="Model M1 (average agents)")
ax.plot(obs.x, obs.y * 100, "o", color=INK, ms=6, label="Observed, octiles of scenarios")
ax.axhline(50, color=MUTED, lw=0.8)
ax.axvline(comp_c, color=SERIES[1], ls="--", lw=1.2, label=f"Compensation dC* = {comp_c:.2f} squares")
ax.set(xlabel="Centroid distance from centre, White − Black (squares)", ylabel="P(White wins) (%)", title="Compensation curve")
ax.legend(fontsize=8)
save_figure(ctx, fig, "06_fairness_frontier")

# --------------------------------------------------------------------------- 3. regime taxonomy
log("3. regimes")
last = (t.groupby("game_id").turn.transform("max") == t.turn).to_numpy()
keys = pd.concat([t[["game_id", "turn"]].assign(turn=t.turn - 1), t.loc[last, ["game_id", "turn"]]], ignore_index=True)
s = s.merge(pd.concat([keys, region_metrics(np.concatenate([boards, after[last]]))], axis=1), on=["game_id", "turn"], validate="one_to_one")
s["separated"] = s.contested == 0
first_sep = s[s.separated].groupby("game_id").turn.min()
T1 = int(math.floor(P1 / BURN - 1e-9))  # last turn with p < p_c(partition)
T2 = int(math.floor(P2 / BURN - 1e-9))
REG = {"I": (1, T1), "II": (T1 + 1, T2), "III": (T2 + 1, int(g.total_turns.max()))}
NAME = {"I": "Opening (pre-disconnection)", "II": "Fragmentation (percolation squeeze)", "III": "Packing endgame (post-separation)"}
s["regime"] = pd.cut(s.turn, [0, T1, T2, 10**6], labels=["I", "II", "III"])
s.loc[s.turn == 0, "regime"] = np.nan
P_ = s.game_id.map(first_part)
S_ = s.game_id.map(first_sep)
s["regime_game"] = np.where(s.turn < P_, "I", np.where(s.turn.ge(S_) & S_.notna(), "III", "II"))
s.loc[s.turn == 0, "regime_game"] = None
lead = s.sort_values(["game_id", "turn"])
lead["flip"] = np.sign(lead.voronoi_king_margin) * np.sign(lead.groupby("game_id").voronoi_king_margin.shift()) < 0
s["flip"] = lead.flip
s["leader_wins"] = np.where(s.voronoi_king_margin == 0, np.nan, (s.voronoi_king_margin > 0) == (s.white_win == 1))
fit01 = pd.read_csv(ROOT / "output" / args.version / "tables" / "01_fit_by_turn.csv")
legal_by_turn = t.groupby("turn").legal_actions_count.mean()
desc = []
for r, (lo, hi) in REG.items():
    d = s[(s.turn >= lo) & (s.turn <= hi)]
    f = fit01[(fit01.turn >= lo) & (fit01.turn <= hi) & fit01.reliable]
    alive_start = int((g.total_turns >= lo).sum())
    desc.append({"regime": r, "name": NAME[r], "turns": f"{lo}–{hi}", "p_range": f"{lo * BURN:.2f}–{min(hi, int(g.total_turns.max())) * BURN:.2f}",
                 "positions": len(d), "games_entering": alive_start, "games_ending_here": int(((g.total_turns >= lo) & (g.total_turns <= hi)).sum()),
                 "mean_lambda2": d.fiedler_value.mean(), "share_partitioned": d.is_partitioned.mean(), "share_separated": d.separated.mean(),
                 "mean_contested_empties": d.contested.mean(), "mean_largest_region_share": d.largest_share.mean(),
                 "mean_mobility_per_side": (d.mobility_white + d.mobility_black).mean() / 2,
                 "mean_trapped_per_side": (d.trapped_white + d.trapped_black).mean() / 2,
                 "mean_legal_actions": legal_by_turn.loc[lo:hi + 1].mean(), "lead_flips_per_turn": d.flip.mean(),
                 "leader_win_rate": d.leader_wins.mean(), "r2_min": f.mcfadden_r2.min() if len(f) else np.nan,
                 "r2_max": f.mcfadden_r2.max() if len(f) else np.nan})
desc = pd.DataFrame(desc)
save_table(ctx, desc, "06_regime_descriptives", "Three empirical regimes: boundaries and descriptive statistics")

FEATS = ["voronoi_queen_margin", "voronoi_king_margin", "mobility_diff", "trapped_diff"]
live = s[~s.terminal & s.regime.notna()].copy()
for f_ in FEATS:
    grp = live.groupby("turn")[f_]
    live[f_ + "_z"] = (live[f_] - grp.transform("mean")) / grp.transform("std").replace(0, np.nan)


def vif(Z: np.ndarray) -> float:
    r_ = np.corrcoef(Z, rowvar=False)
    return float(np.diag(np.linalg.inv(r_)).max())


def regime_fit(d: pd.DataFrame, feats: list[str], label: str, spec: str) -> list[dict]:
    d = d.dropna(subset=[f + "_z" for f in feats])
    Z = d[[f + "_z" for f in feats]].to_numpy()
    X = sm.add_constant(Z)
    yy = d.white_win.to_numpy(float)
    groups = d.scenario_id.astype("category").cat.codes.to_numpy()
    m = sm.Logit(yy, X).fit(disp=0, maxiter=200, cov_type="cluster", cov_kwds={"groups": groups})
    oof = np.zeros(len(yy))
    for tr, te in GroupKFold(5).split(X, yy, groups):
        oof[te] = X[te] @ logit_fit(X[tr], yy[tr])[0]
    ci = m.conf_int()
    v = vif(Z)
    return [{"definition": label, "spec": spec, "regime": d.regime_key.iloc[0], "feature": f, "beta": m.params[j], "ci_low": ci[j, 0],
             "ci_high": ci[j, 1], "p_value": m.pvalues[j], "max_vif": v, "identified": v < 10, "mcfadden_r2": m.prsquared,
             "heldout_auc": roc_auc_score(yy, oof), "positions": int(m.nobs), "games": d.game_id.nunique()}
            for j, f in enumerate(feats, start=1)]


reg_rows = []
for label, col in (("population p_c boundaries", "regime"), ("each game's own events", "regime_game")):
    for r in ("I", "II", "III"):
        d = live[live[col] == r].assign(regime_key=r)
        reg_rows += regime_fit(d, FEATS, label, "full (4 features)")
        reg_rows += regime_fit(d, ["voronoi_king_margin", "mobility_diff", "trapped_diff"], label, "reduced (no queen margin)")
reg = pd.DataFrame(reg_rows)
reg["p_holm"] = np.nan
for key, d in reg.groupby(["definition", "spec"]):
    reg.loc[d.index, "p_holm"] = holm(d.p_value)
save_table(ctx, reg, "06_regime_weights", "Pooled logit per regime, within-turn standardized features, scenario-clustered errors, Holm within definition x spec")

fig, axes = plt.subplots(1, 2, figsize=(13.5, 4.4), layout="constrained")
ax = axes[0]
byt = s[s.turn > 0].groupby("turn").agg(lam=("fiedler_value", "mean"), part=("is_partitioned", "mean"), sep=("separated", "mean"))
alive = np.array([(g.total_turns >= k).mean() for k in byt.index])
ax.plot(byt.index * BURN, byt.lam / byt.lam.iloc[0], color=SERIES[0], label=r"Mean $\lambda_2$ (relative to turn 1)")
ax.plot(byt.index * BURN, byt.part, color=SERIES[1], ls="--", label="Share of live positions partitioned")
ax.plot(byt.index * BURN, byt.sep, color=SERIES[2], ls="-.", label="Share of live positions separated")
ax.plot(byt.index * BURN, alive, color=MUTED, ls=":", label="Share of games still running")
r2 = fit01[fit01.reliable]
ax.plot(r2.turn * BURN, r2.mcfadden_r2, color=SERIES[3], label="McFadden R² by turn (01)")
for (r, (lo, hi)), shade in zip(REG.items(), ("#f4f4f4", "#e8e8e8", "#f4f4f4")):
    ax.axvspan((lo - 0.5) * BURN, (hi + 0.5) * BURN, color=shade, zorder=0)
    ax.text((lo + min(hi, 46)) / 2 * BURN, 1.04, f"Regime {r}", ha="center", fontsize=9, color=INK)
ax.set(xlabel="Fire coverage p", ylabel="Share / relative value", ylim=(0, 1.1), xlim=(0, 0.92), title="Regime boundaries at the two percolation thresholds")
ax.legend(fontsize=7.5, loc="upper center", bbox_to_anchor=(0.5, -0.16), ncol=3)
ax = axes[1]
d = reg[(reg.definition == "population p_c boundaries") & (reg.spec == "reduced (no queen margin)")]
w = 0.26
for k, (f_, color) in enumerate(zip(["voronoi_king_margin", "mobility_diff", "trapped_diff"], SERIES)):
    e = d[d.feature == f_].set_index("regime").loc[["I", "II", "III"]]
    xk = np.arange(3) + (k - 1) * w
    ax.bar(xk, e.beta, w, color=color, label=f_)
    ax.errorbar(xk, e.beta, yerr=[e.beta - e.ci_low, e.ci_high - e.beta], fmt="none", ecolor=INK, elinewidth=1)
ax.axhline(0, color=MUTED, lw=0.8)
ax.set(xticks=range(3), xticklabels=[f"{r}\n{NAME[r]}" for r in ("I", "II", "III")], ylabel="Standardized β (95% CI)",
       title="Predictive weights per regime (reduced model)")
ax.tick_params(axis="x", labelsize=8)
ax.legend(fontsize=8)
save_figure(ctx, fig, "06_regimes")
R["regimes"] = {"turns": {k: list(v) for k, v in REG.items()}, "names": NAME, "descriptives": desc.to_dict("records"),
                "weights": reg.to_dict("records")}

# --------------------------------------------------------------------------- 4. complexity
log("4. complexity")


def queen_reach_max(size: int) -> int:
    best = 0
    for r in range(size):
        for c in range(size):
            k = 0
            for dr, dc in OFFS:
                rr, cc = r + dr, c + dc
                while 0 <= rr < size and 0 <= cc < size:
                    k += 1
                    rr += dr
                    cc += dc
            best = max(best, k)
    return best


def log10_multinomial(fires: int) -> float:
    e = SIZE**2 - 8 - fires
    return (math.lgamma(SIZE**2 + 1) - 2 * math.lgamma(5) - math.lgamma(fires + 1) - math.lgamma(e + 1)) / math.log(10)


def log10_sum(vals: list[float]) -> float:
    m = max(vals)
    return m + math.log10(sum(10 ** (v - m) for v in vals))


RQ = queen_reach_max(SIZE)
cx = [{"ruleset": "Tribal Wars", "fires_per_turn": 2, "max_turns": 46, "log10_states_upper": log10_sum([log10_multinomial(2 * k) for k in range(47)])},
      {"ruleset": "Standard Amazons", "fires_per_turn": 1, "max_turns": 92, "log10_states_upper": log10_sum([log10_multinomial(k) for k in range(93)])}]


def tree(legal: pd.Series, turns: pd.Series, mean_len: float) -> tuple[float, float, int]:
    by = np.log10(legal.clip(lower=1)).groupby(turns).mean()
    L = int(round(mean_len))
    return float(by.loc[1:L].sum()), float(10 ** by.loc[1]), int(legal.max())


tw_tree = tree(t.legal_actions_count, t.turn, g.total_turns.mean())
cx[0] |= {"mean_game_length": float(g.total_turns.mean()), "log10_game_tree": tw_tree[0], "geo_mean_branching_turn1": tw_tree[1],
          "max_legal_actions_observed": tw_tree[2]}
AMD = resolve(args.amazons_version)
if AMD is not None:
    am_rows = [(r["turn"], r["legal_actions_count"]) for r in map(json.loads, open(AMD / "trajectories.jsonl"))]
    am = pd.DataFrame(am_rows, columns=["turn", "legal"])
    am_len = pd.read_csv(AMD / "games.csv").total_turns.mean()
    am_tree = tree(am.legal, am.turn, am_len)
    cx[1] |= {"mean_game_length": float(am_len), "log10_game_tree": am_tree[0], "geo_mean_branching_turn1": am_tree[1],
              "max_legal_actions_observed": am_tree[2], "source": AMD.name}
cx = pd.DataFrame(cx)
cx["queen_reach_max"] = RQ
cx["branching_upper_bound"] = 4 * RQ * RQ
save_table(ctx, cx, "06_complexity", "State-space upper bounds and empirical game-tree complexity on 10x10 with 4 totems per side")
R["complexity"] = cx.to_dict("records")
# --------------------------------------------------------------------------- 5. random-deletion null model and lambda_2 steps
log("5. null model")
NULL_RUNS = 200
FLAT = np.zeros((3, 3, 3), bool)
FLAT[1] = True


def first_events(stack: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """For boards (runs, steps, 10, 10): first step with >1 empty component and first step with no contested region."""
    runs, steps = stack.shape[:2]
    flat = stack.reshape(-1, SIZE, SIZE)
    lab, _ = ndimage.label(flat == 0, structure=FLAT)
    pairs = np.unique(np.column_stack([np.repeat(np.arange(len(flat)), SIZE * SIZE), lab.reshape(-1)])[lab.reshape(-1) > 0], axis=0)
    comps = np.bincount(pairs[:, 0], minlength=len(flat)).reshape(runs, steps)
    reg = region_metrics(flat)
    contested = reg.contested.to_numpy().reshape(runs, steps)
    first = lambda m: np.where(m.any(1), m.argmax(1), np.nan)
    return first(comps > 1), first(contested == 0)


null_rows = []
for r_ in sc.itertuples():
    base = np.zeros((SIZE, SIZE), np.uint8)
    for code, squares in ((1, r_.board_white), (2, r_.board_black)):
        for q in squares:
            base[square(q)] = code
    empties = np.flatnonzero(base.ravel() == 0)
    order = np.stack([rng.permutation(empties) for _ in range(NULL_RUNS)])
    # one fire per step (k = 0..len(empties)); the 2-cell process is the same sequence observed at even k
    stack = np.repeat(base.ravel()[None, None, :], len(empties) + 1, axis=1).repeat(NULL_RUNS, axis=0)
    for k in range(1, len(empties) + 1):
        stack[np.arange(NULL_RUNS), k:, order[:, k - 1]] = 3
    part_k, sep_k = first_events(stack.reshape(NULL_RUNS, -1, SIZE, SIZE))
    for a_, b_ in zip(part_k, sep_k):
        null_rows.append({"scenario_id": r_.scenario_id, "partition_cells": a_, "separation_cells": b_})
null = pd.DataFrame(null_rows)


def med_cross(cells: pd.Series, step: int) -> float:
    """Median first-passage coverage when fires arrive `step` at a time (event observed after each step)."""
    k = np.ceil(cells / step) * step  # first observation at or after the event
    k = k.fillna(np.inf)
    return float(np.median(k)) / SIZE**2


null_summary = []
for ev, col, real in (("partition", "partition_cells", P1), ("separated", "separation_cells", P2)):
    mat = null.pivot_table(index="scenario_id", columns=null.groupby("scenario_id").cumcount(), values=col, aggfunc="first", dropna=False).to_numpy()
    boot = [med_cross(pd.Series(mat[d].ravel()), 2) for d in rng.integers(0, len(mat), (min(B, 300), len(mat)))]
    null_summary.append({"event": ev, "null_p_c_two_cells": med_cross(null[col], 2), "null_p_c_one_cell": med_cross(null[col], 1),
                         "null_ci_low": percentile_ci(boot)[0], "null_ci_high": percentile_ci(boot)[1], "null_mean": float(null[col].mean() / SIZE**2),
                         "null_share_reaching": float(null[col].notna().mean()), "observed_p_c": real})
null_summary = pd.DataFrame(null_summary)
save_table(ctx, null_summary, "06_null_percolation", "Random-deletion null model (static totems, uniform fire) vs observed p_c")

sp = s.sort_values(["game_id", "turn"])
dl = sp.groupby("game_id").fiedler_value.diff()
pre = sp.turn <= sp.game_id.map(first_part)
lam_steps = {"turn_pairs": int(dl.notna().sum()), "share_increase": float((dl > 1e-9).mean()),
             "max_drop": float(-dl.min()), "max_increase": float(dl.max()),
             "median_drop_pre_partition": float(-dl[pre & dl.notna()].median()),
             "q99_drop_pre_partition": float(-dl[pre & dl.notna()].quantile(0.01)),
             "share_increase_pre_partition": float((dl[pre] > 1e-9).mean())}
# Size of the smallest empty region at each game's first partition (is the first cut-off a single square?)
at_part = (A.turn == A.partition_turn).to_numpy()
smallest = []
for b_ in after[at_part]:
    lab, k_ = ndimage.label(b_ == 0, structure=np.ones((3, 3), bool))
    smallest.append(np.bincount(lab.ravel())[1:].min() if k_ > 1 else np.nan)
smallest = pd.Series(smallest).dropna()


def queen_graph_lambda2(size: int) -> float:
    """lambda_2 of the Laplacian of the Queen graph on an empty size x size board (every pair on a line is adjacent)."""
    cells = [(r, c) for r in range(size) for c in range(size)]
    adj = np.array([[float(a != b and (a[0] == b[0] or a[1] == b[1] or abs(a[0] - b[0]) == abs(a[1] - b[1]))) for b in cells] for a in cells])
    return float(np.sort(np.linalg.eigvalsh(np.diag(adj.sum(1)) - adj))[1])


init_part = sorted(s[(s.turn == 0) & s.is_partitioned].scenario_id.unique())
R["initially_partitioned_scenarios"] = init_part  # their games have first partition at turn 0, so no action precedes it
R["first_partition_smallest_region"] = {"games": len(smallest), "share_size_1": float((smallest == 1).mean()),
                                        "share_size_2": float((smallest == 2).mean()), "share_size_le_3": float((smallest <= 3).mean()),
                                        "median": float(smallest.median()), "max": int(smallest.max())}
R["queen_graph_lambda2_empty_board"] = queen_graph_lambda2(SIZE)
R["null_model"] = {"runs_per_scenario": NULL_RUNS, "summary": null_summary.to_dict("records")}
R["lambda2_steps"] = lam_steps
log(f"null {null_summary[['event', 'null_p_c_two_cells', 'observed_p_c']].to_dict('records')}; lambda2 steps {lam_steps}")
save_results(ctx, "06_deep_dive", R)
log(f"done: {OUT}")
print(bots[["family", "elo", "self_traps", "premature_self_traps", "early_move_dist", "early_arrow_dist", "mob_share", "mob_retention"]].round(3).to_string())
print(corr.round(4).to_string(index=False))
print(fam.round(4).to_string(index=False))
print(frontier.round(4).to_string(index=False))
print(desc.round(3).to_string(index=False))
print(reg[reg.definition == "population p_c boundaries"][["spec", "regime", "feature", "beta", "ci_low", "ci_high", "p_holm", "max_vif", "mcfadden_r2", "heldout_auc"]].round(3).to_string(index=False))
print(cx.round(2).to_string(index=False))
