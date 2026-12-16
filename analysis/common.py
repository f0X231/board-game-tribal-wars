"""Shared helpers: CLI/paths, dataset loading, statistics, tables and figure style."""
from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns
from scipy import ndimage

ROOT = Path(__file__).resolve().parent
BENCHMARK_DIR = ROOT.parent / "server" / "data" / "benchmark"
# Short version name -> folder actually written by the benchmark runner. Used only if
# BENCHMARK_DIR/<version> itself does not exist.
VERSION_ALIASES = {"v1.0": "v1.0-tribal-wars-full"}
SIZE = 10
SEED = 20261216

# Colour-blind-validated categorical order (blue, orange, aqua, yellow) + neutral inks.
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600"]
LINESTYLES = ["-", "--", "-.", ":"]
INK, MUTED, GRID = "#191919", "#666666", "#e4e4e4"
DIVERGING = matplotlib.colors.LinearSegmentedColormap.from_list("rd_bu", ["#dc3c3d", "#efefef", "#257de0"])
DIVERGING.set_bad("#ffffff")


@dataclass
class Context:
    version: str
    data: Path
    out: Path
    config: dict
    bootstrap: int

    @property
    def burn_per_turn(self) -> float:
        """Fire coverage added by each turn (two squares when the vacated square burns, else one)."""
        return (2 if self.config["burn_origin_square"] else 1) / SIZE**2


def get_context(description: str) -> Context:
    ap = argparse.ArgumentParser(description=description)
    ap.add_argument("--version", default="v1.0", help="dataset folder under server/data/benchmark/ (default: v1.0)")
    ap.add_argument("--bootstrap", type=int, default=1000, help="bootstrap iterations (default: 1000)")
    a = ap.parse_args()
    data = BENCHMARK_DIR / a.version
    if not data.is_dir() and a.version in VERSION_ALIASES:
        data = BENCHMARK_DIR / VERSION_ALIASES[a.version]
    if not data.is_dir():
        have = sorted(p.name for p in BENCHMARK_DIR.glob("*") if p.is_dir())
        ap.error(f"dataset {BENCHMARK_DIR / a.version} not found; available: {have}")
    out = ROOT / "output" / a.version
    for sub in ("figures", "tables", "results"):
        (out / sub).mkdir(parents=True, exist_ok=True)
    print(f"[{description}] data: {data}")
    style()
    return Context(a.version, data, out, json.loads((data / "experiment_config.json").read_text()), a.bootstrap)


# --------------------------------------------------------------------------- loading
def load_games(ctx: Context) -> pd.DataFrame:
    g = pd.read_csv(ctx.data / "games.csv")
    g["white_win"] = (g.winner == "white").astype(int)
    g["pair"] = g.game_id.str.extract(r"-(p\d+)-")[0]
    return g


def load_spatial(ctx: Context, games: pd.DataFrame) -> pd.DataFrame:
    s = pd.read_csv(ctx.data / "spatial_metrics.csv")
    s = s.merge(games[["game_id", "scenario_id", "white_win", "total_turns"]], on="game_id", validate="many_to_one")
    s["mobility_diff"] = s.mobility_white - s.mobility_black
    s["trapped_diff"] = s.trapped_white - s.trapped_black
    s["terminal"] = s.turn == s.total_turns
    return s


def load_scenarios(ctx: Context) -> pd.DataFrame:
    return pd.read_json(ctx.data / "initial_scenarios.jsonl", lines=True)


def square(sq: str) -> tuple[int, int]:
    """Algebraic square -> (row, col); a1 = (0, 0)."""
    return int(sq[1:]) - 1, ord(sq[0]) - 97


def load_trajectories(ctx: Context) -> tuple[pd.DataFrame, np.ndarray]:
    """Turn records plus boards (n, 10, 10) BEFORE each action: 0 empty, 1 white, 2 black, 3 fire."""
    meta, boards = [], []
    keep = ["game_id", "turn", "player", "agent", "legal_actions_count", "mobility_current",
            "mobility_opponent", "branching_factor", "think_ms", "fallback"]
    with open(ctx.data / "trajectories.jsonl") as fh:
        for line in fh:
            r = json.loads(line)
            mask = int(r["board_fire_bitmask"], 16)
            b = np.frombuffer(format(mask, "0100b").encode()[::-1], dtype=np.uint8) - 48
            b = (b * 3).reshape(SIZE, SIZE)
            for code, key in ((1, "board_white"), (2, "board_black")):
                for sq in r[key]:
                    b[square(sq)] = code
            act = r["selected_action"]
            meta.append([r[k] for k in keep] + [act["from"], act["to"], act["shoot"]])
            boards.append(b)
    return pd.DataFrame(meta, columns=keep + ["from", "to", "shoot"]), np.stack(boards)


def region_metrics(boards: np.ndarray) -> pd.DataFrame:
    """Component structure of the empty squares of each board.

    8-connected empty regions are exactly the components of the empty-cell Queen graph.
    `contested` counts empty squares in regions bordered by both armies; 0 = armies separated.
    """
    flat = np.zeros((3, 3, 3), bool)
    flat[1] = True  # 8-connectivity inside a board, none between boards
    empty = boards == 0
    labels, n = ndimage.label(empty, structure=flat)
    touched = []
    for code in (1, 2):
        near = ndimage.binary_dilation(boards == code, structure=flat) & empty
        hit = np.zeros(n + 1, bool)
        hit[labels[near]] = True
        touched.append(hit)
    both = touched[0] & touched[1]
    sizes = np.bincount(labels.ravel(), minlength=n + 1)
    sizes[0] = 0
    n_empty = empty.sum(axis=(1, 2))
    return pd.DataFrame({
        "empty": n_empty,
        "contested": both[labels].sum(axis=(1, 2)),
        "largest_share": sizes[labels].max(axis=(1, 2)) / np.maximum(n_empty, 1),
    })


