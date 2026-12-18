"""Builds the mathematician's technical report from the results of 00-06 (and the pilot 05).

Writes analysis/output/TRIBAL_WARS_MATHEMATICAL_REPORT.md, .tex and the Thai edition _TH.md from one document model
built once per language, so every number in all three files is read from the result files and the editions cannot drift
apart (analysis/08_build_pdfs.py turns the two Markdown files into PDFs).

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


MD_LABELS = {
    "en": {"abstract": "Abstract", "proof": "Proof", "table": "Table", "figure": "Figure", "appendix": "Appendix", "kinds": Doc.KINDS},
    "th": {"abstract": "บทคัดย่อ", "proof": "พิสูจน์", "table": "ตารางที่", "figure": "รูปที่", "appendix": "ภาคผนวก",
           "kinds": {"definition": "บทนิยาม", "proposition": "ประพจน์", "lemma": "บทตั้ง", "corollary": "บทแทรก",
                     "remark": "ข้อสังเกต", "conjecture": "ข้อความคาดการณ์", "problem": "ปัญหาเปิด"}},
}


def render_md(doc: Doc, title: str, subtitle: str, abstract: str, lang: str = "en") -> str:
    lab = MD_LABELS[lang]
    out = [f"# {title}", "", f"*{subtitle}*", "", f"**{lab['abstract']}.** {abstract}", ""]
    sec = [0, 0, 0]
    for b in doc.blocks:
        kind = b[0]
        if kind == "h":
            lvl = b[1]
            if b[2].startswith(lab["appendix"]):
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
            head = f"**{lab['kinds'][k]} {n}{f' ({t_})' if t_ else ''}.**"
            out += [f"> {head} {text}", ""]
            if proof:
                out += [f"> *{lab['proof']}.* {proof} ∎", ""]
        elif kind == "table":
            _, df, cap, n = b
            out += [f"**{lab['table']} {n}.** {cap}", "", md_table(df), ""]
        elif kind == "fig":
            _, path, cap, n = b
            out += [f"![{lab['figure']} {n}]({path})", "", f"*{lab['figure']} {n}. {cap}*", ""]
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

# --------------------------------------------------------------------------- Thai labels for strings that come from the result files
TH = {
    # regimes and events
    "Opening (pre-disconnection)": "ช่วงเปิดเกม (ก่อนกราฟขาด)", "Fragmentation (percolation squeeze)": "ช่วงแตกตัว (บีบตัวสู่การซึมผ่าน)",
    "Packing endgame (post-separation)": "ช่วงอัดพื้นที่ท้ายเกม (หลังแยกกองทัพ)",
    "partition": "กราฟขาด", "fragmented": "แตกกระจาย", "separated": "แยกกองทัพ",
    "Any pocket cut off (λ₂ < 0.01)": "มีพื้นที่ถูกตัดขาด (λ₂ < 0.01)", "Armies fully separated": "กองทัพแยกกันสมบูรณ์",
    "Game end (no legal move)": "จบเกม (ไม่มีตาเดินถูกกติกา)",
    "Tribal Wars": "Tribal Wars", "Standard Amazons": "Amazons มาตรฐาน",
    "I": "I", "II": "II", "III": "III", "whole game": "ทั้งเกม",
    # models
    "OLS white score": "OLS คะแนนฝ่ายขาว", "Paired logit (decisive twins)": "Paired logit (คู่แฝดที่แพ้ชนะต่างกัน)",
    "M0: first move only": "M0: ผู้เดินก่อนเท่านั้น", "M1: + centroid": "M1: + จุดศูนย์กลาง", "M2: + centroid + hull": "M2: + จุดศูนย์กลาง + เปลือกนูน",
    "Centroid offset dC* (squares), model M1": "ระยะชดเชยจุดศูนย์กลาง dC* (ช่อง), โมเดล M1",
    "Centroid offset dC* (squares) at dH = 0, model M2": "ระยะชดเชยจุดศูนย์กลาง dC* (ช่อง) ที่ dH = 0, โมเดล M2",
    "Hull offset dH* (squares^2) at dC = 0, model M2": "ระยะชดเชยเปลือกนูน dH* (ช่อง²) ที่ dC = 0, โมเดล M2",
    "Elo per square of centroid difference, M1": "Elo ต่อผลต่างจุดศูนย์กลาง 1 ช่อง, M1",
    "First-move advantage at dC = dH = 0 (Elo), M2": "ความได้เปรียบผู้เดินก่อนที่ dC = dH = 0 (Elo), M2",
    "MCTS": "MCTS", "Alpha-beta": "Alpha-beta",
    # bot-level metrics
    "Arrow distance, turns 1-10": "ระยะยิงลูกศร ตา 1-10", "Queen move distance, turns 1-10": "ระยะเดินแบบควีน ตา 1-10", "Elo": "Elo",
    "Liberty exchange (opp - own), turns 1-10": "การแลกช่องหายใจ (คู่แข่ง − ตนเอง) ตา 1-10",
    "Own liberties lost per move, turns 1-10": "ช่องหายใจของตนที่เสียต่อตา ตา 1-10",
    "Own mobility / initial, regimes I-II": "การเคลื่อนที่ของตน / ค่าเริ่มต้น ระยะ I-II",
    "Own mobility share, regimes I-II": "สัดส่วนการเคลื่อนที่ของตน ระยะ I-II",
    "Self-inflicted traps / game": "การขังตัวเอง / เกม", "Self-traps before partition / game": "การขังตัวเองก่อนกราฟขาด / เกม",
    "Traps inflicted on opponent / game": "การขังคู่แข่ง / เกม", "Win rate": "อัตราชนะ",
    "Team-mates sealed by own trail/arrow / game": "โทเทมฝ่ายเดียวกันที่ถูกรอยไฟ/ลูกศรของตนปิดล้อม / เกม",
    "Own totems next to the trail, turns 1-10": "โทเทมของตนที่ติดรอยไฟ ตา 1-10",
    "Opponent liberties removed per move, turns 1-10": "ช่องหายใจของคู่แข่งที่ถูกตัดต่อตา ตา 1-10",
}


# --------------------------------------------------------------------------- the document
def build(lang: str):
    th = lang == "th"
    L = lambda en, t: t if th else en
    tl = lambda s: TH[s] if th else s
    S = lambda en, t: L(en, t)  # alias for section titles
    doc = Doc()
    TITLE = L("Tribal Wars: an empirical and mathematical study of a two-cell-burn Amazons variant",
              "Tribal Wars: การศึกษาเชิงประจักษ์และเชิงคณิตศาสตร์ของเกมตระกูล Amazons แบบเผาสองช่อง")
    SUB = L("Technical report and research dossier, benchmark v1.0 (9,216 games, 128 stratified scenarios, 9 search agents)",
            "รายงานทางเทคนิคฉบับภาษาไทย (Executive & Mathematical Companion), benchmark v1.0 (9,216 เกม, 128 สถานการณ์เริ่มต้นแบบแบ่งชั้น, 9 เอเจนต์ค้นหา)")
    beta_k = lambda reg: regw[(regw.definition == 'population p_c boundaries') & (regw.spec.str.startswith('reduced')) & (regw.regime == reg)
                              & (regw.feature == 'voronoi_king_margin')].beta.iloc[0]
    ABSTRACT = L(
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
        f"structural facts the data rely on, disclose all anomalies, and list open problems for formal treatment.",
        f"Tribal Wars เป็นเกมสองผู้เล่นในตระกูล Amazons บนกระดาน $10 \\times 10$ ฝ่ายละสี่โทเทม โดยช่องที่โทเทมเดินออกจะถูกเผาไปด้วย "
        f"ทุกตาจึงลบช่องว่างออกพอดีสองช่อง รายงานนี้นำเสนอ benchmark จำนวน {a0['games']:,} เกมระหว่างเอเจนต์ค้นหาเก้าตัว (ตระกูล Monte-Carlo tree search "
        f"และ alpha-beta) จากตำแหน่งเริ่มต้นแบบแบ่งชั้น {a0['scenarios']} แบบ และวิเคราะห์ด้วยโมเดลเชิงสเปกตรัมของกราฟ โมเดลพื้นที่ และโมเดลจัดอันดับ "
        f"ช่องว่างทั้งหมดขาดออกจากกันที่สัดส่วนไฟ $p_c = {thr['partition']['p_c']:.3f}$ และกองทัพสองฝ่ายแยกขาดกันที่ $p_c = {thr['separated']['p_c']:.3f}$ "
        f"เกณฑ์ทั้งสองแบ่งเกมออกเป็นสามระยะเชิงประจักษ์ และสัดส่วน deviance ที่โมเดลพื้นที่อธิบายได้เพิ่มจากไม่เกิน {desc.loc['I'].r2_max:.2f} ในช่วงเปิดเกม "
        f"เป็น {desc.loc['III'].r2_max:.2f} ในช่วงท้ายเกม ค่าเฉลี่ยของความเชื่อมโยงเชิงพีชคณิตลดลงตามประมาณ $\\lambda_2 \\approx {fd['initial']:.1f}\\,e^{{-{fd['rate']:.1f}p}}$ "
        f"ก่อนกราฟขาดครั้งแรก การได้เดินก่อนมีค่า {fm_elo:.1f} Elo ซึ่งหักล้างได้ด้วยแต้มต่อจุดศูนย์กลางราว {c_m2.estimate:.1f} ช่อง "
        f"การเปรียบเทียบนำร่องกับ Amazons มาตรฐานชี้ว่าหมุดหมายของการซึมผ่านปรับตามสัดส่วนไฟ ไม่ใช่ตามจำนวนตา และอันดับของเอเจนต์ถ่ายทอดข้ามกติกาได้ "
        f"(Spearman $\\rho = {rc5['spearman_rho']:.2f}$) รายงานให้นิยามเชิงรูปนัย พิสูจน์ข้อเท็จจริงเชิงโครงสร้างที่ข้อมูลอาศัย เปิดเผยความผิดปกติทั้งหมด "
        f"และรวบรวมปัญหาเปิดสำหรับการพิสูจน์อย่างเป็นทางการ")

    # 1 ---------------------------------------------------------------------
    doc.h(1, S("Scope and summary", "บทสรุปผู้บริหารและขอบเขต"))
    doc.p(L("This dossier collects everything a formal treatment needs: the exact rules and metrics as implemented, the structural properties "
            "that hold by construction (with proofs), the empirical results with their uncertainty, and the open questions the data raise. "
            "All empirical statements refer to play by nine fixed search agents under a 3.5 s budget, not to optimal play. Conclusions about "
            "optimal play are stated as conjectures.",
            "เอกสารนี้รวบรวมทุกสิ่งที่การศึกษาเชิงรูปนัยต้องใช้ ได้แก่ กติกาและตัวชี้วัดตามที่โปรแกรมใช้จริง สมบัติเชิงโครงสร้างที่เป็นจริงโดยการสร้าง (พร้อมบทพิสูจน์) "
            "ผลเชิงประจักษ์พร้อมความไม่แน่นอน และคำถามเปิดที่ข้อมูลชี้ให้เห็น ข้อความเชิงประจักษ์ทั้งหมดหมายถึงการเล่นของเอเจนต์ค้นหาเก้าตัวที่มีงบเวลา 3.5 วินาทีต่อตา "
            "ไม่ใช่การเล่นที่เหมาะสมที่สุด ข้อสรุปเกี่ยวกับการเล่นที่เหมาะสมที่สุดจึงเขียนในรูปข้อความคาดการณ์"))
    doc.p(L("Main findings:", "ข้อค้นพบหลัก:"))
    doc.ul([
        L(f"**Two percolation thresholds.** The empty-square graph first disconnects at fire coverage $p = {thr['partition']['p_c']:.3f}$ "
          f"(95% CI {ci(thr['partition']['ci_low'], thr['partition']['ci_high'])}) and the armies are fully separated at $p = {thr['separated']['p_c']:.3f}$ "
          f"{ci(thr['separated']['ci_low'], thr['separated']['ci_high'])}. A random-deletion null model with static totems gives "
          f"{nullm['partition']['null_p_c_two_cells']:.2f} and {nullm['separated']['null_p_c_two_cells']:.2f}: strategic play disconnects slightly earlier "
          f"and separates the armies much earlier than chance.",
          f"**เกณฑ์การซึมผ่านสองระดับ** กราฟของช่องว่างขาดออกจากกันครั้งแรกที่สัดส่วนไฟ $p = {thr['partition']['p_c']:.3f}$ "
          f"(ช่วงความเชื่อมั่น 95% {ci(thr['partition']['ci_low'], thr['partition']['ci_high'])}) และกองทัพแยกขาดกันสมบูรณ์ที่ $p = {thr['separated']['p_c']:.3f}$ "
          f"{ci(thr['separated']['ci_low'], thr['separated']['ci_high'])} โมเดลอ้างอิงที่ลบช่องแบบสุ่มโดยโทเทมอยู่กับที่ได้ "
          f"{nullm['partition']['null_p_c_two_cells']:.2f} และ {nullm['separated']['null_p_c_two_cells']:.2f} แปลว่าการเล่นเชิงกลยุทธ์ทำให้กราฟขาดเร็วกว่าการสุ่มเล็กน้อย "
          f"และแยกกองทัพเร็วกว่าการสุ่มมาก"),
        L(f"**Three regimes.** Opening (turns {TI[0]}–{TI[1]}), fragmentation (turns {TII[0]}–{TII[1]}) and packing endgame (turns {TIII[0]}+). "
          f"King-distance territory dominates the outcome model in all three; its standardized weight rises from {beta_k('I'):.2f} to {beta_k('III'):.2f}.",
          f"**สามระยะของเกม** ช่วงเปิดเกม (ตา {TI[0]}–{TI[1]}) ช่วงแตกตัว (ตา {TII[0]}–{TII[1]}) และช่วงอัดพื้นที่ท้ายเกม (ตา {TIII[0]} ขึ้นไป) "
          f"พื้นที่ตามระยะแบบคิงเป็นตัวแปรหลักของโมเดลผลแพ้ชนะในทั้งสามระยะ น้ำหนักมาตรฐานของมันเพิ่มจาก {beta_k('I'):.2f} เป็น {beta_k('III'):.2f}"),
        L(f"**First-move advantage and fairness frontier.** White's first move is worth {fm_elo:.1f} Elo {ci(fm_lo, fm_hi, 1)} "
          f"(win probability {pct(p_white_equal)} between equal agents). Each square by which White's centroid is farther from the centre than Black's "
          f"costs White {-m2.loc['dC'].coef_elo:.1f} Elo {ci(-m2.loc['dC'].elo_high, -m2.loc['dC'].elo_low, 1)} (joint model with hull area), so a centroid "
          f"offset of {c_m2.estimate:.2f} squares {ci(c_m2.ci_low, c_m2.ci_high, 2)} neutralizes the first move.",
          f"**ความได้เปรียบของผู้เดินก่อนและเส้นพรมแดนความยุติธรรม** การได้เดินก่อนของฝ่ายขาวมีค่า {fm_elo:.1f} Elo {ci(fm_lo, fm_hi, 1)} "
          f"(ความน่าจะเป็นชนะ {pct(p_white_equal)} เมื่อเอเจนต์ฝีมือเท่ากัน) ทุก 1 ช่องที่จุดศูนย์กลางของฝ่ายขาวอยู่ห่างจากกลางกระดานมากกว่าฝ่ายดำ "
          f"ทำให้ฝ่ายขาวเสีย {-m2.loc['dC'].coef_elo:.1f} Elo {ci(-m2.loc['dC'].elo_high, -m2.loc['dC'].elo_low, 1)} (โมเดลร่วมกับพื้นที่เปลือกนูน) "
          f"ดังนั้นระยะชดเชยจุดศูนย์กลาง {c_m2.estimate:.2f} ช่อง {ci(c_m2.ci_low, c_m2.ci_high, 2)} จะหักล้างความได้เปรียบของผู้เดินก่อน"),
        L(f"**Self-trapping is an endgame phenomenon.** Of {tot['self_traps']:,} self-inflicted traps, {pct(tot['deadend'] / tot['self_traps'])} are moves into a "
          f"dead end and only {tot['premature_self_traps']} happen before the first disconnection. The requested link between mobility retention and "
          f"strength ($\\rho = +0.97$) is **not reproduced**: $\\rho = {c_mob.spearman_rho:+.2f}$ (exact {pv(c_mob.p_exact)}) in regimes I–II, rising to "
          f"{mob.loc['III'].spearman_rho_with_elo:+.2f} in regime III, where mobility is partly a consequence of winning.",
          f"**การขังตัวเองเป็นปรากฏการณ์ของท้ายเกม** จากการขังตัวเอง {tot['self_traps']:,} ครั้ง มี {pct(tot['deadend'] / tot['self_traps'])} ที่เป็นการเดินเข้าทางตัน "
          f"และมีเพียง {tot['premature_self_traps']} ครั้งที่เกิดก่อนกราฟขาดครั้งแรก ความสัมพันธ์ระหว่างการรักษาความคล่องตัวกับความแข็งแกร่ง "
          f"($\\rho = +0.97$) ที่ระบุในโจทย์ **ทำซ้ำไม่ได้** ได้ $\\rho = {c_mob.spearman_rho:+.2f}$ (exact {pv(c_mob.p_exact)}) ในระยะ I–II "
          f"และเพิ่มเป็น {mob.loc['III'].spearman_rho_with_elo:+.2f} ในระยะ III ซึ่งความคล่องตัวส่วนหนึ่งเป็นผลของการชนะอยู่แล้ว"),
        L(f"**Agents.** Monte-Carlo agents average {fam.loc['Elo'].mcts_mean - fam.loc['Elo'].alphabeta_mean:.0f} Elo more than alpha-beta agents; "
          f"their advantage appears only after the first percolation threshold.",
          f"**เอเจนต์** เอเจนต์ตระกูล Monte-Carlo มี Elo เฉลี่ยสูงกว่าตระกูล alpha-beta {fam.loc['Elo'].mcts_mean - fam.loc['Elo'].alphabeta_mean:.0f} Elo "
          f"และความได้เปรียบนี้ปรากฏหลังเกณฑ์การซึมผ่านแรกเท่านั้น"),
        L(f"**Cross-ruleset pilot.** Against standard Amazons on 32 shared scenarios, percolation landmarks occur "
          f"{pp5['Any pocket cut off (λ₂ < 0.01)']['turn_ratio_am_over_tw']:.2f}–{pp5['Game end (no legal move)']['turn_ratio_am_over_tw']:.2f} times later in turns "
          f"(2 would be pure coverage scaling) and the agent ranking transfers (Kendall $\\tau = {rc5['kendall_tau']:.2f}$).",
          f"**การเปรียบเทียบนำร่องข้ามกติกา** เมื่อเทียบกับ Amazons มาตรฐานบน 32 สถานการณ์เดียวกัน หมุดหมายของการซึมผ่านเกิดช้ากว่า "
          f"{pp5['Any pocket cut off (λ₂ < 0.01)']['turn_ratio_am_over_tw']:.2f}–{pp5['Game end (no legal move)']['turn_ratio_am_over_tw']:.2f} เท่าเมื่อนับเป็นตา "
          f"(ถ้าปรับตามสัดส่วนไฟล้วน ๆ จะได้ 2) และอันดับเอเจนต์ถ่ายทอดข้ามกติกาได้ (Kendall $\\tau = {rc5['kendall_tau']:.2f}$)"),
    ])

    # 2 ---------------------------------------------------------------------
    doc.h(1, S("The game", "ตัวเกม"))
    doc.h(2, S("Rules as implemented", "กติกาตามที่โปรแกรมใช้จริง"))
    doc.env("definition", L("Board and state", "กระดานและสถานะ"),
            L("Let $\\mathcal{C} = \\{0,\\dots,9\\}^2$ be the set of cells. A state is $s = (P_1, P_2, F, \\sigma)$ with disjoint sets "
              "$P_1, P_2, F \\subseteq \\mathcal{C}$, $|P_1| = |P_2| = 4$ (White's and Black's totems), fire set $F$, and side to move "
              "$\\sigma \\in \\{1, 2\\}$. The empty set is $E = \\mathcal{C} \\setminus (P_1 \\cup P_2 \\cup F)$. White ($\\sigma = 1$) moves first.",
              "ให้ $\\mathcal{C} = \\{0,\\dots,9\\}^2$ เป็นเซตของช่อง สถานะคือ $s = (P_1, P_2, F, \\sigma)$ โดย $P_1, P_2, F \\subseteq \\mathcal{C}$ "
              "เป็นเซตที่ไม่มีสมาชิกร่วมกัน $|P_1| = |P_2| = 4$ (โทเทมของฝ่ายขาวและฝ่ายดำ) $F$ คือเซตช่องไฟ และ $\\sigma \\in \\{1, 2\\}$ "
              "คือฝ่ายที่ถึงตาเดิน เซตช่องว่างคือ $E = \\mathcal{C} \\setminus (P_1 \\cup P_2 \\cup F)$ ฝ่ายขาว ($\\sigma = 1$) เดินก่อน"))
    doc.env("definition", L("Queen visibility", "การมองเห็นแบบควีน"),
            L("Two distinct cells $u, v$ are *aligned* if they share a row, a column or a diagonal. For a set $X \\subseteq \\mathcal{C}$, $u$ *sees* $v$ "
              "through $X$ if $u, v$ are aligned and every cell strictly between them lies in $X$. Write $N_Q(u; X) = \\{v \\in X : u \\text{ sees } v "
              "\\text{ through } X\\}$ and $N_8(u)$ for the at most eight king-neighbours of $u$.",
              "ช่องสองช่องที่ต่างกัน $u, v$ *อยู่ในแนวเดียวกัน* ถ้าอยู่แถวเดียวกัน คอลัมน์เดียวกัน หรือแนวทแยงเดียวกัน สำหรับเซต $X \\subseteq \\mathcal{C}$ "
              "กล่าวว่า $u$ *มองเห็น* $v$ ผ่าน $X$ ถ้า $u, v$ อยู่ในแนวเดียวกันและทุกช่องที่อยู่ระหว่างทั้งสองอยู่ใน $X$ เขียน "
              "$N_Q(u; X) = \\{v \\in X : u \\text{ มองเห็น } v \\text{ ผ่าน } X\\}$ และ $N_8(u)$ แทนเพื่อนบ้านแบบคิงของ $u$ ซึ่งมีไม่เกินแปดช่อง"))
    doc.env("definition", L("Turn of Tribal Wars", "หนึ่งตาของ Tribal Wars"),
            L("A turn of side $\\sigma$ is a triple $(a, b, c)$ with $a \\in P_\\sigma$ and $b \\in N_Q(a; E)$ (move), after which "
              "$E' = E \\setminus \\{b\\}$ and $a$ becomes fire, $F' = F \\cup \\{a\\}$; then $c \\in N_Q(b; E')$ (arrow), "
              "after which $F'' = F' \\cup \\{c\\}$ and $E'' = E' \\setminus \\{c\\}$. The totem now stands on $b$ and the turn passes to the other side.",
              "หนึ่งตาของฝ่าย $\\sigma$ คือสามสิ่งอันดับ $(a, b, c)$ โดย $a \\in P_\\sigma$ และ $b \\in N_Q(a; E)$ (การเดิน) หลังเดินแล้ว "
              "$E' = E \\setminus \\{b\\}$ และ $a$ กลายเป็นไฟ $F' = F \\cup \\{a\\}$ จากนั้น $c \\in N_Q(b; E')$ (ลูกศร) หลังยิงแล้ว "
              "$F'' = F' \\cup \\{c\\}$ และ $E'' = E' \\setminus \\{c\\}$ โทเทมยืนอยู่ที่ $b$ และตาเดินส่งต่อให้อีกฝ่าย"))
    doc.env("definition", L("Turn of standard Amazons", "หนึ่งตาของ Amazons มาตรฐาน"),
            L("Identical, except that the vacated cell becomes empty: $E' = (E \\setminus \\{b\\}) \\cup \\{a\\}$, $F' = F$, then "
              "$c \\in N_Q(b; E')$ and $F'' = F \\cup \\{c\\}$.",
              "เหมือนกันทุกประการ ยกเว้นช่องที่เดินออกกลับเป็นช่องว่าง: $E' = (E \\setminus \\{b\\}) \\cup \\{a\\}$, $F' = F$ จากนั้น "
              "$c \\in N_Q(b; E')$ และ $F'' = F \\cup \\{c\\}$"))
    doc.env("definition", L("End of the game", "การจบเกม"),
            L(f"A side that has no legal turn when it is to move loses. There are no draws and no passes. In the benchmark every one of the "
              f"{a0['games']:,} games ended this way.",
              f"ฝ่ายที่ถึงตาเดินแต่ไม่มีตาที่ถูกกติกาเป็นฝ่ายแพ้ ไม่มีผลเสมอและไม่มีการข้ามตา ใน benchmark ทั้ง {a0['games']:,} เกมจบด้วยวิธีนี้"))
    d_mono = doc.env("proposition", L("Monotone deletion", "การลบแบบทางเดียว"),
                     L("In Tribal Wars, after $t$ turns $E_t = E_0 \\setminus \\{b_1, c_1, \\dots, b_t, c_t\\}$, so $|E_t| = |E_0| - 2t$ and $|F_t| = |F_0| + 2t$. "
                       "With $F_0 = \\emptyset$ and $|E_0| = 92$, fire coverage is $p_t = |F_t|/100 = t/50$ and a game lasts at most 46 turns. "
                       "In standard Amazons $|E_t| = 92 - t$, $p_t = t/100$ and a game lasts at most 92 turns.",
                       "ใน Tribal Wars หลัง $t$ ตา $E_t = E_0 \\setminus \\{b_1, c_1, \\dots, b_t, c_t\\}$ ดังนั้น $|E_t| = |E_0| - 2t$ และ $|F_t| = |F_0| + 2t$ "
                       "เมื่อ $F_0 = \\emptyset$ และ $|E_0| = 92$ สัดส่วนไฟคือ $p_t = |F_t|/100 = t/50$ และเกมยาวไม่เกิน 46 ตา "
                       "ใน Amazons มาตรฐาน $|E_t| = 92 - t$, $p_t = t/100$ และเกมยาวไม่เกิน 92 ตา"),
                     L("In a Tribal Wars turn the cells $b$ and $c$ leave $E$, and $a$ moves from $P_\\sigma$ to $F$; no cell enters $E$. In Amazons, $b$ and $c$ leave $E$ "
                       "and $a$ enters it, a net loss of one cell.",
                       "ในหนึ่งตาของ Tribal Wars ช่อง $b$ และ $c$ ออกจาก $E$ และ $a$ ย้ายจาก $P_\\sigma$ ไปอยู่ใน $F$ ไม่มีช่องใดเข้าสู่ $E$ ส่วนใน Amazons "
                       "$b$ และ $c$ ออกจาก $E$ แต่ $a$ เข้ามาแทน สุทธิจึงเสียเพียงหนึ่งช่อง"))
    d_lemma = doc.env("lemma", L("Connectivity of the Queen graph", "การเชื่อมต่อของกราฟควีน"),
                      L("Let $G_Q(E)$ be the graph on $E$ with an edge $uv$ whenever $u$ sees $v$ through $E$. Its connected components are exactly the "
                        "8-connected components of $E$.",
                        "ให้ $G_Q(E)$ เป็นกราฟบน $E$ ที่มีเส้นเชื่อม $uv$ เมื่อ $u$ มองเห็น $v$ ผ่าน $E$ แล้วส่วนประกอบเชื่อมโยงของกราฟนี้ตรงกับ"
                        "ส่วนประกอบเชื่อมโยงแบบ 8 ทิศของ $E$ ทุกประการ"),
                      L("If $u$ sees $v$, the cells strictly between them, together with $u$ and $v$, form an 8-connected path inside $E$. Conversely, "
                        "king-neighbours in $E$ are aligned with nothing between them, so they see each other.",
                        "ถ้า $u$ มองเห็น $v$ ช่องที่อยู่ระหว่างทั้งสองรวมกับ $u$ และ $v$ เป็นวิถีแบบ 8 ทิศภายใน $E$ ในทางกลับกัน "
                        "เพื่อนบ้านแบบคิงใน $E$ อยู่ในแนวเดียวกันโดยไม่มีช่องใดคั่น จึงมองเห็นกัน"))
    doc.env("corollary", L("Absorbing events", "เหตุการณ์ที่ย้อนกลับไม่ได้"),
            L(f"In Tribal Wars: (i) a totem with $N_8(x) \\cap E = \\emptyset$ (a *trapped* totem) stays trapped for the rest of the game; (ii) the "
              f"component partition of $G_Q(E_t)$ only refines over time; hence (iii) disconnection of $G_Q(E_t)$ and separation of the armies "
              f"(Definition 9) are absorbing. None of (i)–(iii) holds in standard Amazons, where vacated cells re-enter $E$.",
              f"ใน Tribal Wars: (i) โทเทมที่ $N_8(x) \\cap E = \\emptyset$ (โทเทมที่ *ติดกับ*) จะติดกับไปตลอดเกม (ii) การแบ่งส่วนประกอบของ $G_Q(E_t)$ "
              f"มีแต่ละเอียดขึ้นตามเวลา ดังนั้น (iii) การขาดของ $G_Q(E_t)$ และการแยกกองทัพ (บทนิยาม 9) เป็นเหตุการณ์ที่ย้อนกลับไม่ได้ "
              f"ข้อ (i)–(iii) ไม่เป็นจริงใน Amazons มาตรฐาน เพราะช่องที่เดินออกกลับเข้าสู่ $E$"),
            L(f"A trapped totem cannot move, and $E$ only loses cells by Proposition {d_mono}, so its neighbourhood stays free of empty cells. "
              f"By Lemma {d_lemma} components are 8-connected components of $E_t$, and the 8-adjacency graph of $E_{{t+1}} \\subseteq E_t$ is an induced subgraph "
              f"of that of $E_t$, so no two components can merge.",
              f"โทเทมที่ติดกับเดินไม่ได้ และตามประพจน์ {d_mono} เซต $E$ มีแต่เสียช่อง เพื่อนบ้านของมันจึงไม่มีช่องว่างตลอดไป "
              f"ตามบทตั้ง {d_lemma} ส่วนประกอบคือส่วนประกอบแบบ 8 ทิศของ $E_t$ และกราฟประชิดแบบ 8 ทิศของ $E_{{t+1}} \\subseteq E_t$ เป็นกราฟย่อยเหนี่ยวนำ"
              f"ของกราฟของ $E_t$ ส่วนประกอบสองส่วนจึงรวมกันไม่ได้"))
    doc.p(L(f"These facts hold on the data: across all {a0['turns']:,} turns, no trapped count ever decreases ({inv['trapped_decreases']} violations), "
            f"trapped counts recomputed from the boards agree with the logged metrics in {pct(inv['trapped_recomputed_agreement'])} of positions, and "
            f"$|p_t - t/50|$ stays below $10^{{-15}}$ (floating-point rounding).",
            f"ข้อเท็จจริงเหล่านี้ตรงกับข้อมูล: ตลอด {a0['turns']:,} ตา จำนวนโทเทมที่ติดกับไม่เคยลดลง (ละเมิด {inv['trapped_decreases']} ครั้ง) "
            f"จำนวนที่คำนวณใหม่จากกระดานตรงกับค่าที่บันทึกไว้ใน {pct(inv['trapped_recomputed_agreement'])} ของตำแหน่ง และ "
            f"$|p_t - t/50|$ ต่ำกว่า $10^{{-15}}$ (ความคลาดเคลื่อนจากการปัดเศษทศนิยม)"))
    d_incl = doc.env("proposition", L("Action-set inclusion", "การบรรจุของเซตตาเดิน"),
                     L("For every state $s$, the set of legal Tribal Wars turns is contained in the set of legal Amazons turns from the same state, and "
                       "$|A_{\\mathrm{AM}}(s)| \\ge |A_{\\mathrm{TW}}(s)| + M(s)$, where $M(s)$ is the number of legal moves $(a, b)$.",
                       "สำหรับทุกสถานะ $s$ เซตของตาที่ถูกกติกาใน Tribal Wars เป็นสับเซตของเซตตาที่ถูกกติกาใน Amazons จากสถานะเดียวกัน และ "
                       "$|A_{\\mathrm{AM}}(s)| \\ge |A_{\\mathrm{TW}}(s)| + M(s)$ เมื่อ $M(s)$ คือจำนวนการเดิน $(a, b)$ ที่ถูกกติกา"),
                     L("Moves coincide. For a fixed move $(a, b)$, the Tribal Wars arrow set is $N_Q(b; E \\setminus \\{b\\})$ while the Amazons arrow set is "
                       "$N_Q(b; (E \\setminus \\{b\\}) \\cup \\{a\\})$, a superset because enlarging the see-through set only adds visible cells. In addition "
                       "$c = a$ is always a legal Amazons arrow (the segment from $b$ back to $a$ was empty for the move to be legal), and never a Tribal Wars arrow.",
                       "การเดินเหมือนกัน สำหรับการเดิน $(a, b)$ ที่กำหนด เซตลูกศรของ Tribal Wars คือ $N_Q(b; E \\setminus \\{b\\})$ ส่วนของ Amazons คือ "
                       "$N_Q(b; (E \\setminus \\{b\\}) \\cup \\{a\\})$ ซึ่งเป็นซูเปอร์เซต เพราะการขยายเซตที่มองผ่านได้มีแต่เพิ่มช่องที่มองเห็น นอกจากนี้ "
                       "$c = a$ เป็นลูกศรที่ถูกกติกาใน Amazons เสมอ (ส่วนของเส้นจาก $b$ กลับไป $a$ ว่างอยู่แล้วการเดินจึงถูกกติกา) แต่ไม่เคยเป็นลูกศรใน Tribal Wars"))
    doc.env("remark", L("Line-of-sight deletion", "การลบเส้นสายตา"),
            L(f"Removing a cell $v$ from $E$ deletes from $G_Q$ not only $v$ but every edge whose segment passes through $v$, so $G_Q(E \\setminus \\{{v\\}})$ "
              f"is in general a proper subgraph of $G_Q(E) - v$. Classical vertex-deletion bounds for the algebraic connectivity (e.g. Fiedler's "
              f"$a(G - v) \\ge a(G) - 1$) therefore do not apply directly. Empirically $\\lambda_2$ is not monotone along a game: it increases in "
              f"{pct(lam['share_increase'])} of all turns ({pct(lam['share_increase_pre_partition'])} before the first disconnection), and the largest one-turn "
              f"drop is {lam['max_drop']:.2f}.",
              f"การลบช่อง $v$ ออกจาก $E$ ไม่ได้ลบแค่ $v$ ออกจาก $G_Q$ แต่ลบทุกเส้นเชื่อมที่ส่วนของเส้นผ่าน $v$ ด้วย ดังนั้น $G_Q(E \\setminus \\{{v\\}})$ "
              f"โดยทั่วไปเป็นกราฟย่อยแท้ของ $G_Q(E) - v$ ขอบเขตคลาสสิกของความเชื่อมโยงเชิงพีชคณิตเมื่อลบจุดยอด (เช่นของ Fiedler "
              f"$a(G - v) \\ge a(G) - 1$) จึงใช้ตรง ๆ ไม่ได้ ในเชิงประจักษ์ $\\lambda_2$ ไม่ได้ลดลงทางเดียวตลอดเกม: มันเพิ่มขึ้นใน "
              f"{pct(lam['share_increase'])} ของทุกตา ({pct(lam['share_increase_pre_partition'])} ก่อนกราฟขาดครั้งแรก) และการลดลงมากที่สุดในหนึ่งตาคือ {lam['max_drop']:.2f}"))

    doc.h(2, S("Complexity", "ความซับซ้อน"))
    doc.p(L("Since the side to move is determined by the parity of the number of turns played, a crude upper bound on the number of positions is",
            "เนื่องจากฝ่ายที่ถึงตาเดินกำหนดได้จากความเป็นคู่หรือคี่ของจำนวนตาที่เล่นไปแล้ว ขอบเขตบนอย่างหยาบของจำนวนตำแหน่งคือ"))
    doc.eq(r"|\mathcal{S}_{\mathrm{TW}}| \le \sum_{t=0}^{46} \binom{100}{4,\,4,\,2t,\,92-2t}, \qquad "
           r"|\mathcal{S}_{\mathrm{AM}}| \le \sum_{t=0}^{92} \binom{100}{4,\,4,\,t,\,92-t}.")
    rq, bub = cx['Tribal Wars']['queen_reach_max'], cx['Tribal Wars']['branching_upper_bound']
    doc.p(L(f"Let $R_Q = \\max_u |N_Q(u; \\mathcal{{C}})| = {rq}$ be the largest Queen reach on the empty board. Each "
            f"of the four totems has at most $R_Q$ destinations and each destination at most $R_Q$ arrow targets, so $|A(s)| \\le 4R_Q^2 = "
            f"{bub}$ in both rulesets. Table {doc.n_table + 1} compares these bounds with the data; the game-tree "
            "figure is the sum over turns of the mean $\\log_{10}$ branching, up to the mean game length.",
            f"ให้ $R_Q = \\max_u |N_Q(u; \\mathcal{{C}})| = {rq}$ เป็นระยะเอื้อมแบบควีนที่มากที่สุดบนกระดานว่าง โทเทมแต่ละตัวในสี่ตัวมีจุดหมายไม่เกิน $R_Q$ "
            f"ช่อง และแต่ละจุดหมายมีเป้าลูกศรไม่เกิน $R_Q$ ช่อง ดังนั้น $|A(s)| \\le 4R_Q^2 = {bub}$ ในทั้งสองกติกา ตารางที่ {doc.n_table + 1} "
            "เทียบขอบเขตเหล่านี้กับข้อมูล ขนาดต้นไม้เกมคือผลรวมตามตาของค่าเฉลี่ย $\\log_{10}$ ของจำนวนตาเดิน ไปจนถึงความยาวเกมเฉลี่ย"))
    doc.table(pd.DataFrame([{L("ruleset", "กติกา"): tl(r), L("fires per turn", "ไฟต่อตา"): cx[r]["fires_per_turn"], L("max turns", "ตาสูงสุด"): cx[r]["max_turns"],
                             L("log10 positions (upper bound)", "log10 จำนวนตำแหน่ง (ขอบเขตบน)"): f(cx[r]["log10_states_upper"], 1),
                             L("mean length (turns)", "ความยาวเฉลี่ย (ตา)"): f(cx[r]["mean_game_length"], 1),
                             L("branching, turn 1 (geometric mean)", "จำนวนตาเดิน ตาแรก (ค่าเฉลี่ยเรขาคณิต)"): f(cx[r]["geo_mean_branching_turn1"], 0),
                             L("max branching observed", "จำนวนตาเดินสูงสุดที่พบ"): cx[r]["max_legal_actions_observed"],
                             L("log10 game tree", "log10 ต้นไม้เกม"): f(cx[r]["log10_game_tree"], 1)}
                            for r in ("Tribal Wars", "Standard Amazons")]),
              L("State-space bounds and empirical game-tree complexity, 10×10 board, 4 totems per side. Amazons figures come from the 2,304-game pilot.",
                "ขอบเขตของปริภูมิสถานะและความซับซ้อนของต้นไม้เกมเชิงประจักษ์ กระดาน 10×10 ฝ่ายละ 4 โทเทม ตัวเลขของ Amazons มาจากชุดนำร่อง 2,304 เกม"))

    doc.h(2, S("Benchmark design", "การออกแบบ benchmark"))
    mc_list, ab_list = ", ".join(f"`{a}`" for a in mcts), ", ".join(f"`{a}`" for a in ab)
    doc.ul([
        L(f"**Scenarios.** {a0['scenarios']} starting positions, each 4 White and 4 Black totems drawn uniformly (mulberry32, seeds derived from master seed "
          f"{CFG['master_seed']}), stratified $2 \\times 2 \\times 2$ by median splits of centroid distance, pairwise spread and symmetry index "
          "(8 strata × 16 scenarios). There is no placement phase: play starts from the scenario.",
          f"**สถานการณ์เริ่มต้น** ตำแหน่งเริ่มต้น {a0['scenarios']} แบบ แต่ละแบบสุ่มโทเทมขาว 4 ตัวและดำ 4 ตัวอย่างสม่ำเสมอ (mulberry32 โดย seed สืบจาก master seed "
          f"{CFG['master_seed']}) แบ่งชั้น $2 \\times 2 \\times 2$ ตามค่ามัธยฐานของระยะจุดศูนย์กลาง การกระจายตัวระหว่างคู่ และดัชนีสมมาตร "
          "(8 ชั้น × 16 สถานการณ์) ไม่มีช่วงวางโทเทม: เกมเริ่มจากสถานการณ์ทันที"),
        L(f"**Agents.** Nine research bots: Monte-Carlo family ({mc_list}) and alpha-beta family ({ab_list}). Family membership is read from the data: "
          "Monte-Carlo agents report playout counts on more than half of their turns.",
          f"**เอเจนต์** บอตวิจัยเก้าตัว: ตระกูล Monte-Carlo ({mc_list}) และตระกูล alpha-beta ({ab_list}) การจัดตระกูลอ่านจากข้อมูล: "
          "เอเจนต์ Monte-Carlo รายงานจำนวน playout ในมากกว่าครึ่งหนึ่งของตาที่เดิน"),
        L(f"**Schedule.** Every one of the 36 unordered pairs plays every scenario twice with colours swapped: {a0['games']:,} games, "
          f"{a0['turns']:,} turns, {a0['positions']:,} logged positions. Budget {CFG['bot_budget_ms']} ms per turn, hard ceiling "
          f"{CFG['hard_ceiling_ms']} ms (a bot that misses it is replaced for that turn by a heuristic).",
          f"**ตารางการแข่ง** คู่เอเจนต์ทั้ง 36 คู่เล่นทุกสถานการณ์สองครั้งโดยสลับสี: {a0['games']:,} เกม {a0['turns']:,} ตา "
          f"{a0['positions']:,} ตำแหน่งที่บันทึก งบเวลา {CFG['bot_budget_ms']} ms ต่อตา เพดานเด็ดขาด {CFG['hard_ceiling_ms']} ms "
          "(บอตที่เกินเพดานจะถูกแทนด้วย heuristic สำหรับตานั้น)"),
        L(f"**Audit.** {a0['passed']} checks passed, {a0['failed']} failed. Game length {a0['min_turns']}–{a0['max_turns']} turns (mean {a0['mean_turns']:.1f}). "
          f"White won {a0['white_wins']:,} games.",
          f"**การตรวจสอบ** ผ่าน {a0['passed']} รายการ ไม่ผ่าน {a0['failed']} รายการ ความยาวเกม {a0['min_turns']}–{a0['max_turns']} ตา (เฉลี่ย {a0['mean_turns']:.1f}) "
          f"ฝ่ายขาวชนะ {a0['white_wins']:,} เกม"),
    ])
    doc.p(L("**Anomaly disclosures.**", "**การเปิดเผยความผิดปกติ**"))
    think = warn[1]['detail'].split(': ', 1)[-1] if len(warn) > 1 else ""
    hours = float(think.split()[0]) / 3600 if think else 0
    doc.ul([L(f"One fallback turn in {a0['turns']:,}: game `s083-p19-sw1`, turn 25 (`tds-endgame`) missed the hard ceiling and was played by the "
              "heuristic. The game is kept.",
              f"มีตา fallback หนึ่งตาจาก {a0['turns']:,} ตา: เกม `s083-p19-sw1` ตาที่ 25 (`tds-endgame`) เกินเพดานเวลาและถูกเล่นแทนด้วย heuristic "
              "เกมนี้ยังคงใช้ในการวิเคราะห์"),
            L(f"Logged think time of that same turn: {think} (about {hours:.1f} h). This logged wall-clock time is impossible under the 5 s ceiling and belongs "
              "to the same turn as the fallback (the cause, for example a suspended host process, was not established). The heuristic's move was recorded, so "
              "the game is valid, but this think time should be excluded from timing analyses.",
              f"เวลาคิดที่บันทึกของตาเดียวกันนั้น: {think} (ประมาณ {hours:.1f} ชั่วโมง) เวลานี้เป็นไปไม่ได้ภายใต้เพดาน 5 วินาที และเป็นตาเดียวกับ fallback "
              "(ยังไม่ทราบสาเหตุแน่ชัด เช่น เครื่องโฮสต์ถูกพักการทำงาน) ตาเดินของ heuristic ถูกบันทึกไว้ เกมจึงใช้ได้ แต่ควรตัดเวลาคิดนี้ออกจากการวิเคราะห์เรื่องเวลา"),
            L(f"Scenario {', '.join(init_part)} starts already partitioned (corner j10 is walled in by totems on i10, i9 and j9). Its 72 games register the first "
              "disconnection at turn 0, which the threshold estimator counts at $p = 0$.",
              f"สถานการณ์ {', '.join(init_part)} เริ่มต้นโดยกราฟขาดอยู่แล้ว (มุม j10 ถูกล้อมด้วยโทเทมที่ i10, i9 และ j9) ทั้ง 72 เกมของสถานการณ์นี้"
              "บันทึกการขาดครั้งแรกที่ตา 0 ซึ่งตัวประมาณเกณฑ์นับที่ $p = 0$"),
            L("Time-budgeted search depends on machine load, so individual games are not bit-reproducible; the scenario set and all seeds are.",
              "การค้นหาที่จำกัดด้วยเวลาขึ้นกับภาระของเครื่อง แต่ละเกมจึงทำซ้ำให้ได้ผลตรงทุกบิตไม่ได้ แต่ชุดสถานการณ์และ seed ทั้งหมดทำซ้ำได้")])

    # 3 ---------------------------------------------------------------------
    doc.h(1, S("Formal definitions of the metrics", "นิยามเชิงรูปนัยของตัวชี้วัด"))
    doc.env("definition", L("Queen and King distance", "ระยะแบบควีนและแบบคิง"),
            L("For side $i$ and an empty cell $v$, $d^Q_i(v)$ is the least number of Queen slides (through $E$) by which some totem of side $i$ can reach $v$, "
              "and $d^K_i(v)$ the least number of king steps inside $E$; both are $\\infty$ if $v$ is unreachable. They are computed by multi-source "
              "breadth-first search from all totems of the side.",
              "สำหรับฝ่าย $i$ และช่องว่าง $v$ ให้ $d^Q_i(v)$ เป็นจำนวนการเลื่อนแบบควีน (ผ่าน $E$) ที่น้อยที่สุดที่โทเทมบางตัวของฝ่าย $i$ ใช้ไปถึง $v$ "
              "และ $d^K_i(v)$ เป็นจำนวนก้าวแบบคิงภายใน $E$ ที่น้อยที่สุด ทั้งสองเป็น $\\infty$ ถ้าไปไม่ถึง $v$ คำนวณด้วยการค้นหาแนวกว้าง"
              "จากหลายจุดเริ่มต้น โดยเริ่มจากโทเทมทุกตัวของฝ่ายนั้น"))
    doc.env("definition", L("Voronoi margins", "ส่วนต่าง Voronoi"),
            L("The Queen margin is $V^Q = |\\{v \\in E : d^Q_1(v) < d^Q_2(v)\\}| - |\\{v \\in E : d^Q_2(v) < d^Q_1(v)\\}|$ and the King margin $V^K$ is defined "
              "with $d^K$. Ties, including cells unreachable for both sides, count for neither; a cell reachable by one side only counts for that side. "
              "Positive values favour White.",
              "ส่วนต่างแบบควีนคือ $V^Q = |\\{v \\in E : d^Q_1(v) < d^Q_2(v)\\}| - |\\{v \\in E : d^Q_2(v) < d^Q_1(v)\\}|$ และส่วนต่างแบบคิง $V^K$ "
              "นิยามแบบเดียวกันด้วย $d^K$ ช่องที่ระยะเท่ากัน รวมถึงช่องที่ทั้งสองฝ่ายไปไม่ถึง ไม่นับให้ฝ่ายใด ช่องที่ไปถึงได้เพียงฝ่ายเดียวนับให้ฝ่ายนั้น "
              "ค่าบวกหมายถึงฝ่ายขาวได้เปรียบ"))
    doc.env("definition", L("Mobility and traps", "ความคล่องตัวและการติดกับ"),
            L("The mobility of side $i$ is $M_i = \\sum_{x \\in P_i} |N_Q(x; E)|$ and the number of trapped totems is $T_i = |\\{x \\in P_i : N_8(x) \\cap E = \\emptyset\\}|$. "
              "Features in the outcome models are $V^Q$, $V^K$, $M_1 - M_2$ and $T_1 - T_2$.",
              "ความคล่องตัวของฝ่าย $i$ คือ $M_i = \\sum_{x \\in P_i} |N_Q(x; E)|$ และจำนวนโทเทมที่ติดกับคือ $T_i = |\\{x \\in P_i : N_8(x) \\cap E = \\emptyset\\}|$ "
              "ตัวแปรในโมเดลผลแพ้ชนะคือ $V^Q$, $V^K$, $M_1 - M_2$ และ $T_1 - T_2$"))
    doc.env("definition", L("Laplacian, Fiedler value and the two events", "Laplacian ค่า Fiedler และเหตุการณ์ทั้งสอง"),
            L("Let $A$ be the adjacency matrix of $G_Q(E)$, $D$ its degree matrix and $L = D - A$. The Fiedler value $\\lambda_2(s)$ is the second-smallest "
              "eigenvalue of $L$, which is positive if and only if $G_Q(E)$ is connected ($|E| \\ge 2$). The position is *partitioned* if $\\lambda_2 < 0.01$. "
              "It is *separated* if no 8-connected component of $E$ is adjacent to totems of both sides.",
              "ให้ $A$ เป็นเมทริกซ์ประชิดของ $G_Q(E)$ $D$ เป็นเมทริกซ์ดีกรี และ $L = D - A$ ค่า Fiedler $\\lambda_2(s)$ คือค่าเฉพาะที่เล็กเป็นอันดับสองของ $L$ "
              "ซึ่งเป็นบวกก็ต่อเมื่อ $G_Q(E)$ เชื่อมโยงกัน ($|E| \\ge 2$) ตำแหน่งหนึ่ง *กราฟขาด* ถ้า $\\lambda_2 < 0.01$ "
              "และ *แยกกองทัพ* ถ้าไม่มีส่วนประกอบแบบ 8 ทิศของ $E$ ใดที่ติดกับโทเทมของทั้งสองฝ่าย"))
    doc.p(L(f"In the data the partition indicator coincides with disconnection: all {inv['partition_positions']:,} partitioned positions have $\\lambda_2 = 0$ "
            f"exactly ({inv['partition_positions_lambda2_positive']} have $0 < \\lambda_2 < 0.01$). For reference, the Queen graph of the empty $10 \\times 10$ "
            f"board has $\\lambda_2 = {a6['queen_graph_lambda2_empty_board']:.3f}$, and the mean over the 128 starting positions is {fd['initial']:.2f}.",
            f"ในข้อมูล ตัวบ่งชี้กราฟขาดตรงกับการขาดจริง: ตำแหน่งที่กราฟขาดทั้ง {inv['partition_positions']:,} ตำแหน่งมี $\\lambda_2 = 0$ พอดี "
            f"(มี {inv['partition_positions_lambda2_positive']} ตำแหน่งที่ $0 < \\lambda_2 < 0.01$) เพื่อการอ้างอิง กราฟควีนของกระดานว่าง $10 \\times 10$ "
            f"มี $\\lambda_2 = {a6['queen_graph_lambda2_empty_board']:.3f}$ และค่าเฉลี่ยบน 128 ตำแหน่งเริ่มต้นคือ {fd['initial']:.2f}"))
    doc.env("definition", L("Empirical percolation threshold", "เกณฑ์การซึมผ่านเชิงประจักษ์"),
            L("For an event $e$ and game $g$ let $\\tau_e(g)$ be the first turn at which $e$ holds, and $\\hat F_e(p) = N^{-1} |\\{g : \\tau_e(g)/50 \\le p\\}|$, "
              "where a game that never has the event counts as not yet having it. Then $\\hat p_c(e) = \\inf\\{p : \\hat F_e(p) \\ge 1/2\\}$, linearly "
              "interpolated between turns. This is a finite-size first-passage median, not a critical point in the sense of percolation theory.",
              "สำหรับเหตุการณ์ $e$ และเกม $g$ ให้ $\\tau_e(g)$ เป็นตาแรกที่ $e$ เกิดขึ้น และ $\\hat F_e(p) = N^{-1} |\\{g : \\tau_e(g)/50 \\le p\\}|$ "
              "โดยเกมที่ไม่เคยเกิดเหตุการณ์นับว่ายังไม่เกิด จากนั้น $\\hat p_c(e) = \\inf\\{p : \\hat F_e(p) \\ge 1/2\\}$ ประมาณค่าเชิงเส้นระหว่างตา "
              "ค่านี้คือมัธยฐานของเวลาที่เกิดครั้งแรกบนระบบขนาดจำกัด ไม่ใช่จุดวิกฤตในความหมายของทฤษฎีการซึมผ่าน"))
    doc.env("definition", L("Outcome models", "โมเดลผลแพ้ชนะ"),
            L("For each turn $t$ (or each regime), $\\Pr(\\text{White wins} \\mid z) = \\sigma(\\alpha + \\beta^\\top z)$, where $z$ are the features standardized "
              "within the turn, $\\sigma(x) = 1/(1 + e^{-x})$. Fit quality is McFadden's $R^2 = 1 - \\ell(\\hat\\beta)/\\ell_0$. Individual weights are "
              "reported only while the largest variance inflation factor is below 10, because once the armies separate $V^Q$ and $V^K$ become nearly "
              "identical. Terminal positions are excluded (they restate the result).",
              "สำหรับแต่ละตา $t$ (หรือแต่ละระยะ) $\\Pr(\\text{ฝ่ายขาวชนะ} \\mid z) = \\sigma(\\alpha + \\beta^\\top z)$ โดย $z$ คือตัวแปรที่ปรับมาตรฐานภายในตา "
              "และ $\\sigma(x) = 1/(1 + e^{-x})$ คุณภาพของการประมาณวัดด้วย McFadden $R^2 = 1 - \\ell(\\hat\\beta)/\\ell_0$ น้ำหนักรายตัวแปรจะรายงานเฉพาะเมื่อ "
              "variance inflation factor สูงสุดต่ำกว่า 10 เพราะหลังแยกกองทัพ $V^Q$ และ $V^K$ แทบเท่ากัน ตำแหน่งสุดท้ายของเกมถูกตัดออก (เพราะเท่ากับบอกผลอยู่แล้ว)"))
    doc.env("definition", L("Bradley–Terry model with a first-move term", "โมเดล Bradley–Terry ที่มีพจน์ผู้เดินก่อน"),
            L("For agents $i$ (White) and $j$ (Black), $\\Pr(i \\text{ wins}) = \\sigma(\\theta_i - \\theta_j + \\gamma)$ with $\\sum_k \\theta_k = 0$, fitted by "
              "maximum likelihood. Ratings are reported as $1500 + \\tfrac{400}{\\ln 10}\\theta_i$ Elo and the first-move value as $\\tfrac{400}{\\ln 10}\\gamma$. "
              "The geometric extension adds $\\beta_C\\,\\Delta C + \\beta_H\\,\\Delta H$, where $\\Delta C$ is White's minus Black's centroid distance to the board "
              "centre $(4.5, 4.5)$ in squares and $\\Delta H$ the difference of convex-hull areas in squares$^2$. The *equilibrium compensation curve* is the line "
              "$\\gamma + \\beta_C\\,\\Delta C + \\beta_H\\,\\Delta H = 0$.",
              "สำหรับเอเจนต์ $i$ (ขาว) และ $j$ (ดำ) $\\Pr(i \\text{ ชนะ}) = \\sigma(\\theta_i - \\theta_j + \\gamma)$ โดย $\\sum_k \\theta_k = 0$ "
              "ประมาณด้วยภาวะน่าจะเป็นสูงสุด (MLE) คะแนนรายงานเป็น $1500 + \\tfrac{400}{\\ln 10}\\theta_i$ Elo และค่าของการเดินก่อนเป็น $\\tfrac{400}{\\ln 10}\\gamma$ "
              "ส่วนขยายเชิงเรขาคณิตเพิ่ม $\\beta_C\\,\\Delta C + \\beta_H\\,\\Delta H$ โดย $\\Delta C$ คือระยะจากจุดศูนย์กลางของฝ่ายขาวถึงกลางกระดาน "
              "$(4.5, 4.5)$ ลบด้วยของฝ่ายดำ (หน่วยช่อง) และ $\\Delta H$ คือผลต่างของพื้นที่เปลือกนูน (หน่วยช่อง$^2$) *เส้นโค้งชดเชยสมดุล* คือเส้น "
              "$\\gamma + \\beta_C\\,\\Delta C + \\beta_H\\,\\Delta H = 0$"))
    doc.p(L("**Statistical conventions.** Games on one scenario share its starting position, so every confidence interval resamples or clusters by "
            "scenario (1,000 bootstrap draws unless stated). Multiple tests within a family are Holm-adjusted ($p_{\\mathrm{Holm}}$). "
            "Bot-level correlations use exact permutation p-values over all $9!$ orderings; family contrasts use all $\\binom{9}{4} = 126$ labellings. "
            "Paired agent comparisons use exact McNemar tests on colour-swapped twins.",
            "**แนวปฏิบัติทางสถิติ** เกมในสถานการณ์เดียวกันใช้ตำแหน่งเริ่มต้นร่วมกัน ช่วงความเชื่อมั่นทุกช่วงจึงสุ่มซ้ำหรือจัดกลุ่มตามสถานการณ์ "
            "(bootstrap 1,000 รอบ เว้นแต่ระบุไว้) การทดสอบหลายครั้งภายในกลุ่มเดียวกันปรับด้วยวิธี Holm ($p_{\\mathrm{Holm}}$) "
            "สหสัมพันธ์ระดับบอตใช้ค่า p แบบ exact permutation บนการเรียงทั้ง $9!$ แบบ การเปรียบเทียบตระกูลใช้การติดป้ายทั้ง $\\binom{9}{4} = 126$ แบบ "
            "และการเปรียบเทียบเอเจนต์แบบจับคู่ใช้ exact McNemar test บนคู่แฝดที่สลับสี"))

    # 4 ---------------------------------------------------------------------
    doc.h(1, S("Results", "ผลการวิเคราะห์"))
    doc.h(2, S("Percolation and spectral decay", "การซึมผ่านและการลดลงของสเปกตรัม"))
    ev_name = {"partition": L("Graph disconnected (λ₂ < 0.01)", "กราฟขาด (λ₂ < 0.01)"),
               "fragmented": L("Largest region < 50% of empty cells", "ส่วนที่ใหญ่ที่สุด < 50% ของช่องว่าง"),
               "separated": L("Armies separated", "แยกกองทัพ")}
    doc.table(pd.DataFrame([{L("event", "เหตุการณ์"): ev_name[k], "p_c": f(r["p_c"]), L("95% CI", "CI 95%"): ci(r["ci_low"], r["ci_high"]),
                             L("turn", "ตา"): f(r["turn_at_p_c"], 1), L("logistic width", "ความกว้าง logistic"): f(r["width"]),
                             L("games reaching", "เกมที่ถึง"): f"{r['games_reaching']:,}", L("median turns left", "มัธยฐานตาที่เหลือ"): f(r["median_turns_left"], 0)}
                            for k, r in thr.items()]),
              L(f"Empirical percolation thresholds, N = {a0['games']:,} games, scenario-bootstrap 95% CI.",
                f"เกณฑ์การซึมผ่านเชิงประจักษ์ N = {a0['games']:,} เกม ช่วงความเชื่อมั่น 95% จาก bootstrap ตามสถานการณ์"))
    nrow = lambda key, name: {L("event", "เหตุการณ์"): name, L("observed p_c", "p_c ที่สังเกต"): f(thr[key]['p_c']),
                              L("null p_c (2 cells/step)", "p_c อ้างอิง (2 ช่อง/ขั้น)"): f(nullm[key]['null_p_c_two_cells'], 2),
                              L("null 95% CI", "CI 95% อ้างอิง"): ci(nullm[key]['null_ci_low'], nullm[key]['null_ci_high'], 2),
                              L("null p_c (1 cell/step)", "p_c อ้างอิง (1 ช่อง/ขั้น)"): f(nullm[key]['null_p_c_one_cell'], 2)}
    t_null = doc.table(pd.DataFrame([nrow("partition", L("Graph disconnected", "กราฟขาด")), nrow("separated", L("Armies separated", "แยกกองทัพ"))]),
                       L(f"Observed thresholds against a random-deletion null model: totems fixed at the scenario squares, fire placed uniformly at random on empty cells, "
                         f"{a6['null_model']['runs_per_scenario']} runs per scenario. The 1-cell and 2-cell null processes are the same random sequence observed at different steps.",
                         f"เกณฑ์ที่สังเกตเทียบกับโมเดลอ้างอิงที่ลบช่องแบบสุ่ม: โทเทมอยู่กับที่ตามสถานการณ์ ไฟวางแบบสุ่มสม่ำเสมอบนช่องว่าง "
                         f"{a6['null_model']['runs_per_scenario']} รอบต่อสถานการณ์ กระบวนการอ้างอิงแบบ 1 ช่องและ 2 ช่องคือลำดับสุ่มเดียวกันที่สังเกตต่างขั้นกัน"))
    doc.p(L(f"At the first disconnection of a game, the smallest empty region has a single cell in {pct(smallest['share_size_1'])} of games and at most three "
            f"cells in {pct(smallest['share_size_le_3'])} (median {smallest['median']:.0f}, maximum {smallest['max']}; {smallest['games']:,} games with a turn before the event). "
            "Strategic play therefore cuts off small pockets deliberately rather than isolating single cells, which is what drives the null model.",
            f"ณ การขาดครั้งแรกของเกม ส่วนว่างที่เล็กที่สุดมีเพียงช่องเดียวใน {pct(smallest['share_size_1'])} ของเกม และมีไม่เกินสามช่องใน "
            f"{pct(smallest['share_size_le_3'])} (มัธยฐาน {smallest['median']:.0f} สูงสุด {smallest['max']} จาก {smallest['games']:,} เกมที่มีอย่างน้อยหนึ่งตาก่อนเหตุการณ์) "
            "การเล่นเชิงกลยุทธ์จึงตั้งใจตัดพื้นที่เล็ก ๆ ออก แทนที่จะเป็นการโดดเดี่ยวช่องเดี่ยวอย่างที่ขับเคลื่อนโมเดลอ้างอิง"))
    doc.p(L(f"Mean $\\lambda_2$ falls from {fd['initial']:.2f} as approximately $\\lambda_2(p) \\approx \\lambda_0 e^{{-kp}}$ with $k = {fd['rate']:.2f}$ "
            f"{ci(*fd['rate_ci'], 2)} and log-scale $R^2 = {fd['r2']:.3f}$ for $p \\le {fd['fit_max_p']:.2f}$. The local decay rate "
            f"$-\\mathrm{{d}}\\log\\lambda_2/\\mathrm{{d}}p$ rises from {fd['local_rate_start']:.1f} to {fd['local_rate_end']:.1f}, so the exponential is an "
            f"approximation that steepens towards the threshold. The median one-turn drop before the first disconnection is {lam['median_drop_pre_partition']:.2f} "
            f"(99th percentile {lam['q99_drop_pre_partition']:.2f}).",
            f"ค่าเฉลี่ยของ $\\lambda_2$ ลดลงจาก {fd['initial']:.2f} ตามประมาณ $\\lambda_2(p) \\approx \\lambda_0 e^{{-kp}}$ โดย $k = {fd['rate']:.2f}$ "
            f"{ci(*fd['rate_ci'], 2)} และ $R^2$ บนสเกลลอการิทึม $= {fd['r2']:.3f}$ สำหรับ $p \\le {fd['fit_max_p']:.2f}$ อัตราการลดลงเฉพาะที่ "
            f"$-\\mathrm{{d}}\\log\\lambda_2/\\mathrm{{d}}p$ เพิ่มจาก {fd['local_rate_start']:.1f} เป็น {fd['local_rate_end']:.1f} ฟังก์ชันชี้กำลังจึงเป็นเพียงค่าประมาณ"
            f"ที่ชันขึ้นเมื่อเข้าใกล้เกณฑ์ มัธยฐานของการลดลงในหนึ่งตาก่อนกราฟขาดครั้งแรกคือ {lam['median_drop_pre_partition']:.2f} "
            f"(เปอร์เซ็นไทล์ที่ 99 เท่ากับ {lam['q99_drop_pre_partition']:.2f})"))
    doc.fig("v1.0/figures/03_percolation_curves.png", L("First-passage curves of the three connectivity events against fire coverage (95% bands).",
                                                         "เส้นโค้งการเกิดครั้งแรกของเหตุการณ์การเชื่อมต่อทั้งสามเทียบกับสัดส่วนไฟ (แถบ 95%)"))
    doc.fig("v1.0/figures/03_fiedler_decay.png", L("Mean Fiedler value against fire coverage, linear and logarithmic scale with the exponential fit.",
                                                    "ค่า Fiedler เฉลี่ยเทียบกับสัดส่วนไฟ บนสเกลเชิงเส้นและลอการิทึม พร้อมเส้นประมาณแบบชี้กำลัง"))

    doc.h(2, S("Three empirical regimes", "สามระยะเชิงประจักษ์"))
    pa, ps = thr['partition']['p_c'], thr['separated']['p_c']
    doc.p(L(f"The two thresholds define three regimes: I for $p < {pa:.3f}$ (turns {TI[0]}–{TI[1]}), II for "
            f"${pa:.3f} \\le p < {ps:.3f}$ (turns {TII[0]}–{TII[1]}) and III for $p \\ge {ps:.3f}$ (turns {TIII[0]}+).",
            f"เกณฑ์ทั้งสองแบ่งเกมเป็นสามระยะ: ระยะ I เมื่อ $p < {pa:.3f}$ (ตา {TI[0]}–{TI[1]}) ระยะ II เมื่อ "
            f"${pa:.3f} \\le p < {ps:.3f}$ (ตา {TII[0]}–{TII[1]}) และระยะ III เมื่อ $p \\ge {ps:.3f}$ (ตา {TIII[0]} ขึ้นไป)"))
    dsel = desc.reset_index()
    doc.table(pd.DataFrame({L("regime", "ระยะ"): dsel.regime + ": " + dsel["name"].map(tl), L("turns", "ตา"): dsel.turns, "p": dsel.p_range,
                            L("positions", "ตำแหน่ง"): dsel.positions.map("{:,}".format),
                            L("games ending", "เกมที่จบ"): dsel.games_ending_here.map("{:,}".format), L("mean λ₂", "λ₂ เฉลี่ย"): dsel.mean_lambda2.map(lambda v: f(v, 3)),
                            L("partitioned", "กราฟขาด"): dsel.share_partitioned.map(pct), L("separated", "แยกกองทัพ"): dsel.share_separated.map(pct),
                            L("mobility/side", "ความคล่องตัว/ฝ่าย"): dsel.mean_mobility_per_side.map(lambda v: f(v, 1)),
                            L("trapped/side", "ติดกับ/ฝ่าย"): dsel.mean_trapped_per_side.map(lambda v: f(v, 2)),
                            L("legal turns", "ตาที่ถูกกติกา"): dsel.mean_legal_actions.map(lambda v: f(v, 0)),
                            L("lead flips/turn", "การพลิกผู้นำ/ตา"): dsel.lead_flips_per_turn.map(lambda v: f(v, 3)),
                            L("leader wins", "ผู้นำชนะ"): dsel.leader_win_rate.map(pct),
                            L("R² range", "ช่วง R²"): [f"{f(a, 2)}–{f(b, 2)}" for a, b in zip(dsel.r2_min, dsel.r2_max)]}),
              L("Descriptive statistics by regime (positions after each turn; leader = side with the larger King margin; R² = per-turn McFadden fits).",
                "สถิติเชิงพรรณนาแยกตามระยะ (ตำแหน่งหลังแต่ละตา ผู้นำ = ฝ่ายที่มีส่วนต่างแบบคิงมากกว่า R² = ค่า McFadden รายตา)"))
    rw = regw[(regw.definition == "population p_c boundaries") & regw.spec.str.startswith("reduced")]
    doc.table(pd.DataFrame({L("regime", "ระยะ"): rw.regime, L("feature", "ตัวแปร"): rw.feature.map(lambda x: f"`{x}`"), "β": rw.beta.map(lambda v: f(v, 3)),
                            L("95% CI", "CI 95%"): [ci(a, b) for a, b in zip(rw.ci_low, rw.ci_high)], "p (Holm)": rw.p_holm.map(pcell),
                            "max VIF": rw.max_vif.map(lambda v: f(v, 2)), "McFadden R²": rw.mcfadden_r2.map(lambda v: f(v, 3)),
                            L("held-out AUC", "AUC นอกตัวอย่าง"): rw.heldout_auc.map(lambda v: f(v, 3)), L("positions", "ตำแหน่ง"): rw.positions.map("{:,}".format)}),
              L("Pooled logit per regime on within-turn standardized features (reduced model without the Queen margin, which is collinear with the King margin "
                "in regime III), scenario-clustered errors, Holm over the 9 tests; AUC from 5-fold cross-validation holding out scenarios.",
                "Logit รวมรายระยะบนตัวแปรที่ปรับมาตรฐานภายในตา (โมเดลลดรูปที่ไม่มีส่วนต่างแบบควีน ซึ่งมีภาวะร่วมเส้นตรงกับส่วนต่างแบบคิงในระยะ III) "
                "ความคลาดเคลื่อนจัดกลุ่มตามสถานการณ์ ปรับ Holm บน 9 การทดสอบ AUC จาก cross-validation 5 ส่วนที่กันสถานการณ์ออก"))
    r3 = regw[(regw.definition == "population p_c boundaries") & regw.spec.str.startswith("full") & (regw.regime == "III")].max_vif.iloc[0]
    rg = regw[(regw.definition != "population p_c boundaries") & regw.spec.str.startswith("reduced")]
    kg = ', '.join(f(rg[(rg.regime == r) & (rg.feature == 'voronoi_king_margin')].beta.iloc[0], 2) for r in ('I', 'II', 'III'))
    doc.p(L(f"With all four features the regime-III model has a maximum VIF of {r3:.0f}, so separate Queen and King weights are not identified there "
            f"(they are in regimes I and II). Defining the regimes by each game's own disconnection and separation turns gives the same ordering: the King margin "
            f"weight is {kg} in regimes I, II, III. "
            f"The sign of `trapped_diff` reverses in regime III; this is a conditional effect given the King margin (trapped totems in the packing phase are "
            f"typically totems that have finished filling their own region) and should not be read causally.",
            f"เมื่อใส่ตัวแปรครบทั้งสี่ โมเดลของระยะ III มี VIF สูงสุด {r3:.0f} จึงระบุน้ำหนักแบบควีนและแบบคิงแยกกันไม่ได้ในระยะนั้น "
            f"(แต่ระบุได้ในระยะ I และ II) การนิยามระยะตามตาที่กราฟขาดและแยกกองทัพของแต่ละเกมเองให้ลำดับเดียวกัน: น้ำหนักส่วนต่างแบบคิงเป็น "
            f"{kg} ในระยะ I, II, III ตามลำดับ เครื่องหมายของ `trapped_diff` กลับด้านในระยะ III ซึ่งเป็นผลแบบมีเงื่อนไขเมื่อกำหนดส่วนต่างแบบคิงแล้ว "
            f"(โทเทมที่ติดกับในช่วงอัดพื้นที่มักเป็นโทเทมที่เติมพื้นที่ของตนเสร็จแล้ว) จึงไม่ควรตีความเชิงเหตุผล"))
    doc.p(L(f"Per-turn fits (Section 3, Definition 11) rise gradually: McFadden $R^2$ is {r2_at(1):.3f} at turn 1, {r2_at(14):.3f} at turn 14, {r2_at(28):.3f} at "
            f"turn 28 and peaks at {a1['peak_r2']:.2f} at turn {a1['peak_turn']} (2-turn average); the fastest rise, {a1['rise_max']:.3f} per turn, is at turn "
            f"{a1['steepest_rise_turn']}, against a median of {a1['rise_median']:.3f}. The build-up is gradual, not a jump.",
            f"การประมาณรายตา (หัวข้อ 3 บทนิยาม 11) เพิ่มขึ้นอย่างค่อยเป็นค่อยไป: McFadden $R^2$ เท่ากับ {r2_at(1):.3f} ที่ตา 1, {r2_at(14):.3f} ที่ตา 14, "
            f"{r2_at(28):.3f} ที่ตา 28 และสูงสุด {a1['peak_r2']:.2f} ที่ตา {a1['peak_turn']} (ค่าเฉลี่ย 2 ตา) การเพิ่มเร็วที่สุด {a1['rise_max']:.3f} ต่อตาเกิดที่ตา "
            f"{a1['steepest_rise_turn']} เทียบกับมัธยฐาน {a1['rise_median']:.3f} การสะสมจึงเป็นแบบค่อยเป็นค่อยไป ไม่ใช่การกระโดด"))
    doc.fig("v1.0/deep_dive/figures/06_regimes.png", L("Left: connectivity, survival and explained deviance against fire coverage, with the regime boundaries. "
                                                      "Right: standardized weights per regime (reduced model, 95% CI).",
                                                      "ซ้าย: การเชื่อมต่อ การอยู่รอด และ deviance ที่อธิบายได้ เทียบกับสัดส่วนไฟ พร้อมเส้นแบ่งระยะ "
                                                      "ขวา: น้ำหนักมาตรฐานรายระยะ (โมเดลลดรูป CI 95%)"))

    doc.h(2, S("Lock-in after the events", "การล็อกผลหลังเหตุการณ์"))
    doc.table(pd.DataFrame([{L("event", "เหตุการณ์"): tl(k), L("leader wins", "ผู้นำชนะ"): pct(r["leader_win_rate"]),
                             L("95% CI", "CI 95%"): f"[{pct(r['ci_low'])}, {pct(r['ci_high'])}]",
                             L("gain vs same turn, no event (pp)", "ส่วนเพิ่มเทียบตาเดียวกันที่ไม่เกิดเหตุการณ์ (pp)"):
                                 f"{100 * r['same_turn_gain']:+.1f} {ci(100 * r['gain_low'], 100 * r['gain_high'], 1)}",
                             L("games where the lead later flips", "เกมที่ผู้นำพลิกภายหลัง"): pct(r["games_flipping_after"])} for k, r in lock.items()]),
              L("Win rate of the side with the larger King margin at the moment of each event.",
                "อัตราชนะของฝ่ายที่มีส่วนต่างแบบคิงมากกว่า ณ ขณะที่เกิดแต่ละเหตุการณ์"))
    bm = pd.DataFrame(a3["by_margin"])
    bmv = bm.dropna(subset=["leader_win_rate"])
    doc.p(L("At separation the leader's win rate grows with the size of the lead: " + "; ".join(
                f"margin {r.abs_margin}: {pct(r.leader_win_rate)} ({r.games:,} games)" for r in bmv.itertuples())
            + ". A one-cell territory lead is far from decisive, consistent with each turn consuming two cells (Section 5, Open problem 3).",
            "ณ การแยกกองทัพ อัตราชนะของผู้นำเพิ่มตามขนาดของส่วนต่าง: " + "; ".join(
                f"ส่วนต่าง {r.abs_margin}: {pct(r.leader_win_rate)} ({r.games:,} เกม)" for r in bmv.itertuples())
            + " การนำพื้นที่หนึ่งช่องยังห่างไกลจากการชี้ขาด สอดคล้องกับที่ทุกตาใช้สองช่อง (หัวข้อ 5 ปัญหาเปิด 3)"))

    doc.h(2, S("Opening geometry, first move and the fairness frontier", "เรขาคณิตของตำแหน่งเริ่มต้น การเดินก่อน และเส้นพรมแดนความยุติธรรม"))
    reg02 = pd.DataFrame(a2["regressions"])
    r02 = reg02[reg02.model.isin(["OLS white score", "Paired logit (decisive twins)"])]
    doc.table(pd.DataFrame({L("model", "โมเดล"): r02.model.map(tl), L("term", "พจน์"): r02.term.map(lambda x: f"`{x}`"),
                            L("coefficient per SD", "สัมประสิทธิ์ต่อ SD"): r02.coef_per_sd.map(lambda v: f(v, 3)),
                            L("95% CI", "CI 95%"): [ci(a, b) for a, b in zip(r02.ci_low, r02.ci_high)], "p": r02.p_value.map(pcell), "p (Holm)": r02.p_holm.map(pcell),
                            "n": r02.n.map(lambda v: f"{int(v):,}")}),
              L("Opening geometry against White's colour-swap-paired score (OLS, HC3 errors, n = 128 scenarios) and against decisive twins (paired logit, "
                "errors clustered by scenario). Differences are White minus Black.",
                "เรขาคณิตเริ่มต้นเทียบกับคะแนนฝ่ายขาวแบบจับคู่สลับสี (OLS ความคลาดเคลื่อน HC3 n = 128 สถานการณ์) และเทียบกับคู่แฝดที่ผลต่างกัน "
                "(paired logit ความคลาดเคลื่อนจัดกลุ่มตามสถานการณ์) ผลต่างคือขาวลบดำ"))
    doc.p(L(f"White wins {pct(a2['white_rate'][0])} [{pct(a2['white_rate'][1])}, {pct(a2['white_rate'][2])}] of games; of {a2['twins']:,} colour-swapped twins, "
            f"{a2['white_both']:,} were won twice by White, {a2['black_both']:,} twice by Black and {a2['split']:,} split. The symmetry-pooled positional map differs "
            f"from scenario-shuffled maps ({pv(a2['heatmap_p_d4'])}, 1,000 permutations); the best starting squares are {', '.join(a2['best_d4']['squares'])} "
            f"({pct(a2['best_d4']['win_rate'])}) and the worst {', '.join(a2['worst_d4']['squares'])} ({pct(a2['worst_d4']['win_rate'])}).",
            f"ฝ่ายขาวชนะ {pct(a2['white_rate'][0])} [{pct(a2['white_rate'][1])}, {pct(a2['white_rate'][2])}] ของเกม จากคู่แฝดสลับสี {a2['twins']:,} คู่ "
            f"ฝ่ายขาวชนะทั้งสองเกม {a2['white_both']:,} คู่ ฝ่ายดำชนะทั้งสองเกม {a2['black_both']:,} คู่ และแบ่งกัน {a2['split']:,} คู่ แผนที่ตำแหน่งที่รวมตามสมมาตร"
            f"ต่างจากแผนที่ที่สลับสถานการณ์แบบสุ่ม ({pv(a2['heatmap_p_d4'])}, 1,000 permutations) ช่องเริ่มต้นที่ดีที่สุดคือ {', '.join(a2['best_d4']['squares'])} "
            f"({pct(a2['best_d4']['win_rate'])}) และแย่ที่สุดคือ {', '.join(a2['worst_d4']['squares'])} ({pct(a2['worst_d4']['win_rate'])})"))
    ff = fair[fair.model.isin(["M0: first move only", "M1: + centroid", "M2: + centroid + hull"])]
    doc.table(pd.DataFrame({L("model", "โมเดล"): ff.model.map(tl), L("term", "พจน์"): ff.term.map(lambda x: f"`{x}`"), "Elo": ff.coef_elo.map(lambda v: f(v, 1)),
                            L("95% CI (Elo)", "CI 95% (Elo)"): [ci(a, b, 1) for a, b in zip(ff.elo_low, ff.elo_high)], "p": ff.p_value.map(pcell)}),
              L("Joint Bradley–Terry and geometry model at game level (9,216 games; agent effects included, not shown), scenario-clustered errors. "
                "Units: Elo per square of ΔC and per square² of ΔH.",
                "โมเดลร่วม Bradley–Terry และเรขาคณิตระดับเกม (9,216 เกม รวมผลของเอเจนต์แต่ไม่แสดง) ความคลาดเคลื่อนจัดกลุ่มตามสถานการณ์ "
                "หน่วย: Elo ต่อ ΔC หนึ่งช่อง และต่อ ΔH หนึ่งช่อง²"))
    doc.table(pd.DataFrame([{L("quantity", "ปริมาณ"): tl(k), L("estimate", "ค่าประมาณ"): f(r.estimate, 2), L("95% CI", "CI 95%"): ci(r.ci_low, r.ci_high, 2),
                             L("in SD of the scenario distribution", "หน่วย SD ของการกระจายสถานการณ์"):
                                 f(r.estimate_in_sd, 2) if not math.isnan(r.estimate_in_sd) else "–"} for k, r in comp.iterrows()]),
              L("Equilibrium compensation: the geometric offset at which White's first move is cancelled (scenario bootstrap, 1,000 draws).",
                "การชดเชยสมดุล: ระยะชดเชยเชิงเรขาคณิตที่หักล้างการเดินก่อนของฝ่ายขาว (bootstrap ตามสถานการณ์ 1,000 รอบ)"))
    p_sym = fair[(fair.model == 'M3: + centroid + hull + symmetry') & (fair.term == 'symmetry_index')].p_value.iloc[0]
    doc.p(L(f"Reading: if White's totems start on average {c_m2.estimate:.2f} squares farther from the centre than Black's (equivalently, Black's "
            f"{c_m2.estimate:.2f} squares closer), White's first move is cancelled; that is {c_m2.estimate_in_sd:.2f} standard deviations of $\\Delta C$ across the 128 "
            f"scenarios. {a6['fairness']['scenarios_white_side']} of the 128 scenarios lie on White's side of the frontier. Adding the symmetry index does not "
            f"improve the model significantly under clustered errors (Wald {pv(p_sym)}), "
            "and its intercept is not interpretable because it is evaluated at a symmetry index of 0, outside the observed range.",
            f"การอ่านค่า: ถ้าโทเทมของฝ่ายขาวเริ่มห่างจากกลางกระดานโดยเฉลี่ยมากกว่าฝ่ายดำ {c_m2.estimate:.2f} ช่อง (หรือฝ่ายดำใกล้กลางกระดานกว่า "
            f"{c_m2.estimate:.2f} ช่อง) ความได้เปรียบจากการเดินก่อนจะถูกหักล้าง ซึ่งเท่ากับ {c_m2.estimate_in_sd:.2f} ส่วนเบี่ยงเบนมาตรฐานของ $\\Delta C$ ใน 128 "
            f"สถานการณ์ มี {a6['fairness']['scenarios_white_side']} จาก 128 สถานการณ์ที่อยู่ฝั่งได้เปรียบของฝ่ายขาว การเพิ่มดัชนีสมมาตรไม่ได้ทำให้โมเดลดีขึ้น"
            f"อย่างมีนัยสำคัญภายใต้ความคลาดเคลื่อนแบบจัดกลุ่ม (Wald {pv(p_sym)}) และจุดตัดแกนของโมเดลนั้นตีความไม่ได้ เพราะประเมินที่ดัชนีสมมาตร 0 "
            "ซึ่งอยู่นอกช่วงข้อมูล"))
    doc.fig("v1.0/deep_dive/figures/06_fairness_frontier.png",
            L("Left: scenarios in the $(\\Delta C, \\Delta H)$ plane coloured by White's paired score, with the fairness "
              "frontier and its bootstrap band. Right: model and observed White win rate against $\\Delta C$, with the compensation point.",
              "ซ้าย: สถานการณ์บนระนาบ $(\\Delta C, \\Delta H)$ ระบายสีตามคะแนนจับคู่ของฝ่ายขาว พร้อมเส้นพรมแดนความยุติธรรมและแถบ bootstrap "
              "ขวา: อัตราชนะของฝ่ายขาวจากโมเดลและจากข้อมูลเทียบกับ $\\Delta C$ พร้อมจุดชดเชย"))
    doc.fig("v1.0/figures/02_positional_heatmap.png", L("First-move-adjusted win rate by starting square, raw and pooled over the eight board symmetries.",
                                                         "อัตราชนะที่ปรับผลการเดินก่อนแล้ว แยกตามช่องเริ่มต้น แบบดิบและแบบรวมตามสมมาตรแปดแบบของกระดาน"))

    doc.h(2, S("Self-trapping and the two search families", "การขังตัวเองและสองตระกูลของการค้นหา"))
    doc.p(L(f"Every turn was replayed on the board before it, and each new trap attributed to the side whose turn created it. Of "
            f"{tot['self_traps']:,} self-inflicted traps, {tot['deadend']:,} ({pct(tot['deadend'] / tot['self_traps'])}) are moves of a totem into a cell "
            f"with no empty neighbour, and {tot['teammate']:,} are a team-mate sealed by the mover's own trail or arrow. Only {tot['premature_self_traps']} "
            f"self-traps occur before the game's first disconnection ({pct(tot['sides_with_premature_self_trap'], 2)} of sides). Self-trapping is thus an "
            f"endgame phenomenon: it begins near $p \\approx 0.40$ and grows through regime III, where moving into a dead end is often the correct way to "
            f"fill one's own region. Opponents inflicted {tot['traps_dealt']:,} traps.",
            f"ทุกตาถูกเล่นซ้ำบนกระดานก่อนหน้า และการติดกับใหม่แต่ละครั้งถูกนับให้ฝ่ายที่เดินในตานั้น จากการขังตัวเอง {tot['self_traps']:,} ครั้ง "
            f"มี {tot['deadend']:,} ครั้ง ({pct(tot['deadend'] / tot['self_traps'])}) ที่เป็นการเดินโทเทมเข้าช่องที่ไม่มีเพื่อนบ้านว่าง และ {tot['teammate']:,} ครั้ง"
            f"เป็นโทเทมฝ่ายเดียวกันที่ถูกรอยไฟหรือลูกศรของผู้เดินปิดล้อม มีเพียง {tot['premature_self_traps']} ครั้งที่เกิดก่อนกราฟขาดครั้งแรก "
            f"({pct(tot['sides_with_premature_self_trap'], 2)} ของฝ่าย) การขังตัวเองจึงเป็นปรากฏการณ์ของท้ายเกม: เริ่มราว $p \\approx 0.40$ และเพิ่มขึ้นตลอดระยะ III "
            f"ซึ่งการเดินเข้าทางตันมักเป็นวิธีที่ถูกต้องในการเติมพื้นที่ของตน คู่แข่งเป็นฝ่ายขังรวม {tot['traps_dealt']:,} ครั้ง"))
    bsel = bots[["family", "elo", "self_traps", "premature_self_traps", "traps_dealt", "early_move_dist", "early_arrow_dist", "mob_share"]].reset_index()
    doc.table(pd.DataFrame({L("agent", "เอเจนต์"): bsel.agent.map(lambda x: f"`{x}`"), L("family", "ตระกูล"): bsel.family.map(tl), "Elo": bsel.elo.map(lambda v: f(v, 0)),
                            L("self-traps/game", "ขังตัวเอง/เกม"): bsel.self_traps.map(lambda v: f(v, 2)),
                            L("before partition", "ก่อนกราฟขาด"): bsel.premature_self_traps.map(lambda v: f(v, 3)),
                            L("traps dealt/game", "ขังคู่แข่ง/เกม"): bsel.traps_dealt.map(lambda v: f(v, 2)),
                            L("move dist. t ≤ 10", "ระยะเดิน t ≤ 10"): bsel.early_move_dist.map(lambda v: f(v, 2)),
                            L("arrow dist. t ≤ 10", "ระยะลูกศร t ≤ 10"): bsel.early_arrow_dist.map(lambda v: f(v, 2)),
                            L("mobility share I–II", "สัดส่วนความคล่องตัว I–II"): bsel.mob_share.map(lambda v: f(v, 3))}),
              L("Per-agent behaviour, averaged over the 2,048 games of each agent (distances are Chebyshev lengths of the Queen slide and of the arrow).",
                "พฤติกรรมรายเอเจนต์ เฉลี่ยจาก 2,048 เกมของแต่ละเอเจนต์ (ระยะคือความยาวแบบ Chebyshev ของการเลื่อนแบบควีนและของลูกศร)"))
    doc.table(pd.DataFrame({"x": corr.x.map(tl), "y": corr.y.map(tl), "Spearman ρ": corr.spearman_rho.map(lambda v: f"{v:+.3f}"),
                            "exact p": corr.p_exact.map(pcell), "p (Holm)": corr.p_holm.map(pcell)}),
              L("Bot-level rank correlations (n = 9 agents, exact permutation p-values, Holm over the 10 pre-specified tests).",
                "สหสัมพันธ์อันดับระดับบอต (n = 9 เอเจนต์ ค่า p แบบ exact permutation ปรับ Holm บน 10 การทดสอบที่กำหนดล่วงหน้า)"))
    hp = '< 0.001' if w_ar.p_holm < 0.001 else '= ' + f(w_ar.p_holm)
    doc.p(L(f"Agents that slide and shoot farther in the first ten turns self-trap more over the whole game (move distance $\\rho = {c_mv.spearman_rho:+.2f}$, "
            f"$p_{{\\mathrm{{Holm}}}} = {c_mv.p_holm:.3f}$; arrow distance $\\rho = {c_ar.spearman_rho:+.2f}$, $p_{{\\mathrm{{Holm}}}} = {c_ar.p_holm:.3f}$). Within agents, "
            f"with agent and opponent fixed effects, one extra square of mean early arrow distance adds {w_ar.slope_per_square:.3f} {ci(w_ar.ci_low, w_ar.ci_high)} "
            f"self-traps per game ($p_{{\\mathrm{{Holm}}}} {hp}$). Early distance does not predict the rare "
            "pre-disconnection self-traps. Because self-traps accumulate in long endgames, part of these associations may run through game length.",
            f"เอเจนต์ที่เลื่อนและยิงไกลกว่าในสิบตาแรกขังตัวเองมากกว่าตลอดเกม (ระยะเดิน $\\rho = {c_mv.spearman_rho:+.2f}$, "
            f"$p_{{\\mathrm{{Holm}}}} = {c_mv.p_holm:.3f}$; ระยะลูกศร $\\rho = {c_ar.spearman_rho:+.2f}$, $p_{{\\mathrm{{Holm}}}} = {c_ar.p_holm:.3f}$) ภายในเอเจนต์เดียวกัน "
            f"เมื่อควบคุมผลคงที่ของเอเจนต์และคู่แข่ง ระยะลูกศรเฉลี่ยช่วงต้นที่เพิ่มหนึ่งช่องเพิ่มการขังตัวเอง {w_ar.slope_per_square:.3f} {ci(w_ar.ci_low, w_ar.ci_high)} "
            f"ครั้งต่อเกม ($p_{{\\mathrm{{Holm}}}} {hp}$) ระยะช่วงต้นไม่ได้ทำนายการขังตัวเองที่หายากก่อนกราฟขาด "
            "และเนื่องจากการขังตัวเองสะสมในท้ายเกมที่ยาว ความสัมพันธ์ส่วนหนึ่งอาจผ่านความยาวเกม"))
    mob_txt = "; ".join(f"{tl(k)}: $\\rho = {r.spearman_rho_with_elo:+.2f}$ ({pv(r.p_exact)})" for k, r in mob.iterrows())
    doc.p(L(f"**Mobility retention does not explain strength in the opening.** The correlation of own mobility share with Elo is {mob_txt}. "
            "The value $\\rho = +0.97$ quoted in the brief does not appear in any output of this pipeline and is not reproduced by any of these definitions. "
            "The correlation grows as the game advances, which is what one expects if late mobility is a consequence of winning rather than its cause.",
            f"**การรักษาความคล่องตัวไม่ได้อธิบายความแข็งแกร่งในช่วงเปิดเกม** สหสัมพันธ์ระหว่างสัดส่วนความคล่องตัวของตนกับ Elo คือ {mob_txt} "
            "ค่า $\\rho = +0.97$ ที่ระบุในโจทย์ไม่ปรากฏในผลลัพธ์ใดของไปป์ไลน์นี้ และไม่มีนิยามใดข้างต้นที่ทำซ้ำได้ "
            "สหสัมพันธ์เพิ่มขึ้นเมื่อเกมดำเนินไป ซึ่งเป็นสิ่งที่คาดได้ถ้าความคล่องตัวช่วงท้ายเป็นผลของการชนะมากกว่าเป็นสาเหตุ"))
    fsel = fam.loc[["Elo", "Win rate", "Self-inflicted traps / game", "Team-mates sealed by own trail/arrow / game", "Traps inflicted on opponent / game",
                    "Own totems next to the trail, turns 1-10", "Opponent liberties removed per move, turns 1-10", "Own mobility share, regimes I-II"]].reset_index()
    doc.table(pd.DataFrame({L("metric", "ตัวชี้วัด"): fsel.metric.map(tl), "MCTS": fsel.mcts_mean.map(lambda v: f(v, 3)),
                            "alpha-beta": fsel.alphabeta_mean.map(lambda v: f(v, 3)), L("difference", "ผลต่าง"): fsel.difference.map(lambda v: f"{v:+.3f}"),
                            "exact p": fsel.p_exact.map(pcell), L("p (Holm, 16 tests)", "p (Holm, 16 การทดสอบ)"): fsel.p_holm.map(pcell)}),
              L("Monte-Carlo vs alpha-beta agents (4 vs 5 agents; exact permutation over the 126 family labellings). Selected rows of the 16 tested metrics.",
                "เอเจนต์ Monte-Carlo เทียบกับ alpha-beta (4 ต่อ 5 เอเจนต์ exact permutation บนการติดป้ายตระกูล 126 แบบ) แสดงบางแถวจาก 16 ตัวชี้วัดที่ทดสอบ"))
    doc.p(L(f"The Monte-Carlo agents are {fam.loc['Elo'].difference:.0f} Elo stronger on average (exact {pv(fam.loc['Elo'].p_exact)}, the smallest two-sided "
            f"p-value attainable with 4 against 5 agents, $2/126$; no metric survives Holm over the 16 tested). Their profile: fewer self-traps, fewer own totems "
            f"next to their own trail, more traps inflicted. The time course (Figure {doc.n_fig + 1}) is the clearest evidence: the families are indistinguishable "
            "before the first threshold and diverge after it, in mobility share and self-traps alike. The Monte-Carlo advantage is therefore an advantage in regimes II–III.",
            f"เอเจนต์ Monte-Carlo แข็งกว่าโดยเฉลี่ย {fam.loc['Elo'].difference:.0f} Elo (exact {pv(fam.loc['Elo'].p_exact)} ซึ่งเป็นค่า p สองทางที่เล็กที่สุด"
            f"ที่เป็นไปได้เมื่อมี 4 ต่อ 5 เอเจนต์ คือ $2/126$ และไม่มีตัวชี้วัดใดผ่าน Holm บน 16 การทดสอบ) ลักษณะเด่น: ขังตัวเองน้อยกว่า "
            f"มีโทเทมติดรอยไฟของตนน้อยกว่า และขังคู่แข่งมากกว่า การเปลี่ยนแปลงตามเวลา (รูปที่ {doc.n_fig + 1}) เป็นหลักฐานที่ชัดที่สุด: สองตระกูลแยกไม่ออก"
            "ก่อนเกณฑ์แรก และแยกจากกันหลังเกณฑ์นั้น ทั้งในสัดส่วนความคล่องตัวและการขังตัวเอง ความได้เปรียบของ Monte-Carlo จึงเป็นความได้เปรียบในระยะ II–III"))
    doc.fig("v1.0/deep_dive/figures/06_family_dynamics.png",
            L("Monte-Carlo vs alpha-beta agents against fire coverage: own mobility share at own move (the zig-zag is the "
              "side-to-move alternation), liberty exchange per move, and self-inflicted traps per move; dotted lines mark the two thresholds.",
              "เอเจนต์ Monte-Carlo เทียบกับ alpha-beta ตามสัดส่วนไฟ: สัดส่วนความคล่องตัวของตนเมื่อถึงตาตน (ลายฟันเลื่อยมาจากการสลับฝ่ายที่เดิน) "
              "การแลกช่องหายใจต่อตา และการขังตัวเองต่อตา เส้นประคือเกณฑ์ทั้งสอง"))
    doc.fig("v1.0/deep_dive/figures/06_self_trapping.png",
            L("Bot-level associations: early move and arrow distance against self-traps, and mobility share against Elo.",
              "ความสัมพันธ์ระดับบอต: ระยะเดินและระยะลูกศรช่วงต้นเทียบกับการขังตัวเอง และสัดส่วนความคล่องตัวเทียบกับ Elo"))

    doc.h(2, S("Agent ratings", "คะแนนของเอเจนต์"))
    doc.table(pd.DataFrame({L("rank", "อันดับ"): lb["rank"], L("agent", "เอเจนต์"): lb.agent.map(lambda x: f"`{x}`"), "Elo": lb.elo.map(lambda v: f(v, 1)),
                            L("95% CI", "CI 95%"): [ci(a, b, 1) for a, b in zip(lb.ci_low, lb.ci_high)], L("win rate", "อัตราชนะ"): lb.win_rate.map(pct),
                            L("rank range (95%)", "ช่วงอันดับ (95%)"): [f"{a}–{b}" for a, b in zip(lb.rank_low, lb.rank_high)]}),
              L(f"Bradley–Terry ratings (scenario bootstrap). First-move term {fm_elo:.1f} Elo {ci(fm_lo, fm_hi, 1)}.",
                f"คะแนน Bradley–Terry (bootstrap ตามสถานการณ์) พจน์ผู้เดินก่อน {fm_elo:.1f} Elo {ci(fm_lo, fm_hi, 1)}"))
    nsig = ", ".join(f"`{t_['agent_a']}`/`{t_['agent_b']}`" for t_ in a4["not_significant"])
    doc.p(L(f"Goodness of fit: deviance {a4['deviance']:.1f} on {a4['dof']} degrees of freedom ({pv(a4['gof_p'])}), so a single rating scale is adequate. "
            f"{a4['significant']} of {a4['tests']} pairs differ under exact McNemar tests with Holm adjustment; unresolved pairs: {nsig}.",
            f"ความเหมาะสมของโมเดล: deviance {a4['deviance']:.1f} ที่ {a4['dof']} องศาเสรี ({pv(a4['gof_p'])}) สเกลคะแนนเดียวจึงเพียงพอ "
            f"{a4['significant']} จาก {a4['tests']} คู่ต่างกันอย่างมีนัยสำคัญด้วย exact McNemar test ที่ปรับ Holm คู่ที่ยังแยกไม่ได้: {nsig}"))

    doc.h(2, S("Pilot comparison with standard Amazons", "การเปรียบเทียบนำร่องกับ Amazons มาตรฐาน"))
    doc.table(pd.DataFrame([{L("landmark", "หมุดหมาย"): tl(k), L("turn ratio AM/TW", "อัตราส่วนตา AM/TW"): f(r["turn_ratio_am_over_tw"], 2),
                             L("ratio 95% CI", "CI 95% ของอัตราส่วน"): ci(r["ratio_low"], r["ratio_high"], 2),
                             L("Δ coverage at event (AM − TW)", "Δ สัดส่วนไฟ ณ เหตุการณ์ (AM − TW)"): f"{r['coverage_diff_am_minus_tw']:+.3f}",
                             L("Δ coverage 95% CI", "CI 95% ของ Δ สัดส่วนไฟ"): ci(r["cov_low"], r["cov_high"])} for k, r in pp5.items()]),
              L("Paired comparison on the 32 shared scenarios (2,304 twin games, joint scenario bootstrap). Pure coverage scaling predicts a turn ratio of 2, "
                "turn scaling a ratio of 1.",
                "การเปรียบเทียบแบบจับคู่บน 32 สถานการณ์ร่วม (2,304 เกมแฝด bootstrap ร่วมตามสถานการณ์) ถ้าปรับตามสัดส่วนไฟล้วนจะได้อัตราส่วนตา 2 "
                "ถ้าปรับตามตาจะได้ 1"))
    fdc = {r["dataset"] + r["window"]: r for r in x5["percolation"]["fiedler"]}
    k_am, k_tw = fdc['Standard Amazons (32)common']['k_per_coverage'], fdc['Tribal Wars (matched 32)common']['k_per_coverage']
    kr, krci = x5['percolation']['k_ratio_common'], ci(*x5['percolation']['k_ratio_ci'], 2)
    wam, wtw = pct(x5['geometry']['white_rate_am']), pct(x5['geometry']['white_rate_tw32'])
    doc.p(L(f"On a common window $p \\le {x5['percolation']['common_window']:.2f}$ the Fiedler decay constant is {k_am:.1f} in Amazons and {k_tw:.1f} in Tribal Wars "
            f"per unit of coverage (ratio {kr:.2f} {krci}; turn scaling would predict 0.5). Agent ratings "
            f"transfer: Spearman $\\rho = {rc5['spearman_rho']:.3f}$ (exact {pv(rc5['spearman_p_exact'])}), Kendall $\\tau = {rc5['kendall_tau']:.3f}$ (exact "
            f"{pv(rc5['kendall_p_exact'])}). The first-move advantage is smaller in Amazons ({wam} vs {wtw} White wins). "
            "Scenario-level comparisons rest on 32 scenarios and have little power; the full report is `comparison/CROSS_GAME_REPORT.md`.",
            f"บนช่วงร่วม $p \\le {x5['percolation']['common_window']:.2f}$ ค่าคงที่การลดลงของ Fiedler คือ {k_am:.1f} ใน Amazons และ {k_tw:.1f} ใน Tribal Wars "
            f"ต่อหน่วยสัดส่วนไฟ (อัตราส่วน {kr:.2f} {krci} ถ้าปรับตามตาจะได้ 0.5) คะแนนเอเจนต์ถ่ายทอดข้ามกติกาได้: "
            f"Spearman $\\rho = {rc5['spearman_rho']:.3f}$ (exact {pv(rc5['spearman_p_exact'])}), Kendall $\\tau = {rc5['kendall_tau']:.3f}$ (exact "
            f"{pv(rc5['kendall_p_exact'])}) ความได้เปรียบของผู้เดินก่อนน้อยกว่าใน Amazons (ฝ่ายขาวชนะ {wam} เทียบกับ {wtw}) "
            "การเปรียบเทียบระดับสถานการณ์อาศัยเพียง 32 สถานการณ์จึงมีอำนาจทดสอบต่ำ รายงานฉบับเต็มอยู่ที่ `comparison/CROSS_GAME_REPORT.md`"))
    doc.fig("comparison/figures/05_percolation_curves.png",
            L("Connectivity events on the turn axis and on the fire-coverage axis, Tribal Wars vs standard Amazons (32 shared scenarios).",
              "เหตุการณ์การเชื่อมต่อบนแกนตาและแกนสัดส่วนไฟ Tribal Wars เทียบกับ Amazons มาตรฐาน (32 สถานการณ์ร่วม)"))

    # 5 ---------------------------------------------------------------------
    pn = nullm["partition"]["null_p_c_two_cells"]
    doc.h(1, S("Open problems and conjectures", "ปัญหาเปิดและข้อความคาดการณ์"))
    doc.p(L("Each item states the question, the empirical anchor, and a suggested line of attack. Items marked as conjectures are claims we believe true; "
            "open problems are questions.",
            "แต่ละข้อระบุคำถาม หลักยึดเชิงประจักษ์ และแนวทางที่เสนอ ข้อที่เป็นข้อความคาดการณ์คือข้อความที่เราเชื่อว่าจริง ส่วนปัญหาเปิดคือคำถาม"))
    sep_null = nullm['separated']['null_p_c_two_cells']
    doc.env("problem", L("Thresholds under dual-cell removal", "เกณฑ์ภายใต้การลบสองช่อง"),
            L(f"Let $p^{{(1)}}_c(n)$ and $p^{{(2)}}_c(n)$ be the first-disconnection and separation thresholds on the $n \\times n$ board with $k$ totems per side. "
              f"Determine their behaviour as $n \\to \\infty$ under (a) uniform random deletion of two cells per step, (b) optimal play. Anchor: random deletion gives "
              f"$p^{{(1)}}_c(10) = {pn:.2f}$. Interior cells contribute little (a cell is isolated once its 8 neighbours burn, and "
              f"$64p^8 = {64 * pn ** 8:.3f}$ at that $p$); corners and edge cells, which need only 3 and 5 burned neighbours, contribute "
              f"$4p^3 + 32p^5 = {4 * pn ** 3 + 32 * pn ** 5:.2f}$ expected isolated cells, and pockets of two or more cells and walls formed by totems make up the rest. "
              f"Since $4(n-2)p^5 \\to \\infty$ for every fixed $p > 0$, $p^{{(1)}}_c(n) \\to 0$ under random deletion: first disconnection is a local, finite-size "
              f"event. Separation is global: {sep_null:.2f} at random against {ps:.3f} in play. "
              f"Prove or refute that $p^{{(2)}}_c(n)$ under random deletion converges to a constant in $(0, 1)$, and bound it via the 8-connected site-percolation "
              f"threshold on the square lattice.",
              f"ให้ $p^{{(1)}}_c(n)$ และ $p^{{(2)}}_c(n)$ เป็นเกณฑ์การขาดครั้งแรกและเกณฑ์การแยกกองทัพบนกระดาน $n \\times n$ ฝ่ายละ $k$ โทเทม "
              f"จงหาพฤติกรรมเมื่อ $n \\to \\infty$ ภายใต้ (a) การลบสองช่องต่อขั้นแบบสุ่มสม่ำเสมอ (b) การเล่นที่เหมาะสมที่สุด หลักยึด: การลบแบบสุ่มให้ "
              f"$p^{{(1)}}_c(10) = {pn:.2f}$ ช่องด้านในมีส่วนน้อย (ช่องหนึ่งถูกโดดเดี่ยวเมื่อเพื่อนบ้านทั้ง 8 ถูกเผา และ $64p^8 = {64 * pn ** 8:.3f}$ ที่ค่า $p$ นั้น) "
              f"ช่องมุมและช่องขอบซึ่งต้องการเพื่อนบ้านถูกเผาเพียง 3 และ 5 ช่อง ให้ค่าคาดหมายของช่องโดดเดี่ยว $4p^3 + 32p^5 = {4 * pn ** 3 + 32 * pn ** 5:.2f}$ "
              f"ส่วนที่เหลือมาจากพื้นที่ขนาดสองช่องขึ้นไปและกำแพงที่โทเทมสร้าง เนื่องจาก $4(n-2)p^5 \\to \\infty$ สำหรับทุก $p > 0$ ที่คงที่ "
              f"จึงได้ $p^{{(1)}}_c(n) \\to 0$ ภายใต้การลบแบบสุ่ม: การขาดครั้งแรกเป็นเหตุการณ์เฉพาะที่ของระบบขนาดจำกัด ส่วนการแยกกองทัพเป็นเหตุการณ์ระดับทั้งระบบ: "
              f"{sep_null:.2f} เมื่อสุ่ม เทียบกับ {ps:.3f} ในการเล่นจริง จงพิสูจน์หรือหักล้างว่า $p^{{(2)}}_c(n)$ ภายใต้การลบแบบสุ่มลู่เข้าสู่ค่าคงที่ใน $(0, 1)$ "
              f"และหาขอบเขตผ่านเกณฑ์ site percolation แบบ 8 ทิศบนแลตทิซสี่เหลี่ยม"))
    doc.env("problem", L("Spectral decay on line-of-sight graphs", "การลดลงของสเปกตรัมบนกราฟเส้นสายตา"),
            L(f"Derive $\\mathbb{{E}}[\\lambda_2(G_Q(E))]$ for $E$ a uniformly random subset of density $1 - p$ of the $n \\times n$ board, and explain the "
              f"near-exponential decay $\\lambda_2 \\approx {fd['initial']:.1f}e^{{-{fd['rate']:.1f}p}}$ with a local rate increasing from {fd['local_rate_start']:.1f} "
              f"to {fd['local_rate_end']:.1f}. Bound the one-turn drop of $\\lambda_2$ when two cells and all lines of sight through them are removed "
              f"(Remark 1); observed maximum {lam['max_drop']:.2f}, 99th percentile before disconnection {lam['q99_drop_pre_partition']:.2f}. The empty-board value "
              f"is $\\lambda_2 = {a6['queen_graph_lambda2_empty_board']:.3f}$.",
              f"จงหา $\\mathbb{{E}}[\\lambda_2(G_Q(E))]$ เมื่อ $E$ เป็นสับเซตสุ่มสม่ำเสมอที่มีความหนาแน่น $1 - p$ บนกระดาน $n \\times n$ และอธิบาย"
              f"การลดลงแบบเกือบชี้กำลัง $\\lambda_2 \\approx {fd['initial']:.1f}e^{{-{fd['rate']:.1f}p}}$ ที่อัตราเฉพาะที่เพิ่มจาก {fd['local_rate_start']:.1f} "
              f"เป็น {fd['local_rate_end']:.1f} จงหาขอบเขตของการลดลงของ $\\lambda_2$ ในหนึ่งตาเมื่อลบสองช่องพร้อมเส้นสายตาทั้งหมดที่ผ่านช่องเหล่านั้น "
              f"(ข้อสังเกต 1) ค่าสูงสุดที่พบคือ {lam['max_drop']:.2f} และเปอร์เซ็นไทล์ที่ 99 ก่อนกราฟขาดคือ {lam['q99_drop_pre_partition']:.2f} "
              f"ค่าบนกระดานว่างคือ $\\lambda_2 = {a6['queen_graph_lambda2_empty_board']:.3f}$"))
    d_race = doc.env("proposition", L("Separated positions are races", "ตำแหน่งที่แยกกองทัพแล้วคือการแข่งนับตา"),
                     L("In a separated position of Tribal Wars, let $f_i$ be the largest number of turns side $i$ can still make if the opponent did not exist. "
                       "Then the side to move wins if and only if its $f$ is strictly larger than the opponent's.",
                       "ในตำแหน่งที่แยกกองทัพแล้วของ Tribal Wars ให้ $f_i$ เป็นจำนวนตามากที่สุดที่ฝ่าย $i$ ยังเดินได้ถ้าไม่มีคู่แข่ง "
                       "แล้วฝ่ายที่ถึงตาเดินชนะก็ต่อเมื่อ $f$ ของตนมากกว่าของคู่แข่งอย่างแท้จริง"),
                     L("After separation no region contains totems of both sides, and by Corollary 1 no region can later merge with another, so neither side can "
                       "affect the other's cells. Each side's best strategy is to maximize its own number of turns. If the side to move has $f_\\sigma \\le f_{\\sigma'}$, "
                       "after $f_\\sigma$ turns each it is to move with no turn left and loses; if $f_\\sigma > f_{\\sigma'}$ the opponent runs out first.",
                       "หลังแยกกองทัพ ไม่มีส่วนใดที่มีโทเทมของทั้งสองฝ่าย และตามบทแทรก 1 ส่วนต่าง ๆ จะไม่รวมกันอีก ไม่มีฝ่ายใดกระทบช่องของอีกฝ่ายได้ "
                       "กลยุทธ์ที่ดีที่สุดของแต่ละฝ่ายคือทำให้จำนวนตาของตนมากที่สุด ถ้าฝ่ายที่ถึงตามี $f_\\sigma \\le f_{\\sigma'}$ หลังเดินฝ่ายละ $f_\\sigma$ ตา "
                       "ฝ่ายนั้นจะถึงตาโดยไม่มีตาเหลือและแพ้ ถ้า $f_\\sigma > f_{\\sigma'}$ คู่แข่งจะหมดตาก่อน"))
    lw1, lw9 = pct(bm.dropna().iloc[0].leader_win_rate), pct(bm.dropna().iloc[-1].leader_win_rate)
    doc.env("problem", L("Defective territory and articulation points", "พื้นที่บกพร่องและจุดเชื่อมต่อ"),
            L(f"For a region $R$ held by one totem, each turn consumes two cells of $R$ (destination and arrow), so $f(R) \\le \\lfloor |R|/2 \\rfloor$, against "
              f"$f(R) \\le |R|$ in Amazons. Define the defect $\\delta(R) = \\lfloor |R|/2 \\rfloor - f(R)$. The burned trail makes the totem's path a self-avoiding "
              f"Queen walk, and cut vertices of $G_Q(R)$ create defects. Characterize $\\delta$ for regions with articulation points; determine the complexity of "
              f"computing $f$ (by analogy with the NP-completeness of Amazons endgame filling, we conjecture it is NP-hard). Anchor: at separation the King-margin "
              f"leader wins only {lw1} with a one-cell lead and {lw9} with nine or more "
              f"(Section 4.3); by Proposition {d_race}, the gap between cell counts and $f$ is exactly what the margin misses.",
              f"สำหรับพื้นที่ $R$ ที่มีโทเทมตัวเดียว ทุกตาใช้สองช่องของ $R$ (จุดหมายและลูกศร) ดังนั้น $f(R) \\le \\lfloor |R|/2 \\rfloor$ เทียบกับ "
              f"$f(R) \\le |R|$ ใน Amazons นิยามความบกพร่อง $\\delta(R) = \\lfloor |R|/2 \\rfloor - f(R)$ รอยไฟทำให้เส้นทางของโทเทมเป็นการเดินแบบควีน"
              f"ที่ไม่ทับรอยเดิม และจุดตัด (cut vertex) ของ $G_Q(R)$ ทำให้เกิดความบกพร่อง จงหาลักษณะของ $\\delta$ สำหรับพื้นที่ที่มีจุดเชื่อมต่อ และหาความซับซ้อน"
              f"ของการคำนวณ $f$ (โดยเทียบกับที่การเติมพื้นที่ท้ายเกมของ Amazons เป็น NP-complete เราคาดว่าเป็น NP-hard) หลักยึด: ณ การแยกกองทัพ "
              f"ผู้นำส่วนต่างแบบคิงชนะเพียง {lw1} เมื่อนำหนึ่งช่อง และ {lw9} เมื่อนำเก้าช่องขึ้นไป (หัวข้อ 4.3) ตามประพจน์ {d_race} "
              f"ช่องว่างระหว่างจำนวนช่องกับ $f$ คือสิ่งที่ส่วนต่างพลาดไปพอดี"))
    doc.env("conjecture", L("First-player advantage", "ความได้เปรียบของผู้เล่นคนแรก"),
            L(f"On the $10 \\times 10$ board with four totems per side, the first player wins under optimal play from every centrally symmetric starting position. "
              f"Anchor: with fixed agents the first move is worth {fm_elo:.1f} Elo {ci(fm_lo, fm_hi, 1)}; it is smaller in Amazons (pilot). A route is exact solution "
              f"of small instances ($6 \\times 6$, two totems per side), where retrograde analysis is feasible.",
              f"บนกระดาน $10 \\times 10$ ฝ่ายละสี่โทเทม ผู้เล่นคนแรกชนะภายใต้การเล่นที่เหมาะสมที่สุดจากทุกตำแหน่งเริ่มต้นที่สมมาตรรอบจุดศูนย์กลาง "
              f"หลักยึด: ด้วยเอเจนต์ที่กำหนด การเดินก่อนมีค่า {fm_elo:.1f} Elo {ci(fm_lo, fm_hi, 1)} และน้อยกว่าใน Amazons (ชุดนำร่อง) แนวทางคือแก้ปัญหาขนาดเล็ก"
              f"อย่างแม่นตรง ($6 \\times 6$ ฝ่ายละสองโทเทม) ซึ่งการวิเคราะห์ย้อนกลับ (retrograde) ทำได้"))
    doc.env("problem", L("Optimal komi and handicap", "komi และแต้มต่อที่เหมาะสมที่สุด"),
            L(f"Find a handicap that makes the game fair: a geometric offset (empirically $\\Delta C^* = {c_m2.estimate:.2f}$ squares {ci(c_m2.ci_low, c_m2.ci_high, 2)}), "
              f"a first turn without the trail fire, an extra Black arrow, or a pie rule. Express the value of one tempo in cells (one turn burns two cells) and compare "
              f"it with the compensation curve $\\gamma + \\beta_C\\,\\Delta C + \\beta_H\\,\\Delta H = 0$, where $\\beta_C$ is {m2.loc['dC'].coef_elo:.1f} Elo per square.",
              f"จงหาแต้มต่อที่ทำให้เกมยุติธรรม: ระยะชดเชยเชิงเรขาคณิต (เชิงประจักษ์ $\\Delta C^* = {c_m2.estimate:.2f}$ ช่อง {ci(c_m2.ci_low, c_m2.ci_high, 2)}) "
              f"ตาแรกที่ไม่ทิ้งรอยไฟ ลูกศรเพิ่มให้ฝ่ายดำ หรือกติกาแบ่งเค้ก (pie rule) จงแสดงค่าของหนึ่งจังหวะ (tempo) ในหน่วยช่อง (หนึ่งตาเผาสองช่อง) และเทียบกับ"
              f"เส้นโค้งชดเชย $\\gamma + \\beta_C\\,\\Delta C + \\beta_H\\,\\Delta H = 0$ โดย $\\beta_C$ เท่ากับ {m2.loc['dC'].coef_elo:.1f} Elo ต่อช่อง"))
    r_cut, r_sep = pp5['Any pocket cut off (λ₂ < 0.01)']['turn_ratio_am_over_tw'], pp5['Armies fully separated']['turn_ratio_am_over_tw']
    doc.env("problem", L("Coverage scaling across rulesets", "การปรับตามสัดส่วนไฟข้ามกติกา"),
            L(f"Explain why connectivity landmarks of Tribal Wars and Amazons align in fire coverage to within about 10% (turn ratios "
              f"{r_cut:.2f} and {r_sep:.2f} instead of 2) "
              f"although totems in Amazons free the cells they leave. Under random deletion with static totems the two processes coincide in $p$ exactly (Table {t_null}); "
              f"the residual differences must come from totem motion and play.",
              f"จงอธิบายว่าเหตุใดหมุดหมายการเชื่อมต่อของ Tribal Wars และ Amazons จึงตรงกันบนแกนสัดส่วนไฟภายในราว 10% (อัตราส่วนตา {r_cut:.2f} และ "
              f"{r_sep:.2f} แทนที่จะเป็น 2) ทั้งที่โทเทมใน Amazons คืนช่องที่เดินออก ภายใต้การลบแบบสุ่มโดยโทเทมอยู่กับที่ กระบวนการทั้งสองตรงกันใน $p$ พอดี "
              f"(ตารางที่ {t_null}) ส่วนต่างที่เหลือจึงต้องมาจากการเคลื่อนที่ของโทเทมและการเล่น"))
    doc.env("problem", L("Combinatorial game structure before separation", "โครงสร้างเกมเชิงการจัดก่อนการแยกกองทัพ"),
            L(f"After separation the game is a sum of integers (Proposition {d_race}). Before separation regions are hot. Compute temperatures of typical regime-II "
              "positions and test whether the Monte-Carlo agents' advantage, which appears only after the first threshold, corresponds to better play of hot "
              "components (temperature theory).",
              f"หลังแยกกองทัพ เกมคือผลรวมของจำนวนเต็ม (ประพจน์ {d_race}) ก่อนแยกกองทัพ พื้นที่ต่าง ๆ ยัง \"ร้อน\" จงคำนวณอุณหภูมิของตำแหน่งทั่วไปในระยะ II "
              "และทดสอบว่าความได้เปรียบของเอเจนต์ Monte-Carlo ซึ่งปรากฏหลังเกณฑ์แรกเท่านั้น สอดคล้องกับการเล่นส่วนประกอบที่ร้อนได้ดีกว่าหรือไม่ (ทฤษฎีอุณหภูมิ)"))
    oma, omb = cx['Tribal Wars']['max_legal_actions_observed'], cx['Standard Amazons']['max_legal_actions_observed']
    doc.env("problem", L("Branching bounds", "ขอบเขตของจำนวนตาเดิน"),
            L(f"Tighten $|A(s)| \\le 4R_Q^2 = {bub}$ (observed maximum {oma} in Tribal Wars, {omb} in Amazons) and determine the maximum of $|A(s)|$ over legal positions; "
              f"by Proposition {d_incl}, $|A_{{\\mathrm{{AM}}}}(s)| - |A_{{\\mathrm{{TW}}}}(s)| \\ge M(s)$.",
              f"จงทำให้ขอบเขต $|A(s)| \\le 4R_Q^2 = {bub}$ แคบลง (ค่าสูงสุดที่พบ {oma} ใน Tribal Wars และ {omb} ใน Amazons) และหาค่าสูงสุดของ $|A(s)|$ "
              f"บนตำแหน่งที่ถูกกติกา ตามประพจน์ {d_incl} $|A_{{\\mathrm{{AM}}}}(s)| - |A_{{\\mathrm{{TW}}}}(s)| \\ge M(s)$"))
    doc.p(L("**Suggested next experiments.** (1) The full 128-scenario Amazons run, to give the scenario-level comparisons enough power. (2) Node-budgeted "
            "replays (`--node-budget`) for bit-exact reproducibility. (3) Exhaustive solution of $6 \\times 6$ instances to test the conjectures against "
            "optimal play. (4) The ablation flags of the benchmark (opening book, liberty rule, enclosure term, move groups) to isolate what produces the "
            "Monte-Carlo advantage after the first threshold.",
            "**การทดลองถัดไปที่เสนอ** (1) รัน Amazons ครบ 128 สถานการณ์ เพื่อให้การเปรียบเทียบระดับสถานการณ์มีอำนาจทดสอบเพียงพอ (2) เล่นซ้ำโดยจำกัดจำนวนโหนด "
            "(`--node-budget`) เพื่อให้ทำซ้ำได้ตรงทุกบิต (3) แก้ปัญหา $6 \\times 6$ อย่างครบถ้วนเพื่อทดสอบข้อความคาดการณ์กับการเล่นที่เหมาะสมที่สุด "
            "(4) ใช้ ablation flag ของ benchmark (opening book, liberty rule, enclosure term, move groups) เพื่อแยกว่าอะไรสร้างความได้เปรียบของ Monte-Carlo หลังเกณฑ์แรก"))

    # 6 ---------------------------------------------------------------------
    doc.h(1, S("Threats to validity", "ข้อจำกัดของความถูกต้อง"))
    doc.ul([
        L("All results describe nine fixed agents under a 3.5 s budget on one machine; they are not properties of optimal play.",
          "ผลทั้งหมดอธิบายเอเจนต์เก้าตัวที่งบเวลา 3.5 วินาทีบนเครื่องเดียว ไม่ใช่สมบัติของการเล่นที่เหมาะสมที่สุด"),
        L("Geometry varies only between scenarios, so geometric effects rest on 128 independent units even though there are 9,216 games.",
          "เรขาคณิตแปรผันเฉพาะระหว่างสถานการณ์ ผลเชิงเรขาคณิตจึงอาศัยหน่วยอิสระ 128 หน่วย แม้จะมี 9,216 เกม"),
        L("Late-game averages are over games still running; R² and lead statistics after about turn 36 describe a shrinking, increasingly close subset.",
          "ค่าเฉลี่ยช่วงท้ายเกมคิดจากเกมที่ยังไม่จบ R² และสถิติผู้นำหลังราวตา 36 จึงอธิบายกลุ่มย่อยที่เล็กลงและสูสีขึ้นเรื่อย ๆ"),
        L("The partition indicator uses the threshold $\\lambda_2 < 0.01$; in this data it coincides with disconnection, but on other boards near-disconnected "
          "connected graphs could fall below it.",
          "ตัวบ่งชี้กราฟขาดใช้เกณฑ์ $\\lambda_2 < 0.01$ ในข้อมูลนี้ตรงกับการขาดจริง แต่บนกระดานอื่น กราฟที่ยังเชื่อมกันแต่เกือบขาดอาจต่ำกว่าเกณฑ์นี้ได้"),
        L("Correlations across agents have n = 9; exact tests are used, but their power is limited and the family contrast has 4 vs 5 units.",
          "สหสัมพันธ์ระหว่างเอเจนต์มี n = 9 แม้ใช้การทดสอบแบบ exact แต่อำนาจทดสอบมีจำกัด และการเปรียบเทียบตระกูลมีเพียง 4 ต่อ 5 หน่วย"),
        L("The Amazons comparison is a 32-scenario pilot.", "การเปรียบเทียบกับ Amazons เป็นชุดนำร่อง 32 สถานการณ์"),
    ])

    # 7 ---------------------------------------------------------------------
    env_ = CFG['environment']
    doc.h(1, S("Reproducibility", "การทำซ้ำได้"))
    doc.ul([
        L(f"Benchmark data: `server/data/benchmark/v1.0-tribal-wars-full/` (produced at git commit `{env_['git_commit'][:7]}`, "
          f"{env_['cpu_model']}, Node {env_['node']}); regenerate with `npm run benchmark -- --full` from `/server` (resumable).",
          f"ข้อมูล benchmark: `server/data/benchmark/v1.0-tribal-wars-full/` (สร้างที่ git commit `{env_['git_commit'][:7]}` "
          f"{env_['cpu_model']}, Node {env_['node']}) สร้างใหม่ด้วย `npm run benchmark -- --full` จาก `/server` (ทำต่อจากจุดค้างได้)"),
        L("Analysis: `analysis/.venv/bin/python analysis/run_all.py --version v1.0`, then `analysis/05_cross_game_comparison.py`, "
          "`analysis/06_deep_tribal_wars.py`, `analysis/07_mathematical_report.py` (this document) and `analysis/08_build_pdfs.py` (PDF editions).",
          "การวิเคราะห์: `analysis/.venv/bin/python analysis/run_all.py --version v1.0` ตามด้วย `analysis/05_cross_game_comparison.py` "
          "`analysis/06_deep_tribal_wars.py` `analysis/07_mathematical_report.py` (เอกสารนี้) และ `analysis/08_build_pdfs.py` (ฉบับ PDF)"),
        L(f"Seeds: scenario master seed {CFG['master_seed']}; analysis bootstrap seed 20261216.",
          f"Seed: master seed ของสถานการณ์ {CFG['master_seed']} และ seed ของ bootstrap ในการวิเคราะห์ 20261216"),
        L("Outputs: `analysis/output/v1.0/` (00–04), `analysis/output/v1.0/deep_dive/` (06), `analysis/output/comparison/` (05). Every table exists as CSV "
          "at full precision and as LaTeX.",
          "ผลลัพธ์: `analysis/output/v1.0/` (00–04) `analysis/output/v1.0/deep_dive/` (06) `analysis/output/comparison/` (05) ทุกตารางมีทั้งไฟล์ CSV "
          "ความละเอียดเต็มและไฟล์ LaTeX"),
    ])
    doc.h(1, S("References", "เอกสารอ้างอิง"))
    doc.p(L("Bibliographic details are given from memory and should be checked before submission.",
            "รายละเอียดบรรณานุกรมเขียนจากความจำ ควรตรวจสอบก่อนส่งตีพิมพ์"))
    doc.ul([
        "R. A. Bradley and M. E. Terry, Rank analysis of incomplete block designs I, Biometrika 39 (1952).",
        "M. Fiedler, Algebraic connectivity of graphs, Czechoslovak Mathematical Journal 23 (1973).",
        "S. Holm, A simple sequentially rejective multiple test procedure, Scandinavian Journal of Statistics 6 (1979).",
        "D. McFadden, Conditional logit analysis of qualitative choice behavior, in Frontiers in Econometrics (1974).",
        "E. R. Berlekamp, J. H. Conway and R. K. Guy, Winning Ways for your Mathematical Plays.",
        "M. Buro, Simple Amazons endgames and their connection to Hamilton circuits in cubic subgrid graphs, Computers and Games (2000).",
        "R. A. Hearn, Amazons is PSPACE-complete (2005).",
    ])
    doc.h(1, S("Appendix: file inventory", "ภาคผนวก: รายการไฟล์"))
    doc.ul([
        L("`v1.0/tables/00_audit` … `04_paired_tests`: audit, per-turn fits and weights, geometry regressions and square win rates, thresholds and lock-in, "
          "leaderboard, head-to-head and paired tests.",
          "`v1.0/tables/00_audit` … `04_paired_tests`: การตรวจสอบ การประมาณและน้ำหนักรายตา การถดถอยเชิงเรขาคณิตและอัตราชนะรายช่อง เกณฑ์และการล็อกผล "
          "ตารางอันดับ ผลการพบกันและการทดสอบแบบจับคู่"),
        L("`v1.0/deep_dive/tables/06_*`: trap events by turn, bot behaviour, bot correlations, within-agent models, family contrast, mobility by regime, "
          "first-move models, compensation, regime descriptives and weights, complexity, null percolation.",
          "`v1.0/deep_dive/tables/06_*`: เหตุการณ์ติดกับรายตา พฤติกรรมบอต สหสัมพันธ์ระดับบอต โมเดลภายในเอเจนต์ การเปรียบเทียบตระกูล ความคล่องตัวรายระยะ "
          "โมเดลผู้เดินก่อน การชดเชย สถิติและน้ำหนักรายระยะ ความซับซ้อน และการซึมผ่านแบบอ้างอิง"),
        L("`comparison/tables/05_*`: cross-ruleset thresholds, paired differences, Fiedler decay, phase landmarks and alignment, geometry, Elo and rank correlations.",
          "`comparison/tables/05_*`: เกณฑ์ข้ามกติกา ผลต่างแบบจับคู่ การลดลงของ Fiedler หมุดหมายและการเทียบแนวของเฟส เรขาคณิต Elo และสหสัมพันธ์อันดับ"),
        L("Machine-readable results: `v1.0/results/*.json`, `v1.0/deep_dive/results/06_deep_dive.json`, `comparison/results/05_cross_game.json`.",
          "ผลลัพธ์ที่เครื่องอ่านได้: `v1.0/results/*.json` `v1.0/deep_dive/results/06_deep_dive.json` `comparison/results/05_cross_game.json`"),
    ])
    return doc, TITLE, SUB, ABSTRACT


doc_en, *head_en = build("en")
doc_th, *head_th = build("th")
assert (doc_en.n_table, doc_en.n_fig, doc_en.count) == (doc_th.n_table, doc_th.n_fig, doc_th.count), "EN and TH editions are out of step"
md, md_th = render_md(doc_en, *head_en), render_md(doc_th, *head_th, lang="th")
tex = render_tex(doc_en, *head_en)
(OUT / "TRIBAL_WARS_MATHEMATICAL_REPORT.md").write_text(md)
(OUT / "TRIBAL_WARS_MATHEMATICAL_REPORT_TH.md").write_text(md_th)
(OUT / "TRIBAL_WARS_MATHEMATICAL_REPORT.tex").write_text(tex)
print(f"wrote TRIBAL_WARS_MATHEMATICAL_REPORT.md ({len(md.splitlines())} lines), _TH.md ({len(md_th.splitlines())} lines) and .tex "
      f"({len(tex.splitlines())} lines) in {OUT}; {doc_en.n_table} tables, {doc_en.n_fig} figures, {sum(doc_en.count.values())} numbered statements")
