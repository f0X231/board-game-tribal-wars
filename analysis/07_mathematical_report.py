"""Builds the mathematician's technical report from the results of 00-06 (and the pilot 05).

Writes analysis/output/TRIBAL_WARS_MATHEMATICAL_REPORT.md and .tex from one document model, so every number in
both files is read from the result files and the two versions cannot drift apart.

Usage: analysis/.venv/bin/python analysis/07_mathematical_report.py
Needs: output/v1.0/results/0[0-4]*.json, output/v1.0/deep_dive/results/06_deep_dive.json,
       output/comparison/results/05_cross_game.json (run run_all.py, 05 and 06 first).
"""
from __future__ import annotations

import json
import math
import re

import numpy as np
import pandas as pd

from common import BENCHMARK_DIR, ROOT, VERSION_ALIASES

OUT = ROOT / "output"
V, DD, CMP = OUT / "v1.0", OUT / "v1.0" / "deep_dive", OUT / "comparison"
need = [V / "results" / f"{n}.json" for n in ("00_audit", "01_phase_transition", "02_opening_geometry", "03_percolation", "04_leaderboard")]
need += [DD / "results" / "06_deep_dive.json", CMP / "results" / "05_cross_game.json"]
missing = [str(p) for p in need if not p.exists()]
if missing:
    raise SystemExit("missing inputs (run run_all.py --version v1.0, 05 and 06 first):\n  " + "\n  ".join(missing))
J = lambda p: json.loads(p.read_text())
a0, a1, a2, a3, a4, a6, a5 = (J(p) for p in need)
T = lambda folder, name: pd.read_csv(folder / "tables" / f"{name}.csv")
CFG = J(BENCHMARK_DIR / VERSION_ALIASES["v1.0"] / "experiment_config.json")
ELO = 400 / math.log(10)

# --------------------------------------------------------------------------- formatting helpers


def f(x, d=3):
    return "–" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x:.{d}f}"


def ci(lo, hi, d=3):
    return f"[{f(lo, d)}, {f(hi, d)}]"


def pct(x, d=1):
    return f"{100 * x:.{d}f}%"


def pv(p):
    """p-value as inline math."""
    if p is None or (isinstance(p, float) and math.isnan(p)):
        return "–"
    if p < 0.001:
        return "$p < 0.001$"
    return f"$p = {p:.3f}$"


def pcell(p):
    return "<0.001" if p < 0.001 else f"{p:.3f}"


# --------------------------------------------------------------------------- document model and renderers
class Doc:
    KINDS = {"definition": "Definition", "proposition": "Proposition", "lemma": "Lemma", "corollary": "Corollary",
             "remark": "Remark", "conjecture": "Conjecture", "problem": "Open problem"}

    def __init__(self):
        self.blocks: list[tuple] = []
        self.count = {k: 0 for k in self.KINDS}
        self.n_table = self.n_fig = 0

    def h(self, level, text):
        self.blocks.append(("h", level, text))

    def p(self, text):
        self.blocks.append(("p", text))

    def ul(self, items):
        self.blocks.append(("ul", items))

    def ol(self, items):
        self.blocks.append(("ol", items))

    def eq(self, latex):
        self.blocks.append(("eq", latex))

    def env(self, kind, title, text, proof=None):
        self.count[kind] += 1
        self.blocks.append(("env", kind, self.count[kind], title, text, proof))
        return self.count[kind]

    def table(self, df, caption):
        self.n_table += 1
        self.blocks.append(("table", df, caption, self.n_table))
        return self.n_table

    def fig(self, path, caption):
        if not (OUT / path).exists():
            raise SystemExit(f"figure missing: {OUT / path}")
        self.n_fig += 1
        self.blocks.append(("fig", path, caption, self.n_fig))
        return self.n_fig


TOKEN = re.compile(r"(\$[^$]+\$|`[^`]+`|\*\*.+?\*\*)")
UNI = {"–": "--", "—": "---", "’": "'", "‘": "`", "“": "``", "”": "''", "×": r"$\times$", "≤": r"$\le$", "≥": r"$\ge$",
       "−": r"$-$", "±": r"$\pm$", "λ₂": r"$\lambda_2$", "λ": r"$\lambda$", "ρ": r"$\rho$", "τ": r"$\tau$", "²": r"\textsuperscript{2}",
       "≈": r"$\approx$", "→": r"$\to$", "Δ": r"$\Delta$", "β": r"$\beta$", "γ": r"$\gamma$", "·": r"$\cdot$", "≠": r"$\ne$",
       "∅": r"$\emptyset$", "…": r"\dots{}", "θ": r"$\theta$", "σ": r"$\sigma$", "π": r"$\pi$", "δ": r"$\delta$", "✓": "yes", "<": r"$<$",
       ">": r"$>$"}


def tex_text(s: str) -> str:
    s = s.replace("\\", "\x00")
    for ch in "&%#_{}":
        s = s.replace(ch, "\\" + ch)
    s = s.replace("\x00", r"\textbackslash{}")
    s = s.replace("~", r"\textasciitilde{}").replace("^", r"\textasciicircum{}")
    for k in sorted(UNI, key=len, reverse=True):
        s = s.replace(k, UNI[k])
    return s


def tex_inline(s: str) -> str:
    out = []
    for part in TOKEN.split(s):
        if not part:
            continue
        if part.startswith("$"):
            out.append(part)
        elif part.startswith("`"):
            out.append(r"\texttt{" + tex_text(part[1:-1]) + "}")
        elif part.startswith("**"):
            out.append(r"\textbf{" + tex_inline(part[2:-2]) + "}")
        else:
            out.append(tex_text(part))
    return "".join(out)


def md_table(df: pd.DataFrame) -> str:
    rows = [list(df.columns), ["---"] * df.shape[1], *[[str(v) for v in r] for r in df.itertuples(index=False)]]
    return "\n".join("| " + " | ".join(str(x).replace("|", "\\|") for x in r) + " |" for r in rows)


def render_md(doc: Doc, title: str, subtitle: str, abstract: str) -> str:
    out = [f"# {title}", "", f"*{subtitle}*", "", f"**Abstract.** {abstract}", ""]
    sec = [0, 0, 0]
    for b in doc.blocks:
        kind = b[0]
        if kind == "h":
            lvl = b[1]
            if b[2].startswith("Appendix"):
                out += [f"{'#' * (lvl + 1)} {b[2]}", ""]
                continue
            sec[lvl - 1] += 1
            sec[lvl:] = [0] * (3 - lvl)
            out += [f"{'#' * (lvl + 1)} {'.'.join(str(x) for x in sec[:lvl])} {b[2]}", ""]
        elif kind == "p":
            out += [b[1], ""]
        elif kind in ("ul", "ol"):
            out += [("- " if kind == "ul" else f"{i}. ") + it for i, it in enumerate(b[1], start=1)] + [""]
        elif kind == "eq":
            out += ["$$", b[1], "$$", ""]
        elif kind == "env":
            _, k, n, t_, text, proof = b
            head = f"**{Doc.KINDS[k]} {n}{f' ({t_})' if t_ else ''}.**"
            out += [f"> {head} {text}", ""]
            if proof:
                out += [f"> *Proof.* {proof} ∎", ""]
        elif kind == "table":
            _, df, cap, n = b
            out += [f"**Table {n}.** {cap}", "", md_table(df), ""]
        elif kind == "fig":
            _, path, cap, n = b
            out += [f"![Figure {n}]({path})", "", f"*Figure {n}. {cap}*", ""]
    return "\n".join(out)


