"""Builds the English and Thai PDF editions of the mathematical report.

Reads analysis/output/TRIBAL_WARS_MATHEMATICAL_REPORT.md and _TH.md (written by 07_mathematical_report.py), turns them into
styled HTML (math typeset with KaTeX, figures and tables kept whole on a page) and prints them to A4 PDF with headless
Chrome through Playwright:

    analysis/output/TRIBAL_WARS_MATHEMATICAL_REPORT_EN.pdf
    analysis/output/TRIBAL_WARS_MATHEMATICAL_REPORT_TH.pdf

The build fails if any formula does not typeset, any figure does not load, or raw TeX survives into the PDF text.
With --preview, every page is also rasterized to analysis/output/_build/preview_<lang>/ (plus contact sheets) for a
visual check.

Usage:   analysis/.venv/bin/python analysis/08_build_pdfs.py [--preview] [--only en|th]
Needs:   playwright, markdown, pypdfium2 (analysis/requirements.txt) and Google Chrome, or Playwright's own Chromium
         (analysis/.venv/bin/playwright install chromium). KaTeX and the web fonts are fetched from jsDelivr / Google Fonts,
         so the build needs network access.
"""
from __future__ import annotations

import argparse
import html
import re
import sys
import time
from pathlib import Path

import markdown
import pypdfium2 as pdfium
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parent / "output"
BUILD = OUT / "_build"
KATEX = "https://cdn.jsdelivr.net/npm/katex@0.16.11/dist"

EDITIONS = {
    "en": {
        "src": OUT / "TRIBAL_WARS_MATHEMATICAL_REPORT.md", "pdf": OUT / "TRIBAL_WARS_MATHEMATICAL_REPORT_EN.pdf",
        "header": "Tribal Wars &middot; Technical report and research dossier", "edition": "English edition",
        "page": "Page", "of": "of", "contents": "Contents", "date": "18 December 2026",
        "kinds": {"Definition": "definition", "Proposition": "proposition", "Lemma": "lemma", "Corollary": "corollary",
                  "Remark": "remark", "Conjecture": "conjecture", "Open problem": "problem"},
        "proof": "Proof", "table": "Table", "figure": "Figure", "abstract": "Abstract",
    },
    "th": {
        "src": OUT / "TRIBAL_WARS_MATHEMATICAL_REPORT_TH.md", "pdf": OUT / "TRIBAL_WARS_MATHEMATICAL_REPORT_TH.pdf",
        "header": "Tribal Wars &middot; รายงานทางเทคนิคและแฟ้มข้อมูลวิจัย", "edition": "ฉบับภาษาไทย",
        "page": "หน้า", "of": "จาก", "contents": "สารบัญ", "date": "18 ธันวาคม 2569 (ค.ศ. 2026)",
        "kinds": {"บทนิยาม": "definition", "ประพจน์": "proposition", "บทตั้ง": "lemma", "บทแทรก": "corollary",
                  "ข้อสังเกต": "remark", "ข้อความคาดการณ์": "conjecture", "ปัญหาเปิด": "problem"},
        "proof": "พิสูจน์", "table": "ตารางที่", "figure": "รูปที่", "abstract": "บทคัดย่อ",
    },
}

FONTS = ("https://fonts.googleapis.com/css2?family=Source+Serif+4:ital,opsz,wght@0,8..60,400;0,8..60,600;0,8..60,700;1,8..60,400"
         "&family=Sarabun:ital,wght@0,300;0,400;0,600;0,700;1,400&family=JetBrains+Mono:wght@400&display=block")

