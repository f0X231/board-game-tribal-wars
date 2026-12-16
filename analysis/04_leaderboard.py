"""Bradley-Terry Elo with a first-move term, head-to-head matrix and paired significance tests.

P(White beats Black) = logistic(theta_white - theta_black + gamma). Ratings are centred on 1500.
Bootstrap resamples scenarios, because the games on one scenario share its starting position.
"""
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy import stats

from common import (DIVERGING, INK, MUTED, SEED, SERIES, get_context, holm, load_games, logit_fit, percentile_ci,
                    save_figure, save_results, save_table)

ELO = 400 / np.log(10)
ctx = get_context("04 leaderboard")
rng = np.random.default_rng(SEED)
g = load_games(ctx)
agents = sorted(ctx.config["agents"])
k = len(agents)
idx = {a: i for i, a in enumerate(agents)}
cells = [(i, j) for i in range(k) for j in range(k) if i != j]
cell_of = {c: n for n, c in enumerate(cells)}
X = np.zeros((len(cells), k + 1))  # agent columns + White's first-move term; lstsq takes the centred solution
for n, (i, j) in enumerate(cells):
    X[n, [i, j, k]] = 1, -1, 1

scen = np.sort(g.scenario_id.unique())
wins, games = np.zeros((len(scen), len(cells))), np.zeros((len(scen), len(cells)))
si = np.searchsorted(scen, g.scenario_id)
ci = np.array([cell_of[idx[a], idx[b]] for a, b in zip(g.agent_white, g.agent_black)])
np.add.at(wins, (si, ci), g.white_win)
np.add.at(games, (si, ci), 1)


def fit(w: np.ndarray, n: np.ndarray) -> tuple[np.ndarray, float]:
    beta, ll, converged = logit_fit(X, w / n, n)
    if not converged:
        raise RuntimeError("Bradley-Terry fit did not converge")
    beta[:k] -= beta[:k].mean()
    return beta * ELO, ll


W, N = wins.sum(0), games.sum(0)
elo, ll = fit(W, N)
boot = np.stack([fit(wins[d].sum(0), games[d].sum(0))[0] for d in rng.integers(0, len(scen), (ctx.bootstrap, len(scen)))])
ranks = (-boot[:, :k]).argsort(1).argsort(1) + 1

# Goodness of fit: significant lack of fit = matchup effects a single rating cannot express
rate = W / N
with np.errstate(divide="ignore", invalid="ignore"):
    sat = np.nansum(np.where(rate > 0, W * np.log(rate), 0) + np.where(rate < 1, (N - W) * np.log(1 - rate), 0))
deviance, dof = 2 * (sat - ll), len(cells) - k

order = np.argsort(-elo[:k])
score = np.full((k, k), np.nan)
for i, j in cells:
    a, b = cell_of[i, j], cell_of[j, i]
    score[i, j] = (W[a] + N[b] - W[b]) / (N[a] + N[b])
board = pd.DataFrame([{
    "rank": r + 1, "agent": agents[i], "elo": 1500 + elo[i], "ci_low": 1500 + percentile_ci(boot[:, i])[0],
    "ci_high": 1500 + percentile_ci(boot[:, i])[1], "win_rate": np.nanmean(score[i]),
    "white_win_rate": g[g.agent_white == agents[i]].white_win.mean(), "black_win_rate": 1 - g[g.agent_black == agents[i]].white_win.mean(),
    "p_best": np.mean(ranks[:, i] == 1), "rank_low": int(np.percentile(ranks[:, i], 2.5)), "rank_high": int(np.ceil(np.percentile(ranks[:, i], 97.5))),
} for r, i in enumerate(order)])
save_table(ctx, board, "04_leaderboard", "Bradley-Terry Elo leaderboard")
names = [agents[i] for i in order]
matrix = pd.DataFrame(score[np.ix_(order, order)], columns=names)
matrix.insert(0, "agent", names)
save_table(ctx, matrix, "04_head_to_head", "Head-to-head win rate, row agent against column agent")

# Paired tests: exact McNemar on scenarios where one agent won with both colours
tests = []
for x, i in enumerate(order):
    for j in order[x + 1:]:
        a = wins[:, cell_of[i, j]] + games[:, cell_of[j, i]] - wins[:, cell_of[j, i]]
        both, neither = int((a == 2).sum()), int((a == 0).sum())
        tests.append({"agent_a": agents[i], "agent_b": agents[j], "win_rate_a": score[i, j], "a_won_both": both,
                      "b_won_both": neither, "split": int((a == 1).sum()), "elo_diff": elo[i] - elo[j],
                      "p_value": stats.binomtest(both, both + neither).pvalue if both + neither else 1.0})
tests = pd.DataFrame(tests)
tests["p_holm"] = holm(tests.p_value)
tests["significant"] = tests.p_holm < 0.05
save_table(ctx, tests, "04_paired_tests", "Paired exact McNemar tests, Holm-adjusted")

fig, ax = plt.subplots(figsize=(8, 4.4))
ypos = np.arange(k)[::-1]
ax.hlines(ypos, board.ci_low, board.ci_high, color=SERIES[0], lw=2)
ax.plot(board.elo, ypos, "o", ms=8, color=SERIES[0], mec="white", mew=1.5)
for y, r in zip(ypos, board.itertuples()):
    ax.text(r.ci_high + 6, y, f"{r.elo:.0f}", va="center", fontsize=9, color=INK)
ax.axvline(1500, color=MUTED, lw=0.8)
ax.set(yticks=ypos, yticklabels=board.agent, xlabel="Bradley-Terry Elo (mean 1500), 95% CI", xlim=(None, board.ci_high.max() + 35))
ax.grid(axis="y", visible=False)
ax.set_title("Agent strength")
save_figure(ctx, fig, "04_elo_leaderboard")

M = score[np.ix_(order, order)] * 100
fig, ax = plt.subplots(figsize=(8.4, 7), layout="constrained")
im = ax.imshow(np.ma.masked_invalid(M), cmap=DIVERGING, vmin=0, vmax=100)
for r in range(k):
    for c in range(k):
        if r != c:
            ax.text(c, r, f"{M[r, c]:.0f}", ha="center", va="center", fontsize=9, color=INK if 12 < M[r, c] < 88 else "white")
ax.set_xticks(range(k), names, rotation=40, ha="right")
ax.set_yticks(range(k), names)
ax.tick_params(length=0)
ax.grid(False)
for sp in ax.spines.values():
    sp.set_visible(False)
ax.set_title("Head-to-head win rate (%), row against column")
fig.colorbar(im, ax=ax, shrink=0.7, label="Row agent's win rate (%)")
save_figure(ctx, fig, "04_head_to_head")

save_results(ctx, "04_leaderboard", {
    "leaderboard": board.to_dict("records"), "first_move_elo": elo[k], "first_move_ci": percentile_ci(boot[:, k]),
    "deviance": deviance, "dof": dof, "gof_p": float(stats.chi2.sf(deviance, dof)), "games_per_pair": float(N[0] * 2),
    "tests": len(tests), "significant": int(tests.significant.sum()),
    "not_significant": tests[~tests.significant][["agent_a", "agent_b", "win_rate_a", "p_holm"]].to_dict("records"),
    "upsets": tests[(tests.win_rate_a < 0.5)][["agent_a", "agent_b", "win_rate_a", "p_holm"]].to_dict("records"),
})
print(board.to_string(index=False), tests.to_string(index=False), f"first move {elo[k]:.1f} {percentile_ci(boot[:, k])}  GOF {deviance:.1f}/{dof} p={stats.chi2.sf(deviance, dof):.2g}", sep="\n")