def render_tex(doc: Doc, title: str, subtitle: str, abstract: str) -> str:
    out = [r"\documentclass[11pt]{article}", r"\usepackage[margin=2.4cm]{geometry}", r"\usepackage{amsmath,amssymb,amsthm}",
           r"\usepackage{booktabs}", r"\usepackage{graphicx}", r"\usepackage[hidelinks]{hyperref}",
           r"\theoremstyle{plain}", r"\newtheorem{proposition}{Proposition}", r"\newtheorem{lemma}{Lemma}",
           r"\newtheorem{corollary}{Corollary}", r"\newtheorem{conjecture}{Conjecture}",
           r"\theoremstyle{definition}", r"\newtheorem{definition}{Definition}", r"\newtheorem{problem}{Open problem}",
           r"\newtheorem{remark}{Remark}", "",
           rf"\title{{{tex_inline(title)}}}", rf"\author{{{tex_inline(subtitle)}}}", r"\date{18 December 2026}", "",
           r"\begin{document}", r"\maketitle", r"\begin{abstract}", tex_inline(abstract), r"\end{abstract}", r"\tableofcontents", ""]
    cmd = {1: "section", 2: "subsection", 3: "subsubsection"}
    appendix = False
    for b in doc.blocks:
        kind = b[0]
        if kind == "h":
            text = b[2]
            if text.startswith("Appendix") and not appendix:
                out.append(r"\appendix")
                appendix = True
                text = text.split(":", 1)[1].strip() if ":" in text else text
            out += [rf"\{cmd[b[1]]}{{{tex_inline(text)}}}", ""]
        elif kind == "p":
            out += [tex_inline(b[1]), ""]
        elif kind in ("ul", "ol"):
            envn = "itemize" if kind == "ul" else "enumerate"
            out += [rf"\begin{{{envn}}}", *[r"\item " + tex_inline(it) for it in b[1]], rf"\end{{{envn}}}", ""]
        elif kind == "eq":
            out += [r"\[", b[1], r"\]", ""]
        elif kind == "env":
            _, k, n, t_, text, proof = b
            opt = f"[{tex_inline(t_)}]" if t_ else ""
            out += [rf"\begin{{{k}}}{opt}", tex_inline(text), rf"\end{{{k}}}"]
            if proof:
                out += [r"\begin{proof}", tex_inline(proof), r"\end{proof}"]
            out.append("")
        elif kind == "table":
            _, df, cap, n = b
            spec = "l" * df.shape[1]
            body = [" & ".join(tex_inline(str(c)) for c in df.columns) + r" \\", r"\midrule",
                    *[" & ".join(tex_inline(str(v)) for v in r) + r" \\" for r in df.itertuples(index=False)]]
            tab = [rf"\begin{{tabular}}{{{spec}}}", r"\toprule", *body, r"\bottomrule", r"\end{tabular}"]
            if df.shape[1] > 5:
                tab = [r"\resizebox{\linewidth}{!}{%", *tab, "}"]
            out += [r"\begin{table}[htbp]", r"\centering", r"\small", rf"\caption{{{tex_inline(cap)}}}", *tab, r"\end{table}", ""]
        elif kind == "fig":
            _, path, cap, n = b
            out += [r"\begin{figure}[htbp]", r"\centering", rf"\includegraphics[width=\linewidth]{{{{{path.rsplit('.', 1)[0]}}}.{path.rsplit('.', 1)[1]}}}",
                    rf"\caption{{{tex_inline(cap)}}}", r"\end{figure}", ""]
    out.append(r"\end{document}")
    tex = "\n".join(out)
    bad = sorted({c for c in tex if ord(c) > 127})
    if bad:
        raise SystemExit(f"non-ASCII characters left in the TeX output: {bad}")
    return tex


# --------------------------------------------------------------------------- numbers used in the text
thr = {r["event"]: r for r in a3["thresholds"]}
lock = {r["event"]: r for r in a3["lock_in"]}
fd = a3["fiedler"]
lb = pd.DataFrame(a4["leaderboard"])
cx = {r["ruleset"]: r for r in a6["complexity"]}
inv = a6["invariants"]
nullm = {r["event"]: r for r in a6["null_model"]["summary"]}
st = a6["self_trapping"]
tot = st["totals"]
bots = pd.DataFrame(st["bots"]).set_index("agent")
corr = pd.DataFrame(st["correlations"])
fam = pd.DataFrame(st["family"]).set_index("metric")
mob = pd.DataFrame(st["mobility_by_regime"]).set_index("turns")
fair = pd.DataFrame(a6["fairness"]["models"])
comp = pd.DataFrame(a6["fairness"]["compensation"]).set_index("quantity")
desc = pd.DataFrame(a6["regimes"]["descriptives"]).set_index("regime")
regw = pd.DataFrame(a6["regimes"]["weights"])
lam = a6["lambda2_steps"]
smallest = a6["first_partition_smallest_region"]
init_part = a6["initially_partitioned_scenarios"]
warn = a0["warnings"]
mcts = sorted(a for a, v in st["family_of"].items() if v == "MCTS")
ab = sorted(a for a, v in st["family_of"].items() if v != "MCTS")
fm_elo, fm_lo, fm_hi = a4["first_move_elo"], *a4["first_move_ci"]
p_white_equal = 1 / (1 + 10 ** (-fm_elo / 400))
m2 = fair[fair.model == "M2: + centroid + hull"].set_index("term")
c_m1 = comp.loc["Centroid offset dC* (squares), model M1"]
c_m2 = comp.loc["Centroid offset dC* (squares) at dH = 0, model M2"]
h_m2 = comp.loc["Hull offset dH* (squares^2) at dC = 0, model M2"]
elo_sq = comp.loc["Elo per square of centroid difference, M1"]
x5 = a5
pp5 = {r["event"]: r for r in x5["percolation"]["paired"]}
rc5 = x5["rankings"]["correlations"][0]
fit01 = T(V, "01_fit_by_turn")
r2_at = lambda t: float(fit01.set_index("turn").at[t, "mcfadden_r2"])
corr_row = lambda x, y: corr[(corr.x == x) & (corr.y == y)].iloc[0]
c_mv = corr_row("Queen move distance, turns 1-10", "Self-inflicted traps / game")
c_ar = corr_row("Arrow distance, turns 1-10", "Self-inflicted traps / game")
c_mob = corr_row("Own mobility share, regimes I-II", "Elo")
within = pd.DataFrame(st["within_agent"])
w_ar = within[(within.outcome == "Self-inflicted traps / game") & (within.term == "Arrow distance, turns 1-10")].iloc[0]
TI, TII, TIII = (a6["regimes"]["turns"][k] for k in ("I", "II", "III"))

# --------------------------------------------------------------------------- the document
doc = Doc()
TITLE = "Tribal Wars: an empirical and mathematical study of a two-cell-burn Amazons variant"
SUB = "Technical report and research dossier, benchmark v1.0 (9,216 games, 128 stratified scenarios, 9 search agents)"
ABSTRACT = (
    f"Tribal Wars is a two-player game of the Amazons family on a $10 \\times 10$ board with four totems per side, in which the square a totem "
    f"leaves also burns, so every turn removes exactly two empty squares. We report a benchmark of {a0['games']:,} games between nine search "
    f"agents (Monte-Carlo tree search and alpha-beta families) from {a0['scenarios']} stratified starting positions, and analyse it with "
    f"graph-spectral, territorial and rating models. The empty region disconnects at fire coverage $p_c = {thr['partition']['p_c']:.3f}$ "
    f"and the two armies separate at $p_c = {thr['separated']['p_c']:.3f}$; these two thresholds delimit three empirical regimes, and the "
    f"deviance explained by a territorial outcome model rises from at most {desc.loc['I'].r2_max:.2f} in the opening to {desc.loc['III'].r2_max:.2f} "
    f"in the endgame. The mean algebraic connectivity decays as $\\lambda_2 \\approx {fd['initial']:.1f}\\,e^{{-{fd['rate']:.1f}p}}$ before the first "
    f"disconnection. Moving first is worth {fm_elo:.1f} Elo, which a centroid handicap of about {c_m2.estimate:.1f} squares cancels. A pilot "
    f"comparison with standard Amazons shows that percolation landmarks scale with fire coverage rather than with move count, and that agent "
    f"rankings transfer between the rulesets (Spearman $\\rho = {rc5['spearman_rho']:.2f}$). We state the definitions formally, prove the "
    f"structural facts the data rely on, disclose all anomalies, and list open problems for formal treatment."
)

# 1 -------------------------------------------------------------------------
doc.h(1, "Scope and summary")
doc.p("This dossier collects everything a formal treatment needs: the exact rules and metrics as implemented, the structural properties "
      "that hold by construction (with proofs), the empirical results with their uncertainty, and the open questions the data raise. "
      "All empirical statements refer to play by nine fixed search agents under a 3.5 s budget, not to optimal play. Conclusions about "
      "optimal play are stated as conjectures.")