CSS = r"""
@page { size: A4; }
:root { --ink: #1d1d1f; --muted: #5b5b60; --rule: #c9c9cf; --soft: #f5f5f7; --accent: #8a2b1f; }
html { font-size: 10.4pt; }
body { margin: 0; color: var(--ink); font-family: 'Source Serif 4', 'Charter', Georgia, serif; line-height: 1.45;
       text-rendering: optimizeLegibility; font-kerning: normal; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
html[lang="th"] { font-size: 11.6pt; }
html[lang="th"] body { font-family: 'Sarabun', 'Thonburi', sans-serif; line-height: 1.62; }
p, li { text-align: justify; hyphens: auto; orphans: 3; widows: 3; }
li:has(code) { text-align: left; }
.nobr { white-space: nowrap; }
html[lang="th"] p, html[lang="th"] li { text-align: left; }
.title-block { text-align: center; margin: 4mm 0 6mm; padding-bottom: 5mm; border-bottom: 1.5px solid var(--ink); }
.title-block h1 { font-size: 20pt; line-height: 1.2; margin: 0 0 3mm; font-weight: 700; letter-spacing: -0.01em; }
.title-block .subtitle { color: var(--muted); font-style: italic; margin: 0 0 2mm; text-align: center; }
html[lang="th"] .title-block .subtitle { font-style: normal; }
.title-block .meta { font-size: 9pt; color: var(--muted); text-align: center; margin: 0; letter-spacing: 0.02em; }
.abstract { margin: 0 6mm 6mm; font-size: 0.95em; }
.abstract p { margin: 0; }
.toc { margin: 0 6mm 4mm; padding: 3mm 5mm; background: var(--soft); border-radius: 2px; break-inside: avoid; font-size: 0.92em; }
.toc h2 { font-size: 1em; margin: 0 0 1.5mm; border: 0; padding: 0; }
.toc ol { list-style: none; margin: 0; padding: 0; columns: 2; column-gap: 8mm; }
.toc li { text-align: left; margin: 0.4mm 0; break-inside: avoid; }
.toc li.l3 { padding-left: 5mm; color: var(--muted); }
.toc a { color: inherit; text-decoration: none; }
h2 { font-size: 14pt; margin: 8mm 0 3mm; padding-bottom: 1mm; border-bottom: 0.6px solid var(--rule); break-after: avoid; }
h3 { font-size: 11.5pt; margin: 6mm 0 2mm; break-after: avoid; }
h2 + *, h3 + * { break-before: avoid; }
p { margin: 0 0 2.6mm; }
ul, ol { margin: 0 0 3mm; padding-left: 6mm; }
li { margin-bottom: 1.2mm; }
code { hyphens: none; -webkit-hyphens: none; font-family: 'JetBrains Mono', Menlo, monospace; font-size: 0.82em; background: var(--soft); padding: 0.1em 0.3em; border-radius: 2px;
       word-break: break-word; }
strong { font-weight: 650; }
.thm { margin: 3.5mm 0; padding: 2.6mm 4mm; border-left: 2.4px solid var(--ink); background: #fafafa; break-inside: avoid; }
.thm p { margin: 0 0 1.5mm; }
.thm p:last-child { margin-bottom: 0; }
.thm.definition { border-left-color: #3a5a8c; }
.thm.proposition, .thm.lemma, .thm.corollary { border-left-color: var(--ink); }
.thm.remark { border-left-color: #8d8d93; background: #fcfcfc; }
.thm.conjecture, .thm.problem { border-left-color: var(--accent); background: #fdf8f6; }
.thm > p:first-child > strong:first-child { font-variant: small-caps; letter-spacing: 0.02em; }
html[lang="th"] .thm > p:first-child > strong:first-child { font-variant: normal; }
.thm .proof-line { margin-top: 1.8mm; }
.thm .proof-line em:first-child { font-style: italic; font-weight: 600; }
.qed { float: right; }
.katex { font-size: 1.04em; }
.katex-display { margin: 3mm 0; overflow: hidden; }
.eq { break-inside: avoid; }
figure { margin: 4mm 0 5mm; break-inside: avoid; page-break-inside: avoid; }
figure.fig img { display: block; max-width: 100%; max-height: 118mm; margin: 0 auto; }
figcaption { font-size: 0.86em; color: var(--muted); margin-top: 1.6mm; line-height: 1.38; text-align: left; }
figure.tbl figcaption { margin: 0 0 1.6mm; }
figcaption b { color: var(--ink); font-weight: 650; }
table { border-collapse: collapse; width: 100%; font-size: 0.78em; font-variant-numeric: tabular-nums lining-nums; line-height: 1.28; }
thead th { border-top: 1.2px solid var(--ink); border-bottom: 0.7px solid var(--ink); font-weight: 600; text-align: left; vertical-align: bottom;
           padding: 1.2mm 1.6mm; }
tbody td { padding: 0.9mm 1.6mm; border-bottom: 0.4px solid #e2e2e6; vertical-align: top; }
tbody tr:last-child td { border-bottom: 1.2px solid var(--ink); }
tbody tr:nth-child(even) td { background: #fbfbfc; }
table code { background: none; padding: 0; font-size: 0.92em; }
table.wide { font-size: 0.66em; }
table.wide thead th, table.wide tbody td { padding-left: 1mm; padding-right: 1mm; }
html[lang="th"] table { font-size: 0.74em; }
html[lang="th"] table.wide { font-size: 0.62em; }
"""