# --------------------------------------------------------------------------- statistics
def logit_fit(X: np.ndarray, y: np.ndarray, w: np.ndarray | None = None, iters: int = 50) -> tuple[np.ndarray, float, bool]:
    """Newton logistic MLE (y may be a proportion, w its count) -> (beta, log-likelihood, converged)."""
    w = np.ones(len(y)) if w is None else w
    beta = np.zeros(X.shape[1])

    def loglik(b: np.ndarray) -> float:
        eta = X @ b
        return float(np.sum(w * (y * eta - np.logaddexp(0, eta))))

    ll = loglik(beta)
    for _ in range(iters):
        p = 1 / (1 + np.exp(-np.clip(X @ beta, -500, 500)))
        grad = X.T @ (w * (y - p))
        hess = (X * (w * p * (1 - p))[:, None]).T @ X
        step = np.linalg.lstsq(hess, grad, rcond=None)[0]
        scale = 1.0
        while (new := loglik(beta + scale * step)) < ll - 1e-9 and scale > 1e-6:
            scale /= 2
        beta = beta + scale * step
        if abs(new - ll) < 1e-9 * (1 + abs(ll)):
            return beta, new, bool(np.abs(beta).max() < 50)
        ll = new
    return beta, ll, False


def percentile_ci(x) -> tuple[float, float]:
    lo, hi = np.nanpercentile(np.asarray(x, float), [2.5, 97.5])
    return float(lo), float(hi)


def cluster_mean(values: pd.Series, clusters: pd.Series, B: int, rng: np.random.Generator) -> tuple[float, float, float]:
    """Mean with a 95% CI from resampling whole clusters (scenarios)."""
    a = pd.DataFrame({"v": values.astype(float).to_numpy(), "c": clusters.to_numpy()}).groupby("c").v.agg(["sum", "size"]).to_numpy()
    idx = rng.integers(0, len(a), (B, len(a)))
    tot = a[idx].sum(axis=1)
    return (float(values.mean()), *percentile_ci(tot[:, 0] / tot[:, 1]))


def holm(p) -> np.ndarray:
    p = np.asarray(p, float)
    order = np.argsort(p)
    adj = np.maximum.accumulate(p[order] * (len(p) - np.arange(len(p))))
    out = np.empty(len(p))
    out[order] = np.minimum(adj, 1)
    return out


# --------------------------------------------------------------------------- output
def fmt(v) -> str:
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return "–"
    if isinstance(v, (bool, np.bool_)):
        return "yes" if v else "no"
    if isinstance(v, (float, np.floating)):
        if v != 0 and abs(v) < 1e-3:
            return f"{v:.1e}"
        return f"{v:.1f}" if abs(v) >= 100 else f"{v:.3f}"
    return str(v)


def save_table(ctx: Context, df: pd.DataFrame, name: str, caption: str) -> None:
    """Writes tables/<name>.csv (full precision) and a booktabs tables/<name>.tex."""
    df.to_csv(ctx.out / "tables" / f"{name}.csv", index=False)

    def esc(x) -> str:
        s = fmt(x).replace("\\", r"\textbackslash{}").replace("–", "--")
        for ch in "&%#_$":
            s = s.replace(ch, "\\" + ch)
        return s.replace("|", r"\textbar{}").replace("<", r"\textless{}").replace(">", r"\textgreater{}")

    spec = "".join("r" if pd.api.types.is_numeric_dtype(df[c]) else "l" for c in df)
    rows = [" & ".join(map(esc, r)) + r" \\" for r in df.itertuples(index=False)]
    tex = [r"\begin{table}[htbp]", r"\centering", rf"\caption{{{esc(caption)}}}", rf"\label{{tab:{name}}}",
           rf"\begin{{tabular}}{{{spec}}}", r"\toprule", " & ".join(map(esc, df.columns)) + r" \\", r"\midrule",
           *rows, r"\bottomrule", r"\end{tabular}", r"\end{table}", ""]
    (ctx.out / "tables" / f"{name}.tex").write_text("\n".join(tex))


def save_results(ctx: Context, name: str, results: dict) -> None:
    def default(o):
        if isinstance(o, np.generic):
            return o.item()
        raise TypeError(type(o))

    (ctx.out / "results" / f"{name}.json").write_text(json.dumps(results, indent=2, default=default))


def style() -> None:
    sns.set_theme(style="ticks", rc={
        "figure.dpi": 100, "savefig.dpi": 300, "axes.spines.top": False, "axes.spines.right": False,
        "axes.edgecolor": "#b5b5b5", "axes.labelcolor": INK, "text.color": INK, "xtick.color": MUTED,
        "ytick.color": MUTED, "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6,
        "axes.titlesize": 11, "axes.titleweight": "bold", "axes.titlelocation": "left",
        "axes.labelsize": 10, "legend.frameon": False, "legend.fontsize": 9, "lines.linewidth": 1.8,
    })


def save_figure(ctx: Context, fig: plt.Figure, name: str) -> None:
    fig.savefig(ctx.out / "figures" / f"{name}.png", dpi=300, bbox_inches="tight")
    plt.close(fig)