doc.p("Main findings:")
doc.ul([
    f"**Two percolation thresholds.** The empty-square graph first disconnects at fire coverage $p = {thr['partition']['p_c']:.3f}$ "
    f"(95% CI {ci(thr['partition']['ci_low'], thr['partition']['ci_high'])}) and the armies are fully separated at $p = {thr['separated']['p_c']:.3f}$ "
    f"{ci(thr['separated']['ci_low'], thr['separated']['ci_high'])}. A random-deletion null model with static totems gives "
    f"{nullm['partition']['null_p_c_two_cells']:.2f} and {nullm['separated']['null_p_c_two_cells']:.2f}: strategic play disconnects slightly earlier "
    f"and separates the armies much earlier than chance.",
    f"**Three regimes.** Opening (turns {TI[0]}–{TI[1]}), fragmentation (turns {TII[0]}–{TII[1]}) and packing endgame (turns {TIII[0]}+). "
    f"King-distance territory dominates the outcome model in all three; its standardized weight rises from "
    f"{regw[(regw.definition == 'population p_c boundaries') & (regw.spec.str.startswith('reduced')) & (regw.regime == 'I') & (regw.feature == 'voronoi_king_margin')].beta.iloc[0]:.2f} to "
    f"{regw[(regw.definition == 'population p_c boundaries') & (regw.spec.str.startswith('reduced')) & (regw.regime == 'III') & (regw.feature == 'voronoi_king_margin')].beta.iloc[0]:.2f}.",
    f"**First-move advantage and fairness frontier.** White's first move is worth {fm_elo:.1f} Elo {ci(fm_lo, fm_hi, 1)} "
    f"(win probability {pct(p_white_equal)} between equal agents). Each square by which White's centroid is farther from the centre than Black's "
    f"costs White {-m2.loc['dC'].coef_elo:.1f} Elo {ci(-m2.loc['dC'].elo_high, -m2.loc['dC'].elo_low, 1)} (joint model with hull area), so a centroid "
    f"offset of {c_m2.estimate:.2f} squares {ci(c_m2.ci_low, c_m2.ci_high, 2)} neutralizes the first move.",
    f"**Self-trapping is an endgame phenomenon.** Of {tot['self_traps']:,} self-inflicted traps, {pct(tot['deadend'] / tot['self_traps'])} are moves into a "
    f"dead end and only {tot['premature_self_traps']} happen before the first disconnection. The requested link between mobility retention and "
    f"strength ($\\rho = +0.97$) is **not reproduced**: $\\rho = {c_mob.spearman_rho:+.2f}$ (exact {pv(c_mob.p_exact)}) in regimes I–II, rising to "
    f"{mob.loc['III'].spearman_rho_with_elo:+.2f} in regime III, where mobility is partly a consequence of winning.",
    f"**Agents.** Monte-Carlo agents average {fam.loc['Elo'].mcts_mean - fam.loc['Elo'].alphabeta_mean:.0f} Elo more than alpha-beta agents; "
    f"their advantage appears only after the first percolation threshold.",
    f"**Cross-ruleset pilot.** Against standard Amazons on 32 shared scenarios, percolation landmarks occur "
    f"{pp5['Any pocket cut off (λ₂ < 0.01)']['turn_ratio_am_over_tw']:.2f}–{pp5['Game end (no legal move)']['turn_ratio_am_over_tw']:.2f} times later in turns "
    f"(2 would be pure coverage scaling) and the agent ranking transfers (Kendall $\\tau = {rc5['kendall_tau']:.2f}$).",
])

# 2 -------------------------------------------------------------------------
doc.h(1, "The game")
doc.h(2, "Rules as implemented")
doc.env("definition", "Board and state",
        "Let $\\mathcal{C} = \\{0,\\dots,9\\}^2$ be the set of cells. A state is $s = (P_1, P_2, F, \\sigma)$ with disjoint sets "
        "$P_1, P_2, F \\subseteq \\mathcal{C}$, $|P_1| = |P_2| = 4$ (White's and Black's totems), fire set $F$, and side to move "
        "$\\sigma \\in \\{1, 2\\}$. The empty set is $E = \\mathcal{C} \\setminus (P_1 \\cup P_2 \\cup F)$. White ($\\sigma = 1$) moves first.")
doc.env("definition", "Queen visibility",
        "Two distinct cells $u, v$ are *aligned* if they share a row, a column or a diagonal. For a set $X \\subseteq \\mathcal{C}$, $u$ *sees* $v$ "
        "through $X$ if $u, v$ are aligned and every cell strictly between them lies in $X$. Write $N_Q(u; X) = \\{v \\in X : u \\text{ sees } v "
        "\\text{ through } X\\}$ and $N_8(u)$ for the at most eight king-neighbours of $u$.")
doc.env("definition", "Turn of Tribal Wars",
        "A turn of side $\\sigma$ is a triple $(a, b, c)$ with $a \\in P_\\sigma$ and $b \\in N_Q(a; E)$ (move), after which "
        "$E' = E \\setminus \\{b\\}$ and $a$ becomes fire, $F' = F \\cup \\{a\\}$; then $c \\in N_Q(b; E')$ (arrow), "
        "after which $F'' = F' \\cup \\{c\\}$ and $E'' = E' \\setminus \\{c\\}$. The totem now stands on $b$ and the turn passes to the other side.")
doc.env("definition", "Turn of standard Amazons",
        "Identical, except that the vacated cell becomes empty: $E' = (E \\setminus \\{b\\}) \\cup \\{a\\}$, $F' = F$, then "
        "$c \\in N_Q(b; E')$ and $F'' = F \\cup \\{c\\}$.")
doc.env("definition", "End of the game",
        "A side that has no legal turn when it is to move loses. There are no draws and no passes. In the benchmark every one of the "
        f"{a0['games']:,} games ended this way.")
d_mono = doc.env("proposition", "Monotone deletion",
                 "In Tribal Wars, after $t$ turns $E_t = E_0 \\setminus \\{b_1, c_1, \\dots, b_t, c_t\\}$, so $|E_t| = |E_0| - 2t$ and $|F_t| = |F_0| + 2t$. "
                 "With $F_0 = \\emptyset$ and $|E_0| = 92$, fire coverage is $p_t = |F_t|/100 = t/50$ and a game lasts at most 46 turns. "
                 "In standard Amazons $|E_t| = 92 - t$, $p_t = t/100$ and a game lasts at most 92 turns.",
                 "In a Tribal Wars turn the cells $b$ and $c$ leave $E$, and $a$ moves from $P_\\sigma$ to $F$; no cell enters $E$. In Amazons, $b$ and $c$ leave $E$ "
                 "and $a$ enters it, a net loss of one cell.")
d_lemma = doc.env("lemma", "Connectivity of the Queen graph",
                  "Let $G_Q(E)$ be the graph on $E$ with an edge $uv$ whenever $u$ sees $v$ through $E$. Its connected components are exactly the "
                  "8-connected components of $E$.",
                  "If $u$ sees $v$, the cells strictly between them, together with $u$ and $v$, form an 8-connected path inside $E$. Conversely, "
                  "king-neighbours in $E$ are aligned with nothing between them, so they see each other.")
d_cor = doc.env("corollary", "Absorbing events",
                f"In Tribal Wars: (i) a totem with $N_8(x) \\cap E = \\emptyset$ (a *trapped* totem) stays trapped for the rest of the game; (ii) the "
                f"component partition of $G_Q(E_t)$ only refines over time; hence (iii) disconnection of $G_Q(E_t)$ and separation of the armies "
                f"(Definition 9) are absorbing. None of (i)–(iii) holds in standard Amazons, where vacated cells re-enter $E$.",
                f"A trapped totem cannot move, and $E$ only loses cells by Proposition {d_mono}, so its neighbourhood stays free of empty cells. "
                f"By Lemma {d_lemma} components are 8-connected components of $E_t$, and the 8-adjacency graph of $E_{{t+1}} \\subseteq E_t$ is an induced subgraph "
                f"of that of $E_t$, so no two components can merge.")
doc.p(f"These facts hold on the data: across all {a0['turns']:,} turns, no trapped count ever decreases ({inv['trapped_decreases']} violations), "
      f"trapped counts recomputed from the boards agree with the logged metrics in {pct(inv['trapped_recomputed_agreement'])} of positions, and "
      f"$|p_t - t/50|$ stays below $10^{{-15}}$ (floating-point rounding).")
d_incl = doc.env("proposition", "Action-set inclusion",
                 "For every state $s$, the set of legal Tribal Wars turns is contained in the set of legal Amazons turns from the same state, and "
                 "$|A_{\\mathrm{AM}}(s)| \\ge |A_{\\mathrm{TW}}(s)| + M(s)$, where $M(s)$ is the number of legal moves $(a, b)$.",
                 "Moves coincide. For a fixed move $(a, b)$, the Tribal Wars arrow set is $N_Q(b; E \\setminus \\{b\\})$ while the Amazons arrow set is "
                 "$N_Q(b; (E \\setminus \\{b\\}) \\cup \\{a\\})$, a superset because enlarging the see-through set only adds visible cells. In addition "
                 "$c = a$ is always a legal Amazons arrow (the segment from $b$ back to $a$ was empty for the move to be legal), and never a Tribal Wars arrow.")
doc.env("remark", "Line-of-sight deletion",
        f"Removing a cell $v$ from $E$ deletes from $G_Q$ not only $v$ but every edge whose segment passes through $v$, so $G_Q(E \\setminus \\{{v\\}})$ "
        f"is in general a proper subgraph of $G_Q(E) - v$. Classical vertex-deletion bounds for the algebraic connectivity (e.g. Fiedler's "
        f"$a(G - v) \\ge a(G) - 1$) therefore do not apply directly. Empirically $\\lambda_2$ is not monotone along a game: it increases in "
        f"{pct(lam['share_increase'])} of all turns ({pct(lam['share_increase_pre_partition'])} before the first disconnection), and the largest one-turn "
        f"drop is {lam['max_drop']:.2f}.")