HEADER = """<div style="width:100%;font-size:7.5px;color:#6e6e73;padding:0 18mm;display:flex;justify-content:space-between;
  font-family:{font};"><span>{header}</span><span>{edition}</span></div>"""
FOOTER = """<div style="width:100%;font-size:7.5px;color:#6e6e73;padding:0 18mm;text-align:center;font-family:{font};">
  {page} <span class="pageNumber"></span> {of} <span class="totalPages"></span></div>"""

MATH_BLOCK = re.compile(r"^\$\$\n(.+?)\n\$\$$", re.S | re.M)
MATH_INLINE = re.compile(r"\$([^$\n]+?)\$")
TOKEN = "\u2063M{}\u2063"  # invisible separator: never produced by the Markdown sources


def md_to_html(text: str, ed: dict) -> tuple[str, int]:
    """Markdown -> HTML body. Math is lifted out before Markdown sees it (so _ ^ * \\ survive) and put back as spans for KaTeX."""
    maths: list[tuple[str, bool]] = []

    def stash(m, display):
        maths.append((m.group(1), display))
        return TOKEN.format(len(maths) - 1)

    text = MATH_BLOCK.sub(lambda m: stash(m, True), text)
    text = MATH_INLINE.sub(lambda m: stash(m, False), text)
    if "$" in text:
        raise SystemExit(f"unbalanced $ in {ed['src'].name}: " + text[max(0, text.index('$') - 60): text.index('$') + 60])
    body = markdown.markdown(text, extensions=["tables"], output_format="html")

    def unstash(m):
        tex, display = maths[int(m.group(1))]
        tag = "div" if display else "span"
        return f'<{tag} class="math{" eq" if display else ""}" data-display="{int(display)}">{html.escape(tex)}</{tag}>'

    body = re.sub("\u2063M(\\d+)\u2063", unstash, body)
    # keep an inline formula on the same line as an opening bracket before it and punctuation after it
    body = re.sub(r'([(\[]?)(<span class="math"[^>]*>[^<]*</span>)([.,;:)\]]+)', r'<span class="nobr">\1\2\3</span>', body)
    body = re.sub(r"<p>(<div class=\"math eq\".*?</div>)</p>", r"\1", body, flags=re.S)

    # title block: h1, italic subtitle, abstract
    m = re.match(r"\s*<h1>(.*?)</h1>\s*<p><em>(.*?)</em></p>\s*<p><strong>[^<]*</strong>(.*?)</p>", body, re.S)
    if not m:
        raise SystemExit("unexpected report head (title / subtitle / abstract)")
    title, subtitle, abstract = m.groups()
    rest = body[m.end():]

    # figures: image paragraph + italic caption paragraph
    def fig(mm):
        cap = mm.group(3)
        cap = re.sub(rf"^({re.escape(ed['figure'])} \d+\.)", r"<b>\1</b>", cap)
        return f'<figure class="fig"><img src="{mm.group(2)}" alt="{mm.group(1)}"><figcaption>{cap}</figcaption></figure>'

    rest, n_fig = re.subn(r'<p><img alt="([^"]*)" src="([^"]+)" ?/?></p>\s*<p><em>(.*?)</em></p>', fig, rest, flags=re.S)

    # tables: bold "Table n." caption paragraph + table
    def tbl(mm):
        cols = mm.group(3).count("<th")
        wide = ' class="wide"' if cols > 7 else ""
        return (f'<figure class="tbl"><figcaption><b>{mm.group(1)}</b>{mm.group(2)}</figcaption>'
                f'<table{wide}>{mm.group(3)}</table></figure>')

    rest, n_tbl = re.subn(rf"<p><strong>({re.escape(ed['table'])} \d+\.)</strong>(.*?)</p>\s*<table>(.*?)</table>", tbl, rest, flags=re.S)

    # theorem-like blocks (a proof blockquote directly after its statement is folded into the same box)
    kinds = "|".join(re.escape(k) for k in sorted(ed["kinds"], key=len, reverse=True))

    n_thm = 0

    def thm(mm):
        # Markdown merges consecutive "> ..." paragraphs into one blockquote: split it again at every theorem label,
        # so each statement (with the proof that follows it) gets its own box.
        nonlocal n_thm
        parts = re.split(rf"(?=<p><strong>(?:{kinds}) \d+)", mm.group(1).strip())
        if parts[0].strip():
            raise SystemExit(f"blockquote without a theorem label: {parts[0][:120]}")
        boxes = []
        for part in parts[1:]:
            k = re.match(rf"<p><strong>({kinds}) \d+", part).group(1)
            part = re.sub(rf"<p><em>{re.escape(ed['proof'])}\.</em>(.*?)\s*∎</p>",
                          rf'<p class="proof-line"><em>{ed["proof"]}.</em>\1 <span class="qed">∎</span></p>', part, flags=re.S)
            boxes.append(f'<div class="thm {ed["kinds"][k]}">{part}</div>')
        n_thm += len(boxes)
        return "".join(boxes)

    rest = re.sub(r"<blockquote>(.*?)</blockquote>", thm, rest, flags=re.S)

    # numbered heading anchors + table of contents
    toc = []

    def anchor(mm):
        lvl, text = mm.group(1), mm.group(2)
        hid = f"s{len(toc) + 1}"
        toc.append((lvl, hid, re.sub(r"<[^>]+>", "", text)))
        return f'<h{lvl} id="{hid}">{text}</h{lvl}>'

    rest = re.sub(r"<h([23])>(.*?)</h\1>", anchor, rest)
    toc_html = "".join(f'<li class="l{lvl}"><a href="#{hid}">{t}</a></li>' for lvl, hid, t in toc)
    head = (f'<header class="title-block"><h1>{title}</h1><p class="subtitle">{subtitle}</p><p class="meta">{ed["date"]}</p></header>'
            f'<section class="abstract"><p><strong>{ed["abstract"]}.</strong>{abstract}</p></section>'
            f'<nav class="toc"><h2>{ed["contents"]}</h2><ol>{toc_html}</ol></nav>')
    stats = {"figures": n_fig, "tables": n_tbl, "theorems": n_thm, "math": len(maths)}
    return head + rest, stats


