"""Runs 00-04 in order and compiles output/<version>/RESULTS_SUMMARY.md from their results.

Usage: analysis/.venv/bin/python analysis/run_all.py --version v1.0
"""
import json
import subprocess
import sys
import time

import pandas as pd

from common import ROOT, fmt, get_context

SCRIPTS = ["00_audit", "01_phase_transition", "02_opening_geometry", "03_percolation", "04_leaderboard"]
EVENT_NAMES = {"partition": "Any pocket cut off (λ₂ < 0.01)", "fragmented": "Largest region < 50% of empties",
               "separated": "Armies fully separated"}


def md(df: pd.DataFrame) -> str:
    rows = [list(df.columns), ["---"] * df.shape[1], *[[fmt(v) for v in r] for r in df.itertuples(index=False)]]
    return "\n".join("| " + " | ".join(str(x).replace("|", "\\|") for x in r) + " |" for r in rows)


def pct(x: float) -> str:
    return f"{100 * x:.1f}%"


def ci(lo: float, hi: float, f=lambda x: f"{x:.3f}") -> str:
    return f"[{f(lo)}, {f(hi)}]"


def summary(ctx, r: dict) -> str:
    a, p, o, c, b = (r[s] for s in SCRIPTS)
    r2 = {int(k): v for k, v in p["r2"].items()}
    shown = [t for t in (1, *range(5, 91, 5)) if t in r2]
    thr, lock = pd.DataFrame(c["thresholds"]), pd.DataFrame(c["lock_in"])
    reg = pd.DataFrame(o["regressions"])
    board = pd.DataFrame(b["leaderboard"])
    f = c["fiedler"]
    half = p["r2_half_turn"]
    gof = "adequate" if b["gof_p"] >= 0.05 else "rejected: some matchups deviate from a single rating scale"
    warn = "\n".join(f"- **{w['check']}**: {w['detail']}" for w in a["warnings"]) or "- none"
    unresolved = ", ".join(f"{t['agent_a']} / {t['agent_b']}" for t in b["not_significant"]) or "none"
    return f"""# Results summary: {ctx.version}

Dataset `{a['data_folder']}` (ruleset `{a['ruleset']}`): {a['games']:,} games, {a['scenarios']} scenarios, {a['agents']} agents, {a['positions']:,} positions.
All confidence intervals are 95% and resample or cluster by scenario.

## 0. Data audit
{a['passed']} checks passed, {a['failed']} failed, {len(a['warnings'])} warning(s). Game length {a['min_turns']}–{a['max_turns']} turns (mean {a['mean_turns']:.1f}).

{warn}

## 1. Phase transition
Terminal positions are excluded. Cross-validation holds out whole scenarios.

{md(pd.DataFrame([{"turn": t, "McFadden R²": r2[t]["r2"], "held-out R²": r2[t]["cv"], "held-out AUC": r2[t]["auc"]} for t in shown]))}

- Held-out R² rises by a median of {p['rise_median']:.3f} per turn up to its peak of {p['peak_r2']:.2f} at turn {p['peak_turn']}. The fastest rise is {p['rise_max']:.3f} per turn around turn {p['steepest_rise_turn']}{f", and it first reaches 0.5 at turn {half}" if half else ""} (2-turn averages). A maximum close to the median means a gradual build-up, not an abrupt transition.
- After the peak only long, close games are still running, so a late fall in R² reflects which games remain.
- Largest standardized weight by turn: {"; ".join(f"turns {g['from_turn']}–{g['to_turn']} `{g['feature']}` (bootstrap support {g['mean_support']:.0%})" for g in p['regimes'])}.
- Individual weights are reported for turns {p['weight_turns'][0]}–{p['weight_turns'][1]} only. Later, the two Voronoi margins are nearly identical (VIF ≥ {p['max_vif_limit']}) and their separate weights are not identified.
- Turns without a finite estimate: {p['unfitted_turns'] or 'none'}.

{md(pd.DataFrame(p['peaks']))}

`beta_alone` is the weight when the feature is the only predictor at that turn. A sign change against `beta` means the effect is conditional on the other features.

![weights](figures/01_feature_weights.png)
![R2](figures/01_mcfadden_r2.png)

## 2. Opening geometry
- White (first mover) wins {pct(o['white_rate'][0])} {ci(*o['white_rate'][1:], pct)}.
- Colour-swapped twins: {o['white_both']} won twice by White, {o['black_both']} twice by Black, {o['split']} split.
- White's skill-neutral score ranges from {pct(o['score_min'])} to {pct(o['score_max'])} across scenarios.
- Positional heatmap vs shuffled scenarios: p = {o['heatmap_p_raw']:.3f} (squares), p = {o['heatmap_p_d4']:.3f} (pooled over symmetries). Best group: {', '.join(o['best_d4']['squares'])} ({pct(o['best_d4']['win_rate'])}); worst: {', '.join(o['worst_d4']['squares'])} ({pct(o['worst_d4']['win_rate'])}). Single squares rest on a median of {o['median_scenarios_per_square']:.0f} scenarios, so read the pooled map.

Coefficients are per standard deviation. `centroid_diff` and `hull_diff` are White minus Black.

{md(reg)}

![heatmap](figures/02_positional_heatmap.png)
![scatter](figures/02_geometry_scatter.png)

## 3. Percolation
p_c is the fire coverage at which half of all games have had the event. Fire coverage is exactly {a['burn_per_turn']:.2f} × turn, so coverage and turn cannot be separated statistically.

{md(pd.DataFrame({"event": thr.event.map(EVENT_NAMES), "p_c": thr.p_c, "95% CI": [ci(x, y) for x, y in zip(thr.ci_low, thr.ci_high)], "turn": thr.turn_at_p_c, "logistic width": thr.width, "games reaching it": thr.games_reaching, "median turns left": thr.median_turns_left}))}

- Mean λ₂ falls from {f['initial']:.2f} as about exp(−{f['rate']:.1f} p), rate CI {ci(*f['rate_ci'], lambda x: f"{x:.1f}")}, log-scale R² = {f['r2']:.3f} for p ≤ {f['fit_max_p']:.2f}. The local rate goes from {f['local_rate_start']:.1f} to {f['local_rate_end']:.1f}, so a pure exponential is an approximation.
- These are finite-size thresholds for a 10×10 board with fire placed by players, not critical points of random percolation.

**Lock-in** (criterion: lower CI bound ≥ {c['lock_in_criterion']:.0%} for the side with more king-distance territory)

{md(pd.DataFrame({"event": lock.event.map(EVENT_NAMES), "leader wins": lock.leader_win_rate.map(pct), "95% CI": [ci(x, y, pct) for x, y in zip(lock.ci_low, lock.ci_high)], "gain vs same turn without event": [f"{100 * g:+.1f} pp {ci(x, y, lambda v: f'{100 * v:+.1f}')}" for g, x, y in zip(lock.same_turn_gain, lock.gain_low, lock.gain_high)], "games where lead flips later": lock.games_flipping_after.map(pct), "locked in": lock.locked_in}))}

Leader's win rate at army separation, by size of the territory lead:

{md(pd.DataFrame(c['by_margin']))}

![percolation](figures/03_percolation_curves.png)
![fiedler](figures/03_fiedler_decay.png)
![lock-in](figures/03_lock_in.png)

## 4. Leaderboard
{md(board[["rank", "agent", "elo", "ci_low", "ci_high", "win_rate", "white_win_rate", "black_win_rate", "p_best", "rank_low", "rank_high"]])}

- Moving first is worth {b['first_move_elo']:.1f} Elo {ci(*b['first_move_ci'], lambda x: f"{x:.1f}")}.
- Bradley-Terry goodness of fit: deviance {b['deviance']:.1f} on {b['dof']} df, p = {b['gof_p']:.3f} ({gof}).
- {b['significant']} of {b['tests']} pairs differ significantly (exact paired test, Holm-adjusted). Unresolved: {unresolved}.

![elo](figures/04_elo_leaderboard.png)
![head-to-head](figures/04_head_to_head.png)

Every table is in `tables/` as CSV (full precision) and LaTeX (booktabs).
"""


def main() -> None:
    ctx = get_context("run all")
    for s in SCRIPTS:
        start = time.time()
        code = subprocess.run([sys.executable, str(ROOT / f"{s}.py"), "--version", ctx.version, "--bootstrap", str(ctx.bootstrap)]).returncode
        if code:
            sys.exit(f"{s}.py failed (exit {code}); summary not written")
        print(f"--- {s} finished in {time.time() - start:.1f} s\n", flush=True)
    results = {s: json.loads((ctx.out / "results" / f"{s}.json").read_text()) for s in SCRIPTS}
    path = ctx.out / "RESULTS_SUMMARY.md"
    path.write_text(summary(ctx, results))
    print(f"Wrote {path}")


if __name__ == "__main__":
    main()