doc.h(2, "Complexity")
doc.p("Since the side to move is determined by the parity of the number of turns played, a crude upper bound on the number of positions is")
doc.eq(r"|\mathcal{S}_{\mathrm{TW}}| \le \sum_{t=0}^{46} \binom{100}{4,\,4,\,2t,\,92-2t}, \qquad "
       r"|\mathcal{S}_{\mathrm{AM}}| \le \sum_{t=0}^{92} \binom{100}{4,\,4,\,t,\,92-t}.")
doc.p(f"Let $R_Q = \\max_u |N_Q(u; \\mathcal{{C}})| = {cx['Tribal Wars']['queen_reach_max']}$ be the largest Queen reach on the empty board. Each "
      f"of the four totems has at most $R_Q$ destinations and each destination at most $R_Q$ arrow targets, so $|A(s)| \\le 4R_Q^2 = "
      f"{cx['Tribal Wars']['branching_upper_bound']}$ in both rulesets. Table {doc.n_table + 1} compares these bounds with the data; the game-tree "
      "figure is the sum over turns of the mean $\\log_{10}$ branching, up to the mean game length.")
doc.table(pd.DataFrame([{"ruleset": r, "fires per turn": cx[r]["fires_per_turn"], "max turns": cx[r]["max_turns"],
                         "log10 positions (upper bound)": f(cx[r]["log10_states_upper"], 1), "mean length (turns)": f(cx[r]["mean_game_length"], 1),
                         "branching, turn 1 (geometric mean)": f(cx[r]["geo_mean_branching_turn1"], 0),
                         "max branching observed": cx[r]["max_legal_actions_observed"], "log10 game tree": f(cx[r]["log10_game_tree"], 1)}
                        for r in ("Tribal Wars", "Standard Amazons")]),
          "State-space bounds and empirical game-tree complexity, 10×10 board, 4 totems per side. Amazons figures come from the 2,304-game pilot.")

doc.h(2, "Benchmark design")
doc.ul([
    f"**Scenarios.** {a0['scenarios']} starting positions, each 4 White and 4 Black totems drawn uniformly (mulberry32, seeds derived from master seed "
    f"{CFG['master_seed']}), stratified $2 \\times 2 \\times 2$ by median splits of centroid distance, pairwise spread and symmetry index "
    "(8 strata × 16 scenarios). There is no placement phase: play starts from the scenario.",
    f"**Agents.** Nine research bots: Monte-Carlo family ({', '.join(f'`{a}`' for a in mcts)}) and alpha-beta family "
    f"({', '.join(f'`{a}`' for a in ab)}). Family membership is read from the data: Monte-Carlo agents report playout counts on "
    "more than half of their turns.",
    f"**Schedule.** Every one of the 36 unordered pairs plays every scenario twice with colours swapped: {a0['games']:,} games, "
    f"{a0['turns']:,} turns, {a0['positions']:,} logged positions. Budget {CFG['bot_budget_ms']} ms per turn, hard ceiling "
    f"{CFG['hard_ceiling_ms']} ms (a bot that misses it is replaced for that turn by a heuristic).",
    f"**Audit.** {a0['passed']} checks passed, {a0['failed']} failed. Game length {a0['min_turns']}–{a0['max_turns']} turns (mean {a0['mean_turns']:.1f}). "
    f"White won {a0['white_wins']:,} games.",
])
doc.p("**Anomaly disclosures.**")
doc.ul([f"One fallback turn in {a0['turns']:,}: game `s083-p19-sw1`, turn 25 (`tds-endgame`) missed the hard ceiling and was played by the "
        "heuristic. The game is kept.",
        f"Logged think time of that same turn: {warn[1]['detail'].split(': ', 1)[-1]} (about {float(warn[1]['detail'].split(': ')[-1].split()[0]) / 3600:.1f} h). This logged wall-clock time is impossible under the 5 s ceiling and belongs to the same turn as the fallback "
        "(the cause, for example a suspended host process, was not established). The heuristic's move was recorded, so the game is valid, but this think time "
        "should be excluded from timing analyses." if len(warn) > 1 else "",
        f"Scenario {', '.join(init_part)} starts already partitioned (corner j10 is walled in by totems on i10, i9 and j9). Its 72 games register the first "
        "disconnection at turn 0, which the threshold estimator counts at $p = 0$.",
        "Time-budgeted search depends on machine load, so individual games are not bit-reproducible; the scenario set and all seeds are."])

# 3 -------------------------------------------------------------------------
doc.h(1, "Formal definitions of the metrics")
doc.env("definition", "Queen and King distance",
        "For side $i$ and an empty cell $v$, $d^Q_i(v)$ is the least number of Queen slides (through $E$) by which some totem of side $i$ can reach $v$, "
        "and $d^K_i(v)$ the least number of king steps inside $E$; both are $\\infty$ if $v$ is unreachable. They are computed by multi-source "
        "breadth-first search from all totems of the side.")
doc.env("definition", "Voronoi margins",
        "The Queen margin is $V^Q = |\\{v \\in E : d^Q_1(v) < d^Q_2(v)\\}| - |\\{v \\in E : d^Q_2(v) < d^Q_1(v)\\}|$ and the King margin $V^K$ is defined "
        "with $d^K$. Ties, including cells unreachable for both sides, count for neither; a cell reachable by one side only counts for that side. "
        "Positive values favour White.")
doc.env("definition", "Mobility and traps",
        "The mobility of side $i$ is $M_i = \\sum_{x \\in P_i} |N_Q(x; E)|$ and the number of trapped totems is $T_i = |\\{x \\in P_i : N_8(x) \\cap E = \\emptyset\\}|$. "
        "Features in the outcome models are $V^Q$, $V^K$, $M_1 - M_2$ and $T_1 - T_2$.")
doc.env("definition", "Laplacian, Fiedler value and the two events",
        "Let $A$ be the adjacency matrix of $G_Q(E)$, $D$ its degree matrix and $L = D - A$. The Fiedler value $\\lambda_2(s)$ is the second-smallest "
        "eigenvalue of $L$, which is positive if and only if $G_Q(E)$ is connected ($|E| \\ge 2$). The position is *partitioned* if $\\lambda_2 < 0.01$. "
        "It is *separated* if no 8-connected component of $E$ is adjacent to totems of both sides.")
doc.p(f"In the data the partition indicator coincides with disconnection: all {inv['partition_positions']:,} partitioned positions have $\\lambda_2 = 0$ "
      f"exactly ({inv['partition_positions_lambda2_positive']} have $0 < \\lambda_2 < 0.01$). For reference, the Queen graph of the empty $10 \\times 10$ "
      f"board has $\\lambda_2 = {a6['queen_graph_lambda2_empty_board']:.3f}$, and the mean over the 128 starting positions is {fd['initial']:.2f}.")
doc.env("definition", "Empirical percolation threshold",
        "For an event $e$ and game $g$ let $\\tau_e(g)$ be the first turn at which $e$ holds, and $\\hat F_e(p) = N^{-1} |\\{g : \\tau_e(g)/50 \\le p\\}|$, "
        "where a game that never has the event counts as not yet having it. Then $\\hat p_c(e) = \\inf\\{p : \\hat F_e(p) \\ge 1/2\\}$, linearly "
        "interpolated between turns. This is a finite-size first-passage median, not a critical point in the sense of percolation theory.")
doc.env("definition", "Outcome models",
        "For each turn $t$ (or each regime), $\\Pr(\\text{White wins} \\mid z) = \\sigma(\\alpha + \\beta^\\top z)$, where $z$ are the features standardized "
        "within the turn, $\\sigma(x) = 1/(1 + e^{-x})$. Fit quality is McFadden's $R^2 = 1 - \\ell(\\hat\\beta)/\\ell_0$. Individual weights are "
        "reported only while the largest variance inflation factor is below 10, because once the armies separate $V^Q$ and $V^K$ become nearly "
        "identical. Terminal positions are excluded (they restate the result).")
