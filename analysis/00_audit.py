"""Data integrity audit. Exits non-zero if a hard check fails; anomalies are reported as warnings."""
import sys

import numpy as np
import pandas as pd

from common import get_context, load_games, load_scenarios, load_spatial, load_trajectories, save_results, save_table

ctx = get_context("00 audit")
g, sc = load_games(ctx), load_scenarios(ctx)
s = load_spatial(ctx, g)
t, boards = load_trajectories(ctx)
cfg = ctx.config
checks: list[dict] = []


def check(name: str, ok, detail, hard: bool = True) -> None:
    checks.append({"check": name, "status": "PASS" if ok else ("FAIL" if hard else "WARN"), "detail": str(detail)})


# Row counts
check("games.csv row count", len(g) == cfg["games_planned"], f"{len(g)} of {cfg['games_planned']} planned")
played = set(g.scenario_id)
check("played scenarios match the config and are all defined", played == set(cfg["scenario_ids"]) and played <= set(sc.scenario_id),
      f"{len(played)} played, {len(sc)} defined")
check("spatial rows = sum(total_turns + 1)", len(s) == (g.total_turns + 1).sum(), len(s))
check("trajectory rows = sum(total_turns)", len(t) == g.total_turns.sum(), len(t))
check("unique keys", not (g.game_id.duplicated().any() or s.duplicated(["game_id", "turn"]).any()
                          or t.duplicated(["game_id", "turn"]).any()), "game_id; (game_id, turn)")

# Termination
reasons = g.termination_reason.value_counts().to_dict()
check("all games ended by no_legal_moves", set(reasons) == {"no_legal_moves"}, reasons)
check("winner is white or black", g.winner.isin(["white", "black"]).all(), g.winner.value_counts().to_dict())
check("winner made the last move (parity)", ((g.total_turns % 2 == 1) == (g.winner == "white")).all(),
      "White wins exactly when total_turns is odd")

# Paired symmetry
pairs = g.pivot(index=["scenario_id", "pair"], columns="swap", values=["agent_white", "agent_black"])
mirrored = ((pairs["agent_white"][0] == pairs["agent_black"][1]) & (pairs["agent_black"][0] == pairs["agent_white"][1])).all()
check("every (scenario, pair) has a colour-swapped twin", mirrored and (g.groupby(["scenario_id", "pair"]).size() == 2).all(),
      f"{len(pairs)} twins")
cells = g.groupby(["agent_white", "agent_black"]).size()
n_agents = len(cfg["agents"])
check("balanced colour x opponent design", len(cells) == n_agents * (n_agents - 1) and cells.nunique() == 1,
      f"{len(cells)} cells x {cells.iloc[0]} games")

# Nulls
nulls = {**{f"games.{k}": v for k, v in g.drop(columns="error_msg").isna().sum().items()},
         **{f"spatial.{k}": v for k, v in s.drop(columns="partition_turn").isna().sum().items()},
         **{f"trajectories.{k}": v for k, v in t.isna().sum().items()}}
check("no unexpected nulls", not any(nulls.values()), {k: v for k, v in nulls.items() if v} or "none")
check("partition_turn null only before partition",
      (s.partition_turn.isna() == ~s.groupby("game_id").is_partitioned.cummax()).all(), "consistent with is_partitioned")

# Cross-file consistency
check("fire coverage = burn rate x turn", np.allclose(s.fire_coverage_ratio, s.turn * ctx.burn_per_turn),
      f"{ctx.burn_per_turn:.2f} per turn: coverage and turn are the same variable")
before = t.assign(turn=t.turn - 1).merge(s, on=["game_id", "turn"], how="left", validate="one_to_one")
mover_white = (before.player_x == "white").to_numpy()
check("mobility agrees between trajectories and spatial", (before.mobility_current.to_numpy() ==
      np.where(mover_white, before.mobility_white, before.mobility_black)).all(), f"{len(before)} positions")
check("fire bitmask agrees with spatial", np.allclose((boards == 3).sum(axis=(1, 2)) / 100, before.fire_coverage_ratio), f"{len(before)} positions")
check("four totems per side on every board", ((boards == 1).sum(axis=(1, 2)) == 4).all() and ((boards == 2).sum(axis=(1, 2)) == 4).all(), "all boards")

# Anomalies
fb = t[t.fallback]
check("no fallback turns", fb.empty, f"{len(fb)} of {len(t)}: " + ", ".join(fb.game_id + " turn " + fb.turn.astype(str)), hard=False)
slow = t[t.think_ms > cfg["hard_ceiling_ms"]]
check("think_ms within ceiling", slow.empty, "; ".join(
    f"{r.game_id} turn {r.turn} ({r.agent}): {r.think_ms / 1000:.0f} s" for r in slow.itertuples()) or "max ok", hard=False)

df = pd.DataFrame(checks)
print(df.to_string(index=False))
save_table(ctx, df, "00_audit", "Data integrity audit")
save_results(ctx, "00_audit", {
    "games": len(g), "scenarios": len(played), "positions": len(s), "turns": len(t), "agents": n_agents,
    "ruleset": cfg["ruleset"], "data_folder": ctx.data.name, "burn_per_turn": ctx.burn_per_turn, "termination": reasons,
    "white_wins": int(g.white_win.sum()), "mean_turns": g.total_turns.mean(), "min_turns": g.total_turns.min(),
    "max_turns": g.total_turns.max(), "failed": int((df.status == "FAIL").sum()),
    "warnings": df[df.status == "WARN"].to_dict("records"), "passed": int((df.status == "PASS").sum()),
})
sys.exit(int((df.status == "FAIL").any()))