def page_html(lang: str, body: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="{lang}"><head><meta charset="utf-8">
<base href="{OUT.as_uri()}/">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="{FONTS}">
<link rel="stylesheet" href="{KATEX}/katex.min.css">
<script src="{KATEX}/katex.min.js"></script>
<style>{CSS}</style></head>
<body>{body}</body></html>"""


RENDER_JS = """() => {
  const errors = [];
  for (const el of document.querySelectorAll('.math')) {
    const tex = el.textContent;
    try { katex.render(tex, el, {displayMode: el.dataset.display === '1', throwOnError: true, strict: 'error', output: 'html'}); }
    catch (e) { errors.push(tex + '  ->  ' + e.message); el.classList.add('math-error'); }
  }
  return errors;
}"""

CHECK_JS = """async () => {
  await document.fonts.ready;
  await Promise.all([...document.images].map(i => i.complete ? null : new Promise(r => { i.onload = i.onerror = r; })));
  const broken = [...document.images].filter(i => !i.naturalWidth).map(i => i.getAttribute('src'));
  const fonts = [...document.fonts].filter(f => f.status === 'loaded').map(f => f.family.replace(/"/g, ''));
  return {broken, fonts: [...new Set(fonts)], katex: document.querySelectorAll('.katex').length};
}"""


def launch(p):
    try:
        return p.chromium.launch(channel="chrome")
    except PlaywrightError:
        try:
            return p.chromium.launch()
        except PlaywrightError as e:
            raise SystemExit("no browser for Playwright: install Google Chrome or run analysis/.venv/bin/playwright install chromium\n" + str(e))


def verify_pdf(path: Path, lang: str, preview: bool) -> dict:
    pdf = pdfium.PdfDocument(str(path))
    text = "".join(pdf[i].get_textpage().get_text_range() for i in range(len(pdf)))
    leftovers = [tok for tok in ("$", "\\frac", "\\mathcal", "\\lambda", "\\Delta", "\u2063", "katex-error") if tok in text]
    if leftovers:
        raise SystemExit(f"{path.name}: raw TeX or placeholders in the PDF text: {leftovers}")
    thai = sum("\u0e00" <= c <= "\u0e7f" for c in text)
    if lang == "th" and thai < 20000:
        raise SystemExit(f"{path.name}: only {thai} Thai characters extracted; Thai text did not render")
    out = {"pages": len(pdf), "thai_chars": thai}
    if preview:
        from PIL import Image
        pdir = BUILD / f"preview_{lang}"
        pdir.mkdir(parents=True, exist_ok=True)
        for old in pdir.glob("*.png"):
            old.unlink()
        pages = []
        for i in range(len(pdf)):
            img = pdf[i].render(scale=110 / 72).to_pil()
            img.save(pdir / f"page-{i + 1:02d}.png")
            pages.append(img)
        w, h = pages[0].size
        for s in range(0, len(pages), 6):  # contact sheets: 3 x 2 pages
            sheet = Image.new("RGB", (3 * w // 2 + 40, 2 * h // 2 + 30), "#9a9aa0")
            for j, img in enumerate(pages[s:s + 6]):
                sheet.paste(img.resize((w // 2, h // 2)), (10 + (j % 3) * (w // 2 + 10), 10 + (j // 3) * (h // 2 + 10)))
            sheet.save(pdir / f"sheet-{s // 6 + 1}.png")
        out["preview"] = str(pdir)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--preview", action="store_true", help="rasterize every page to output/_build/preview_<lang>/")
    ap.add_argument("--only", choices=sorted(EDITIONS), help="build one edition")
    args = ap.parse_args()
    BUILD.mkdir(parents=True, exist_ok=True)
    langs = [args.only] if args.only else list(EDITIONS)
    for lang in langs:
        if not EDITIONS[lang]["src"].exists():
            raise SystemExit(f"missing {EDITIONS[lang]['src']}: run analysis/07_mathematical_report.py first")
    t0 = time.time()
    with sync_playwright() as p:
        browser = launch(p)
        for lang in langs:
            ed = EDITIONS[lang]
            body, stats = md_to_html(ed["src"].read_text(), ed)
            src = BUILD / f"report_{lang}.html"
            src.write_text(page_html(lang, body))
            page = browser.new_page()
            page.goto(src.as_uri(), wait_until="networkidle", timeout=120_000)
            if not page.evaluate("typeof katex !== 'undefined'"):
                raise SystemExit("KaTeX did not load (network access to cdn.jsdelivr.net is needed)")
            errors = page.evaluate(RENDER_JS)
            if errors:
                raise SystemExit(f"{lang}: {len(errors)} formula(s) failed to typeset:\n  " + "\n  ".join(errors))
            chk = page.evaluate(CHECK_JS)
            if chk["broken"]:
                raise SystemExit(f"{lang}: images failed to load: {chk['broken']}")
            if chk["katex"] != stats["math"]:
                raise SystemExit(f"{lang}: {stats['math']} formulas in the source but {chk['katex']} typeset")
            want = "Sarabun" if lang == "th" else "Source Serif 4"
            if want not in chk["fonts"]:
                raise SystemExit(f"{lang}: web font {want!r} did not load (loaded: {chk['fonts']})")
            font = "Sarabun, Thonburi, sans-serif" if lang == "th" else "'Source Serif 4', Georgia, serif"
            page.pdf(path=str(ed["pdf"]), format="A4", print_background=True, display_header_footer=True,
                     header_template=HEADER.format(font=font, header=ed["header"], edition=ed["edition"]),
                     footer_template=FOOTER.format(font=font, page=ed["page"], of=ed["of"]),
                     margin={"top": "18mm", "bottom": "17mm", "left": "18mm", "right": "18mm"})
            page.close()
            v = verify_pdf(ed["pdf"], lang, args.preview)
            print(f"[{time.time() - t0:5.1f} s] {ed['pdf'].name}: {v['pages']} pages, {stats['math']} formulas, {stats['tables']} tables, "
                  f"{stats['figures']} figures, {stats['theorems']} theorem boxes, fonts {', '.join(sorted(chk['fonts']))}"
                  + (f"; preview in {v['preview']}" if "preview" in v else ""))
        browser.close()


if __name__ == "__main__":
    sys.exit(main())