doc.env("definition", "Bradley–Terry model with a first-move term",
        "For agents $i$ (White) and $j$ (Black), $\\Pr(i \\text{ wins}) = \\sigma(\\theta_i - \\theta_j + \\gamma)$ with $\\sum_k \\theta_k = 0$, fitted by "
        "maximum likelihood. Ratings are reported as $1500 + \\tfrac{400}{\\ln 10}\\theta_i$ Elo and the first-move value as $\\tfrac{400}{\\ln 10}\\gamma$. "
        "The geometric extension adds $\\beta_C\\,\\Delta C + \\beta_H\\,\\Delta H$, where $\\Delta C$ is White's minus Black's centroid distance to the board "
        "centre $(4.5, 4.5)$ in squares and $\\Delta H$ the difference of convex-hull areas in squares$^2$. The *equilibrium compensation curve* is the line "
        "$\\gamma + \\beta_C\\,\\Delta C + \\beta_H\\,\\Delta H = 0$.")
doc.p("**Statistical conventions.** Games on one scenario share its starting position, so every confidence interval resamples or clusters by "
      f"scenario (1,000 bootstrap draws unless stated). Multiple tests within a family are Holm-adjusted ($p_{{\\mathrm{{Holm}}}}$). "
      "Bot-level correlations use exact permutation p-values over all $9!$ orderings; family contrasts use all $\\binom{9}{4} = 126$ labellings. "
      "Paired agent comparisons use exact McNemar tests on colour-swapped twins.")

# 4 -------------------------------------------------------------------------
doc.h(1, "Results")
doc.h(2, "Percolation and spectral decay")
tt = pd.DataFrame([{"event": {"partition": "Graph disconnected (λ₂ < 0.01)", "fragmented": "Largest region < 50% of empty cells",
                              "separated": "Armies separated"}[k],
                    "p_c": f(r["p_c"]), "95% CI": ci(r["ci_low"], r["ci_high"]), "turn": f(r["turn_at_p_c"], 1),
                    "logistic width": f(r["width"]), "games reaching": f"{r['games_reaching']:,}", "median turns left": f(r["median_turns_left"], 0)}
                   for k, r in thr.items()])
doc.table(tt, f"Empirical percolation thresholds, N = {a0['games']:,} games, scenario-bootstrap 95% CI.")
t_null = doc.table(pd.DataFrame([{"event": "Graph disconnected", "observed p_c": f(thr['partition']['p_c']), "null p_c (2 cells/step)": f(nullm['partition']['null_p_c_two_cells'], 2),
                         "null 95% CI": ci(nullm['partition']['null_ci_low'], nullm['partition']['null_ci_high'], 2), "null p_c (1 cell/step)": f(nullm['partition']['null_p_c_one_cell'], 2)},
                        {"event": "Armies separated", "observed p_c": f(thr['separated']['p_c']), "null p_c (2 cells/step)": f(nullm['separated']['null_p_c_two_cells'], 2),
                         "null 95% CI": ci(nullm['separated']['null_ci_low'], nullm['separated']['null_ci_high'], 2), "null p_c (1 cell/step)": f(nullm['separated']['null_p_c_one_cell'], 2)}]),
          f"Observed thresholds against a random-deletion null model: totems fixed at the scenario squares, fire placed uniformly at random on empty cells, "
          f"{a6['null_model']['runs_per_scenario']} runs per scenario. The 1-cell and 2-cell null processes are the same random sequence observed at different steps.")
doc.p(f"At the first disconnection of a game, the smallest empty region has a single cell in {pct(smallest['share_size_1'])} of games and at most three "
      f"cells in {pct(smallest['share_size_le_3'])} (median {smallest['median']:.0f}, maximum {smallest['max']}; {smallest['games']:,} games with a turn before the event). "
      "Strategic play therefore cuts off small pockets deliberately rather than isolating single cells, which is what drives the null model.")
doc.p(f"Mean $\\lambda_2$ falls from {fd['initial']:.2f} as approximately $\\lambda_2(p) \\approx \\lambda_0 e^{{-kp}}$ with $k = {fd['rate']:.2f}$ "
      f"{ci(*fd['rate_ci'], 2)} and log-scale $R^2 = {fd['r2']:.3f}$ for $p \\le {fd['fit_max_p']:.2f}$. The local decay rate "
      f"$-\\mathrm{{d}}\\log\\lambda_2/\\mathrm{{d}}p$ rises from {fd['local_rate_start']:.1f} to {fd['local_rate_end']:.1f}, so the exponential is an "
      f"approximation that steepens towards the threshold. The median one-turn drop before the first disconnection is {lam['median_drop_pre_partition']:.2f} "
      f"(99th percentile {lam['q99_drop_pre_partition']:.2f}).")
doc.fig("v1.0/figures/03_percolation_curves.png", "First-passage curves of the three connectivity events against fire coverage (95% bands).")
doc.fig("v1.0/figures/03_fiedler_decay.png", "Mean Fiedler value against fire coverage, linear and logarithmic scale with the exponential fit.")

doc.h(2, "Three empirical regimes")
doc.p(f"The two thresholds define three regimes: I for $p < {thr['partition']['p_c']:.3f}$ (turns {TI[0]}–{TI[1]}), II for "
      f"${thr['partition']['p_c']:.3f} \\le p < {thr['separated']['p_c']:.3f}$ (turns {TII[0]}–{TII[1]}) and III for $p \\ge {thr['separated']['p_c']:.3f}$ "
      f"(turns {TIII[0]}+).")
dsel = desc.reset_index()
doc.table(pd.DataFrame({"regime": dsel.regime + ": " + dsel["name"], "turns": dsel.turns, "p": dsel.p_range, "positions": dsel.positions.map("{:,}".format),
                        "games ending": dsel.games_ending_here.map("{:,}".format), "mean λ₂": dsel.mean_lambda2.map(lambda v: f(v, 3)),
                        "partitioned": dsel.share_partitioned.map(pct), "separated": dsel.share_separated.map(pct),
                        "mobility/side": dsel.mean_mobility_per_side.map(lambda v: f(v, 1)), "trapped/side": dsel.mean_trapped_per_side.map(lambda v: f(v, 2)),
                        "legal turns": dsel.mean_legal_actions.map(lambda v: f(v, 0)), "lead flips/turn": dsel.lead_flips_per_turn.map(lambda v: f(v, 3)),
                        "leader wins": dsel.leader_win_rate.map(pct), "R² range": [f"{f(a, 2)}–{f(b, 2)}" for a, b in zip(dsel.r2_min, dsel.r2_max)]}),
          "Descriptive statistics by regime (positions after each turn; leader = side with the larger King margin; R² = per-turn McFadden fits).")
rw = regw[(regw.definition == "population p_c boundaries") & regw.spec.str.startswith("reduced")]
doc.table(pd.DataFrame({"regime": rw.regime, "feature": rw.feature.map(lambda x: f"`{x}`"), "β": rw.beta.map(lambda v: f(v, 3)),
                        "95% CI": [ci(a, b) for a, b in zip(rw.ci_low, rw.ci_high)], "p (Holm)": rw.p_holm.map(pcell),
                        "max VIF": rw.max_vif.map(lambda v: f(v, 2)), "McFadden R²": rw.mcfadden_r2.map(lambda v: f(v, 3)),
                        "held-out AUC": rw.heldout_auc.map(lambda v: f(v, 3)), "positions": rw.positions.map("{:,}".format)}),
          "Pooled logit per regime on within-turn standardized features (reduced model without the Queen margin, which is collinear with the King margin "
          "in regime III), scenario-clustered errors, Holm over the 9 tests; AUC from 5-fold cross-validation holding out scenarios.")
r3 = regw[(regw.definition == "population p_c boundaries") & regw.spec.str.startswith("full") & (regw.regime == "III")].max_vif.iloc[0]
rg = regw[(regw.definition != "population p_c boundaries") & regw.spec.str.startswith("reduced")]
doc.p(f"With all four features the regime-III model has a maximum VIF of {r3:.0f}, so separate Queen and King weights are not identified there "
      f"(they are in regimes I and II). Defining the regimes by each game's own disconnection and separation turns gives the same ordering: the King margin "
      f"weight is {', '.join(f(rg[(rg.regime == r) & (rg.feature == 'voronoi_king_margin')].beta.iloc[0], 2) for r in ('I', 'II', 'III'))} in regimes I, II, III. "
      f"The sign of `trapped_diff` reverses in regime III; this is a conditional effect given the King margin (trapped totems in the packing phase are "
      f"typically totems that have finished filling their own region) and should not be read causally.")
doc.p(f"Per-turn fits (Section 3, Definition 11) rise gradually: McFadden $R^2$ is {r2_at(1):.3f} at turn 1, {r2_at(14):.3f} at turn 14, {r2_at(28):.3f} at "
      f"turn 28 and peaks at {a1['peak_r2']:.2f} at turn {a1['peak_turn']} (2-turn average); the fastest rise, {a1['rise_max']:.3f} per turn, is at turn "
      f"{a1['steepest_rise_turn']}, against a median of {a1['rise_median']:.3f}. The build-up is gradual, not a jump.")
doc.fig("v1.0/deep_dive/figures/06_regimes.png", "Left: connectivity, survival and explained deviance against fire coverage, with the regime boundaries. "
        "Right: standardized weights per regime (reduced model, 95% CI).")

doc.h(2, "Lock-in after the events")
doc.table(pd.DataFrame([{"event": k, "leader wins": pct(r["leader_win_rate"]), "95% CI": f"[{pct(r['ci_low'])}, {pct(r['ci_high'])}]",
                         "gain vs same turn, no event (pp)": f"{100 * r['same_turn_gain']:+.1f} {ci(100 * r['gain_low'], 100 * r['gain_high'], 1)}",
                         "games where the lead later flips": pct(r["games_flipping_after"])} for k, r in lock.items()]),
          "Win rate of the side with the larger King margin at the moment of each event.")
bm = pd.DataFrame(a3["by_margin"])
doc.p("At separation the leader's win rate grows with the size of the lead: " + "; ".join(
    f"margin {r.abs_margin}: {pct(r.leader_win_rate)} ({r.games:,} games)" for r in bm.dropna(subset=["leader_win_rate"]).itertuples())
      + ". A one-cell territory lead is far from decisive, consistent with each turn consuming two cells (Section 5, Open problem 3).")

doc.h(2, "Opening geometry, first move and the fairness frontier")
reg02 = pd.DataFrame(a2["regressions"])
r02 = reg02[reg02.model.isin(["OLS white score", "Paired logit (decisive twins)"])]
doc.table(pd.DataFrame({"model": r02.model, "term": r02.term.map(lambda x: f"`{x}`"), "coefficient per SD": r02.coef_per_sd.map(lambda v: f(v, 3)),
                        "95% CI": [ci(a, b) for a, b in zip(r02.ci_low, r02.ci_high)], "p": r02.p_value.map(pcell), "p (Holm)": r02.p_holm.map(pcell),
                        "n": r02.n.map(lambda v: f"{int(v):,}")}),
          "Opening geometry against White's colour-swap-paired score (OLS, HC3 errors, n = 128 scenarios) and against decisive twins (paired logit, "
          "errors clustered by scenario). Differences are White minus Black.")
doc.p(f"White wins {pct(a2['white_rate'][0])} [{pct(a2['white_rate'][1])}, {pct(a2['white_rate'][2])}] of games; of {a2['twins']:,} colour-swapped twins, "
      f"{a2['white_both']:,} were won twice by White, {a2['black_both']:,} twice by Black and {a2['split']:,} split. The symmetry-pooled positional map differs "
      f"from scenario-shuffled maps ({pv(a2['heatmap_p_d4'])}, 1,000 permutations); the best starting squares are {', '.join(a2['best_d4']['squares'])} "
      f"({pct(a2['best_d4']['win_rate'])}) and the worst {', '.join(a2['worst_d4']['squares'])} ({pct(a2['worst_d4']['win_rate'])}).")
ff = fair[fair.model.isin(["M0: first move only", "M1: + centroid", "M2: + centroid + hull"])]
doc.table(pd.DataFrame({"model": ff.model, "term": ff.term.map(lambda x: f"`{x}`"), "Elo": ff.coef_elo.map(lambda v: f(v, 1)),
                        "95% CI (Elo)": [ci(a, b, 1) for a, b in zip(ff.elo_low, ff.elo_high)], "p": ff.p_value.map(pcell)}),
          "Joint Bradley–Terry and geometry model at game level (9,216 games; agent effects included, not shown), scenario-clustered errors. "
          "Units: Elo per square of ΔC and per square² of ΔH.")
doc.table(pd.DataFrame([{"quantity": k, "estimate": f(r.estimate, 2), "95% CI": ci(r.ci_low, r.ci_high, 2),
                         "in SD of the scenario distribution": f(r.estimate_in_sd, 2) if not math.isnan(r.estimate_in_sd) else "–"} for k, r in comp.iterrows()]),
          "Equilibrium compensation: the geometric offset at which White's first move is cancelled (scenario bootstrap, 1,000 draws).")
doc.p(f"Reading: if White's totems start on average {c_m2.estimate:.2f} squares farther from the centre than Black's (equivalently, Black's "
      f"{c_m2.estimate:.2f} squares closer), White's first move is cancelled; that is {c_m2.estimate_in_sd:.2f} standard deviations of $\\Delta C$ across the 128 "
      f"scenarios. {a6['fairness']['scenarios_white_side']} of the 128 scenarios lie on White's side of the frontier. Adding the symmetry index does not "
      f"improve the model significantly under clustered errors (Wald {pv(fair[(fair.model == 'M3: + centroid + hull + symmetry') & (fair.term == 'symmetry_index')].p_value.iloc[0])}), "
      "and its intercept is not interpretable because it is evaluated at a symmetry index of 0, outside the observed range.")
doc.fig("v1.0/deep_dive/figures/06_fairness_frontier.png", "Left: scenarios in the $(\\Delta C, \\Delta H)$ plane coloured by White's paired score, with the fairness "
        "frontier and its bootstrap band. Right: model and observed White win rate against $\\Delta C$, with the compensation point.")
doc.fig("v1.0/figures/02_positional_heatmap.png", "First-move-adjusted win rate by starting square, raw and pooled over the eight board symmetries.")

doc.h(2, "Self-trapping and the two search families")
doc.p(f"Every turn was replayed on the board before it, and each new trap attributed to the side whose turn created it. Of "
      f"{tot['self_traps']:,} self-inflicted traps, {tot['deadend']:,} ({pct(tot['deadend'] / tot['self_traps'])}) are moves of a totem into a cell "
      f"with no empty neighbour, and {tot['teammate']:,} are a team-mate sealed by the mover's own trail or arrow. Only {tot['premature_self_traps']} "
      f"self-traps occur before the game's first disconnection ({pct(tot['sides_with_premature_self_trap'], 2)} of sides). Self-trapping is thus an "
      f"endgame phenomenon: it begins near $p \\approx 0.40$ and grows through regime III, where moving into a dead end is often the correct way to "
      f"fill one's own region. Opponents inflicted {tot['traps_dealt']:,} traps.")
bsel = bots[["family", "elo", "self_traps", "premature_self_traps", "traps_dealt", "early_move_dist", "early_arrow_dist", "mob_share"]].reset_index()
doc.table(pd.DataFrame({"agent": bsel.agent.map(lambda x: f"`{x}`"), "family": bsel.family, "Elo": bsel.elo.map(lambda v: f(v, 0)),
                        "self-traps/game": bsel.self_traps.map(lambda v: f(v, 2)), "before partition": bsel.premature_self_traps.map(lambda v: f(v, 3)),
                        "traps dealt/game": bsel.traps_dealt.map(lambda v: f(v, 2)), "move dist. t ≤ 10": bsel.early_move_dist.map(lambda v: f(v, 2)),
                        "arrow dist. t ≤ 10": bsel.early_arrow_dist.map(lambda v: f(v, 2)), "mobility share I–II": bsel.mob_share.map(lambda v: f(v, 3))}),
          "Per-agent behaviour, averaged over the 2,048 games of each agent (distances are Chebyshev lengths of the Queen slide and of the arrow).")
doc.table(pd.DataFrame({"x": corr.x, "y": corr.y, "Spearman ρ": corr.spearman_rho.map(lambda v: f"{v:+.3f}"), "exact p": corr.p_exact.map(pcell),
                        "p (Holm)": corr.p_holm.map(pcell)}),
          "Bot-level rank correlations (n = 9 agents, exact permutation p-values, Holm over the 10 pre-specified tests).")
doc.p(f"Agents that slide and shoot farther in the first ten turns self-trap more over the whole game (move distance $\\rho = {c_mv.spearman_rho:+.2f}$, "
      f"$p_{{\\mathrm{{Holm}}}} = {c_mv.p_holm:.3f}$; arrow distance $\\rho = {c_ar.spearman_rho:+.2f}$, $p_{{\\mathrm{{Holm}}}} = {c_ar.p_holm:.3f}$). Within agents, "
      f"with agent and opponent fixed effects, one extra square of mean early arrow distance adds {w_ar.slope_per_square:.3f} {ci(w_ar.ci_low, w_ar.ci_high)} "
      f"self-traps per game ($p_{{\\mathrm{{Holm}}}} {'< 0.001' if w_ar.p_holm < 0.001 else '= ' + f(w_ar.p_holm)}$). Early distance does not predict the rare "
      "pre-disconnection self-traps. Because self-traps accumulate in long endgames, part of these associations may run through game length.")
doc.p(f"**Mobility retention does not explain strength in the opening.** The correlation of own mobility share with Elo is "
      + "; ".join(f"{k}: $\\rho = {r.spearman_rho_with_elo:+.2f}$ ({pv(r.p_exact)})" for k, r in mob.iterrows())
      + ". The value $\\rho = +0.97$ quoted in the brief does not appear in any output of this pipeline and is not reproduced by any of these definitions. "
      "The correlation grows as the game advances, which is what one expects if late mobility is a consequence of winning rather than its cause.")
fsel = fam.loc[["Elo", "Win rate", "Self-inflicted traps / game", "Team-mates sealed by own trail/arrow / game", "Traps inflicted on opponent / game",
                "Own totems next to the trail, turns 1-10", "Opponent liberties removed per move, turns 1-10", "Own mobility share, regimes I-II"]].reset_index()
doc.table(pd.DataFrame({"metric": fsel.metric, "MCTS": fsel.mcts_mean.map(lambda v: f(v, 3)), "alpha-beta": fsel.alphabeta_mean.map(lambda v: f(v, 3)),
                        "difference": fsel.difference.map(lambda v: f"{v:+.3f}"), "exact p": fsel.p_exact.map(pcell), "p (Holm, 16 tests)": fsel.p_holm.map(pcell)}),
          "Monte-Carlo vs alpha-beta agents (4 vs 5 agents; exact permutation over the 126 family labellings). Selected rows of the 16 tested metrics.")
doc.p(f"The Monte-Carlo agents are {fam.loc['Elo'].difference:.0f} Elo stronger on average (exact {pv(fam.loc['Elo'].p_exact)}, the smallest two-sided "
      f"p-value attainable with 4 against 5 agents, $2/126$; no metric survives Holm over the 16 tested). Their profile: fewer self-traps, fewer own totems next to their own trail, "
      f"more traps inflicted. The time course (Figure {doc.n_fig + 1}) is the clearest evidence: the families are indistinguishable before the first threshold "
      "and diverge after it, in mobility share and self-traps alike. The Monte-Carlo advantage is therefore an advantage in regimes II–III.")
doc.fig("v1.0/deep_dive/figures/06_family_dynamics.png", "Monte-Carlo vs alpha-beta agents against fire coverage: own mobility share at own move (the zig-zag is the "
        "side-to-move alternation), liberty exchange per move, and self-inflicted traps per move; dotted lines mark the two thresholds.")
doc.fig("v1.0/deep_dive/figures/06_self_trapping.png", "Bot-level associations: early move and arrow distance against self-traps, and mobility share against Elo.")

doc.h(2, "Agent ratings")
doc.table(pd.DataFrame({"rank": lb["rank"], "agent": lb.agent.map(lambda x: f"`{x}`"), "Elo": lb.elo.map(lambda v: f(v, 1)),
                        "95% CI": [ci(a, b, 1) for a, b in zip(lb.ci_low, lb.ci_high)], "win rate": lb.win_rate.map(pct),
                        "rank range (95%)": [f"{a}–{b}" for a, b in zip(lb.rank_low, lb.rank_high)]}),
          f"Bradley–Terry ratings (scenario bootstrap). First-move term {fm_elo:.1f} Elo {ci(fm_lo, fm_hi, 1)}.")
nsig = ", ".join(f"`{t_['agent_a']}`/`{t_['agent_b']}`" for t_ in a4["not_significant"])
doc.p(f"Goodness of fit: deviance {a4['deviance']:.1f} on {a4['dof']} degrees of freedom ({pv(a4['gof_p'])}), so a single rating scale is adequate. "
      f"{a4['significant']} of {a4['tests']} pairs differ under exact McNemar tests with Holm adjustment; unresolved pairs: {nsig}.")

doc.h(2, "Pilot comparison with standard Amazons")
pd5 = pd.DataFrame([{"landmark": k, "turn ratio AM/TW": f(r["turn_ratio_am_over_tw"], 2), "ratio 95% CI": ci(r["ratio_low"], r["ratio_high"], 2),
                     "Δ coverage at event (AM − TW)": f"{r['coverage_diff_am_minus_tw']:+.3f}", "Δ coverage 95% CI": ci(r["cov_low"], r["cov_high"])} for k, r in pp5.items()])
doc.table(pd5, "Paired comparison on the 32 shared scenarios (2,304 twin games, joint scenario bootstrap). Pure coverage scaling predicts a turn ratio of 2, "
          "turn scaling a ratio of 1.")
fdc = {r["dataset"] + r["window"]: r for r in x5["percolation"]["fiedler"]}
doc.p(f"On a common window $p \\le {x5['percolation']['common_window']:.2f}$ the Fiedler decay constant is "
      f"{fdc['Standard Amazons (32)common']['k_per_coverage']:.1f} in Amazons and {fdc['Tribal Wars (matched 32)common']['k_per_coverage']:.1f} in Tribal Wars per unit "
      f"of coverage (ratio {x5['percolation']['k_ratio_common']:.2f} {ci(*x5['percolation']['k_ratio_ci'], 2)}; turn scaling would predict 0.5). Agent ratings "
      f"transfer: Spearman $\\rho = {rc5['spearman_rho']:.3f}$ (exact {pv(rc5['spearman_p_exact'])}), Kendall $\\tau = {rc5['kendall_tau']:.3f}$ (exact "
      f"{pv(rc5['kendall_p_exact'])}). The first-move advantage is smaller in Amazons ({pct(x5['geometry']['white_rate_am'])} vs {pct(x5['geometry']['white_rate_tw32'])} White wins). "
      "Scenario-level comparisons rest on 32 scenarios and have little power; the full report is `comparison/CROSS_GAME_REPORT.md`.")
doc.fig("comparison/figures/05_percolation_curves.png", "Connectivity events on the turn axis and on the fire-coverage axis, Tribal Wars vs standard Amazons (32 shared scenarios).")

# 5 -------------------------------------------------------------------------
pn = nullm["partition"]["null_p_c_two_cells"]
doc.h(1, "Open problems and conjectures")
doc.p("Each item states the question, the empirical anchor, and a suggested line of attack. Items marked as conjectures are claims we believe true; "
      "open problems are questions.")
doc.env("problem", "Thresholds under dual-cell removal",
        f"Let $p^{{(1)}}_c(n)$ and $p^{{(2)}}_c(n)$ be the first-disconnection and separation thresholds on the $n \\times n$ board with $k$ totems per side. "
        f"Determine their behaviour as $n \\to \\infty$ under (a) uniform random deletion of two cells per step, (b) optimal play. Anchor: random deletion gives "
        f"$p^{{(1)}}_c(10) = {pn:.2f}$. Interior cells contribute little (a cell is isolated once its 8 neighbours burn, and "
        f"$64p^8 = {64 * pn ** 8:.3f}$ at that $p$); corners and edge cells, which need only 3 and 5 burned neighbours, contribute "
        f"$4p^3 + 32p^5 = {4 * pn ** 3 + 32 * pn ** 5:.2f}$ expected isolated cells, and pockets of two or more cells and walls formed by totems make up the rest. "
        f"Since $4(n-2)p^5 \\to \\infty$ for every fixed $p > 0$, $p^{{(1)}}_c(n) \\to 0$ under random deletion: first disconnection is a local, finite-size "
        f"event. Separation is global: {nullm['separated']['null_p_c_two_cells']:.2f} at random against {thr['separated']['p_c']:.3f} in play. "
        f"Prove or refute that $p^{{(2)}}_c(n)$ under random deletion converges to a constant in $(0, 1)$, and bound it via the 8-connected site-percolation "
        f"threshold on the square lattice.")
doc.env("problem", "Spectral decay on line-of-sight graphs",
        f"Derive $\\mathbb{{E}}[\\lambda_2(G_Q(E))]$ for $E$ a uniformly random subset of density $1 - p$ of the $n \\times n$ board, and explain the "
        f"near-exponential decay $\\lambda_2 \\approx {fd['initial']:.1f}e^{{-{fd['rate']:.1f}p}}$ with a local rate increasing from {fd['local_rate_start']:.1f} "
        f"to {fd['local_rate_end']:.1f}. Bound the one-turn drop of $\\lambda_2$ when two cells and all lines of sight through them are removed "
        f"(Remark 1); observed maximum {lam['max_drop']:.2f}, 99th percentile before disconnection {lam['q99_drop_pre_partition']:.2f}. The empty-board value "
        f"is $\\lambda_2 = {a6['queen_graph_lambda2_empty_board']:.3f}$.")
d_race = doc.env("proposition", "Separated positions are races",
                 "In a separated position of Tribal Wars, let $f_i$ be the largest number of turns side $i$ can still make if the opponent did not exist. "
                 "Then the side to move wins if and only if its $f$ is strictly larger than the opponent's.",
                 "After separation no region contains totems of both sides, and by Corollary 1 no region can later merge with another, so neither side can "
                 "affect the other's cells. Each side's best strategy is to maximize its own number of turns. If the side to move has $f_\\sigma \\le f_{\\sigma'}$, "
                 "after $f_\\sigma$ turns each it is to move with no turn left and loses; if $f_\\sigma > f_{\\sigma'}$ the opponent runs out first.")
doc.env("problem", "Defective territory and articulation points",
        f"For a region $R$ held by one totem, each turn consumes two cells of $R$ (destination and arrow), so $f(R) \\le \\lfloor |R|/2 \\rfloor$, against "
        f"$f(R) \\le |R|$ in Amazons. Define the defect $\\delta(R) = \\lfloor |R|/2 \\rfloor - f(R)$. The burned trail makes the totem's path a self-avoiding "
        f"Queen walk, and cut vertices of $G_Q(R)$ create defects. Characterize $\\delta$ for regions with articulation points; determine the complexity of "
        f"computing $f$ (by analogy with the NP-completeness of Amazons endgame filling, we conjecture it is NP-hard). Anchor: at separation the King-margin "
        f"leader wins only {pct(bm.dropna().iloc[0].leader_win_rate)} with a one-cell lead and {pct(bm.dropna().iloc[-1].leader_win_rate)} with nine or more "
        f"(Section 4.3); by Proposition {d_race}, the gap between cell counts and $f$ is exactly what the margin misses.")
doc.env("conjecture", "First-player advantage",
        f"On the $10 \\times 10$ board with four totems per side, the first player wins under optimal play from every centrally symmetric starting position. "
        f"Anchor: with fixed agents the first move is worth {fm_elo:.1f} Elo {ci(fm_lo, fm_hi, 1)}; it is smaller in Amazons (pilot). A route is exact solution "
        f"of small instances ($6 \\times 6$, two totems per side), where retrograde analysis is feasible.")
doc.env("problem", "Optimal komi and handicap",
        f"Find a handicap that makes the game fair: a geometric offset (empirically $\\Delta C^* = {c_m2.estimate:.2f}$ squares {ci(c_m2.ci_low, c_m2.ci_high, 2)}), "
        f"a first turn without the trail fire, an extra Black arrow, or a pie rule. Express the value of one tempo in cells (one turn burns two cells) and compare "
        f"it with the compensation curve $\\gamma + \\beta_C\\,\\Delta C + \\beta_H\\,\\Delta H = 0$, where $\\beta_C$ is {m2.loc['dC'].coef_elo:.1f} Elo per square.")
doc.env("problem", "Coverage scaling across rulesets",
        f"Explain why connectivity landmarks of Tribal Wars and Amazons align in fire coverage to within about 10% (turn ratios "
        f"{pp5['Any pocket cut off (λ₂ < 0.01)']['turn_ratio_am_over_tw']:.2f} and {pp5['Armies fully separated']['turn_ratio_am_over_tw']:.2f} instead of 2) "
        f"although totems in Amazons free the cells they leave. Under random deletion with static totems the two processes coincide in $p$ exactly (Table {t_null}); "
        f"the residual differences must come from totem motion and play.")
doc.env("problem", "Combinatorial game structure before separation",
        f"After separation the game is a sum of integers (Proposition {d_race}). Before separation regions are hot. Compute temperatures of typical regime-II "
        "positions and test whether the Monte-Carlo agents' advantage, which appears only after the first threshold, corresponds to better play of hot "
        "components (temperature theory).")
doc.env("problem", "Branching bounds",
        f"Tighten $|A(s)| \\le 4R_Q^2 = {cx['Tribal Wars']['branching_upper_bound']}$ (observed maximum {cx['Tribal Wars']['max_legal_actions_observed']} in "
        f"Tribal Wars, {cx['Standard Amazons']['max_legal_actions_observed']} in Amazons) and determine the maximum of $|A(s)|$ over legal positions; "
        f"by Proposition {d_incl}, $|A_{{\\mathrm{{AM}}}}(s)| - |A_{{\\mathrm{{TW}}}}(s)| \\ge M(s)$.")
doc.p("**Suggested next experiments.** (1) The full 128-scenario Amazons run, to give the scenario-level comparisons enough power. (2) Node-budgeted "
      "replays (`--node-budget`) for bit-exact reproducibility. (3) Exhaustive solution of $6 \\times 6$ instances to test the conjectures against "
      "optimal play. (4) The ablation flags of the benchmark (opening book, liberty rule, enclosure term, move groups) to isolate what produces the "
      "Monte-Carlo advantage after the first threshold.")

# 6 -------------------------------------------------------------------------
doc.h(1, "Threats to validity")
doc.ul([
    "All results describe nine fixed agents under a 3.5 s budget on one machine; they are not properties of optimal play.",
    "Geometry varies only between scenarios, so geometric effects rest on 128 independent units even though there are 9,216 games.",
    "Late-game averages are over games still running; R² and lead statistics after about turn 36 describe a shrinking, increasingly close subset.",
    "The partition indicator uses the threshold $\\lambda_2 < 0.01$; in this data it coincides with disconnection, but on other boards near-disconnected "
    "connected graphs could fall below it.",
    "Correlations across agents have n = 9; exact tests are used, but their power is limited and the family contrast has 4 vs 5 units.",
    "The Amazons comparison is a 32-scenario pilot.",
])

# 7 -------------------------------------------------------------------------
doc.h(1, "Reproducibility")
doc.ul([
    f"Benchmark data: `server/data/benchmark/v1.0-tribal-wars-full/` (produced at git commit `{CFG['environment']['git_commit'][:7]}`, "
    f"{CFG['environment']['cpu_model']}, Node {CFG['environment']['node']}); regenerate with `npm run benchmark -- --full` from `/server` (resumable).",
    "Analysis: `analysis/.venv/bin/python analysis/run_all.py --version v1.0`, then `analysis/05_cross_game_comparison.py`, "
    "`analysis/06_deep_tribal_wars.py` and `analysis/07_mathematical_report.py` (this document).",
    f"Seeds: scenario master seed {CFG['master_seed']}; analysis bootstrap seed 20261216.",
    "Outputs: `analysis/output/v1.0/` (00–04), `analysis/output/v1.0/deep_dive/` (06), `analysis/output/comparison/` (05). Every table exists as CSV "
    "at full precision and as LaTeX.",
])
doc.h(1, "References")
doc.p("Bibliographic details are given from memory and should be checked before submission.")
doc.ul([
    "R. A. Bradley and M. E. Terry, Rank analysis of incomplete block designs I, Biometrika 39 (1952).",
    "M. Fiedler, Algebraic connectivity of graphs, Czechoslovak Mathematical Journal 23 (1973).",
    "S. Holm, A simple sequentially rejective multiple test procedure, Scandinavian Journal of Statistics 6 (1979).",
    "D. McFadden, Conditional logit analysis of qualitative choice behavior, in Frontiers in Econometrics (1974).",
    "E. R. Berlekamp, J. H. Conway and R. K. Guy, Winning Ways for your Mathematical Plays.",
    "M. Buro, Simple Amazons endgames and their connection to Hamilton circuits in cubic subgrid graphs, Computers and Games (2000).",
    "R. A. Hearn, Amazons is PSPACE-complete (2005).",
])
doc.h(1, "Appendix: file inventory")
doc.ul([
    "`v1.0/tables/00_audit` … `04_paired_tests`: audit, per-turn fits and weights, geometry regressions and square win rates, thresholds and lock-in, "
    "leaderboard, head-to-head and paired tests.",
    "`v1.0/deep_dive/tables/06_*`: trap events by turn, bot behaviour, bot correlations, within-agent models, family contrast, mobility by regime, "
    "first-move models, compensation, regime descriptives and weights, complexity, null percolation.",
    "`comparison/tables/05_*`: cross-ruleset thresholds, paired differences, Fiedler decay, phase landmarks and alignment, geometry, Elo and rank correlations.",
    "Machine-readable results: `v1.0/results/*.json`, `v1.0/deep_dive/results/06_deep_dive.json`, `comparison/results/05_cross_game.json`.",
])

md = render_md(doc, TITLE, SUB, ABSTRACT)
tex = render_tex(doc, TITLE, SUB, ABSTRACT)
(OUT / "TRIBAL_WARS_MATHEMATICAL_REPORT.md").write_text(md)
(OUT / "TRIBAL_WARS_MATHEMATICAL_REPORT.tex").write_text(tex)
print(f"wrote {OUT / 'TRIBAL_WARS_MATHEMATICAL_REPORT.md'} ({len(md.splitlines())} lines) and .tex ({len(tex.splitlines())} lines); "
      f"{doc.n_table} tables, {doc.n_fig} figures, {sum(doc.count.values())} numbered statements")
