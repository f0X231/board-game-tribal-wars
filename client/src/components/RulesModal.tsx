"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import type { PlayerId } from "@shared/gameEngine";
import { TRIBES } from "@/lib/tribes";
import { FireToken, Totem } from "./art";

export type RulesLang = "th" | "en";

const LANG_KEY = "tribal-wars:rules-lang";

function readLang(): RulesLang {
  try {
    return window.localStorage.getItem(LANG_KEY) === "en" ? "en" : "th";
  } catch {
    return "th";
  }
}

function saveLang(lang: RulesLang): void {
  try {
    window.localStorage.setItem(LANG_KEY, lang);
  } catch {
    // Private mode / storage disabled: the choice just isn't remembered.
  }
}

/* ---------------------------------------------------------------------------
   Diagrams
   ------------------------------------------------------------------------- */

type MiniCell = "." | "F" | PlayerId | "from" | "to" | "arrow" | "path" | "shot";

/** Small carved board used to illustrate a rule (one token per cell). */
function MiniBoard({ rows, label }: { rows: MiniCell[][]; label: string }) {
  const n = rows.length;
  return (
    <div role="img" aria-label={label} className="stone-frame mx-auto w-full max-w-[200px] rounded-lg p-2">
      <div
        className="grid aspect-square overflow-hidden rounded-sm"
        style={{ gridTemplateColumns: `repeat(${n}, minmax(0, 1fr))`, gridTemplateRows: `repeat(${n}, minmax(0, 1fr))` }}
      >
        {rows.flatMap((row, r) =>
          row.map((cell, c) => (
            <div key={`${r}-${c}`} className={`tile flex items-center justify-center ${(r + c) % 2 === 0 ? "tile-ochre" : "tile-obsidian"}`}>
              {cell === "F" || cell === "from" ? (
                <FireToken className={`h-[86%] w-[86%] ${cell === "from" ? "rounded-full ring-2 ring-orange-400" : ""}`} />
              ) : cell === "shot" ? (
                <FireToken className="h-[86%] w-[86%] rounded-full ring-2 ring-red-500" />
              ) : cell === "path" ? (
                <span className="h-[22%] w-[22%] rotate-45 bg-emerald-300/80 shadow-[0_0_6px_rgba(52,211,153,0.9)]" />
              ) : cell === "arrow" ? (
                <span className="h-[22%] w-[22%] rounded-full bg-orange-400/90 shadow-[0_0_6px_rgba(249,115,22,0.9)]" />
              ) : cell === "to" ? (
                <Totem tribe="P1" className="h-[90%] w-[90%]" />
              ) : cell === "." ? null : (
                <Totem tribe={cell} className="h-[90%] w-[90%]" />
              )}
            </div>
          )),
        )}
      </div>
    </div>
  );
}

const _ = "." as const;
/** Step 1: Aztec totem moves from the bottom-left diagonally (path runes). */
const MOVE_BOARD: MiniCell[][] = [
  [_, _, _, _, "P2"],
  [_, _, _, "P1", _],
  [_, _, "path", _, _],
  [_, "path", _, "F", _],
  ["P1", _, _, _, _],
];
/** Step 2: origin bursts into fire, totem stands on the destination. */
const TRAIL_BOARD: MiniCell[][] = [
  [_, _, _, _, "P2"],
  [_, _, _, "to", _],
  [_, _, _, _, _],
  [_, _, _, "F", _],
  ["from", _, _, _, _],
];
/** Step 3: arrow flies left from the destination and lands. */
const SHOOT_BOARD: MiniCell[][] = [
  [_, _, _, _, "P2"],
  ["shot", "arrow", "arrow", "to", _],
  [_, _, _, _, _],
  [_, _, _, "F", _],
  ["F", _, _, _, _],
];
/** Elimination: the Maya totem is walled in by fire and edges. */
const TRAPPED_BOARD: MiniCell[][] = [
  ["P2", "F", _, _, _],
  ["F", "F", _, "P1", _],
  [_, _, _, _, _],
  [_, "F", _, _, _],
  [_, _, _, _, _],
];

function TribeChip({ p }: { p: PlayerId }) {
  const t = TRIBES[p];
  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-ink/20 bg-white/40 py-0.5 pl-0.5 pr-2 text-xs font-bold" style={{ color: t.dark }}>
      <Totem tribe={p} className="h-5 w-5" />
      {p}
    </span>
  );
}

function SnakeDraftDiagram({ caption }: { caption: string }) {
  const order: PlayerId[] = ["P1", "P2", "P3", "P3", "P2", "P1", "P1", "P2", "P3"];
  return (
    <figure className="rounded-lg border border-ink/15 bg-white/30 p-3">
      <ol className="flex flex-wrap items-center gap-1" aria-label={order.join(" → ")}>
        {order.map((p, i) => (
          <li key={i} className="flex items-center gap-1">
            <TribeChip p={p} />
            {i < order.length - 1 && <span aria-hidden="true" className="text-xs text-[#7c2d12]">{i % 3 === 2 ? "↩" : "→"}</span>}
          </li>
        ))}
        <li aria-hidden="true" className="text-xs font-bold text-ink/50">…</li>
      </ol>
      <figcaption className="mt-2 text-xs leading-relaxed text-ink/70">{caption}</figcaption>
    </figure>
  );
}

/* ---------------------------------------------------------------------------
   Bilingual copy
   ------------------------------------------------------------------------- */

interface BotInfo {
  name: string;
  text: Record<RulesLang, string>;
}

const BOTS: BotInfo[] = [
  { name: "ANKY Relative Territory", text: { en: "Queen-distance territory evaluation with iterative-deepening alpha-beta.", th: "ประเมินดินแดนด้วยระยะเดินแบบควีน + Alpha-Beta แบบลึกขึ้นทีละชั้น" } },
  { name: "MG-PEO MCTS", text: { en: "Monte Carlo Tree Search with move groups (move → arrow).", th: "Monte Carlo Tree Search แยกกลุ่มการเดินและการยิง" } },
  { name: "CGT Subgame Solver", text: { en: "Combinatorial game theory: splits the board into independent regions.", th: "ทฤษฎีเกมเชิงการจัด: แบ่งกระดานเป็นพื้นที่ย่อยอิสระแล้วค้นหาทีละส่วน" } },
  { name: "AMAZONG Guard Eval", text: { en: "Territory + guard/enclosure evaluation with aspiration alpha-beta.", th: "ประเมินดินแดน การล้อมและการคุมพื้นที่ + Aspiration Alpha-Beta" } },
  { name: "TAS Move Categorization", text: { en: "Orders moves by 10 features, then alpha-beta with a transposition table.", th: "จัดอันดับการเดินด้วย 10 คุณลักษณะ + Alpha-Beta พร้อมตารางจำตำแหน่ง" } },
  { name: "ARROW Layered Search", text: { en: "Two-stage forward pruning with NegaScout.", th: "ตัดกิ่งล่วงหน้า 2 ชั้น + NegaScout" } },
  { name: "TDS Hotstrat Endgame", text: { en: "Finds the 'hottest' region (temperature) and plays there first.", th: "หาพื้นที่ที่ 'ร้อน' ที่สุด (ค่าอุณหภูมิเกม) แล้วเล่นตรงนั้นก่อน" } },
  { name: "CAMPYA Liberty MC", text: { en: "Split-action UCT with liberty-rule playouts.", th: "UCT แยกขั้นเดิน/ยิง + การจำลองตามกฎลมหายใจ (liberty)" } },
  { name: "Guo Phased UCT", text: { en: "Opening book, then UCT tuned to opening / midgame / endgame phases.", th: "ตำราเปิดเกม แล้วใช้ UCT ที่ปรับตามช่วงต้น/กลาง/ท้ายเกม" } },
];

const COPY = {
  en: {
    title: "How to Play & Official Rules",
    eyebrow: "The Scroll of Fire",
    close: "Close rules",
    langLabel: "Language",
    s1: "Overview & Goal",
    s1p: "Each tribe commands carved totems on a stone board. Every turn burns two more squares forever. Box in your rivals so that none of their totems can complete a full turn. The last tribe still able to fight wins.",
    s2: "Setup & Snake Draft",
    s2board: "Board size",
    s2totems: "Totems per tribe",
    s2tribes: "2–4 tribes per match, Human or AI:",
    s2draft: "The match starts on an empty board. Tribes raise 1 totem at a time on any empty square, in snake order: forward, then reversed, alternating every round.",
    s2caption: "Example with 3 tribes: P1 → P2 → P3 → P3 → P2 → P1 → P1 …",
    s2first: "First Mover Rule: the tribe that places the very last totem moves first in battle. Play then goes clockwise (P1 → P2 → P3 → P4).",
    s2random: "Quick Random Spawn runs the same snake draft on random squares, and the First Mover Rule still applies.",
    s3: "3-Step Turn Sequence",
    steps: [
      { title: "Step 1 — Move", text: "Move one totem any number of empty squares in a straight line, orthogonally or diagonally, like a Chess Queen. It cannot jump over or land on totems or fire." },
      { title: "Step 2 — Fire Trail", text: "The square the totem just left immediately ignites into a permanent Fire tile." },
      { title: "Step 3 — Shoot Fire Arrow", text: "From the new square, shoot a fire arrow in any Queen direction over empty squares. Where it lands becomes another permanent Fire tile." },
    ],
    s4: "Permanent Fire & Elimination",
    s4fire: [
      "Fire never goes out. Every fire tile stays until the match ends.",
      "Fire blocks both movement and arrows. That includes your own fire trail: an arrow shot this turn cannot fly back across the square you just left.",
      "Totems also block movement and arrows. Nobody may land on or pass through any piece.",
    ],
    s4elim: "A tribe is eliminated as soon as, at the start of its turn, none of its totems can complete both a move and a fire arrow shot afterwards. A totem that can move but has nowhere to shoot does not count.",
    s4caption: "The Maya totem in the corner is walled in by fire: it has no legal move, so the Maya tribe is eliminated.",
    s5: "AI Arena & Bots",
    s5p: "Any seat can be a human or an AI. Free open-source LLMs (Groq / OpenRouter) and offline bots pick only from legal moves computed by the game engine, so they can never cheat. Spectate AI vs AI with adjustable speed and Pause / Resume.",
    s5bots: "9 Research Algorithm Bots (server-side, 3–5 s deep search per turn):",
    s5tele: "Every decision is recorded with telemetry (Voronoi territory, mobility, think time). After a match, use “Export Research JSON” or “Export CSV” in the victory window.",
    diagramMove: "Move",
    diagramTrail: "Fire trail",
    diagramShoot: "Arrow",
  },
  th: {
    title: "วิธีการเล่นและกฎกติกา",
    eyebrow: "คัมภีร์แห่งไฟ",
    close: "ปิดหน้ากติกา",
    langLabel: "ภาษา",
    s1: "เป้าหมายของเกม",
    s1p: "แต่ละเผ่าควบคุมหมากโทเท็มบนกระดานหิน ทุกเทิร์นจะมีช่องถูกเผาเพิ่มอีก 2 ช่องอย่างถาวร จงปิดล้อมเผ่าคู่แข่งจนไม่มีโทเท็มตัวใดเล่นได้ครบทั้งเทิร์น เผ่าสุดท้ายที่ยังเล่นได้คือผู้ชนะ",
    s2: "การเตรียมกระดานและผลัดกันวางหมาก",
    s2board: "ขนาดกระดาน",
    s2totems: "โทเท็มต่อเผ่า",
    s2tribes: "2–4 เผ่าต่อเกม เล่นได้ทั้งคนและ AI:",
    s2draft: "เกมเริ่มบนกระดานว่าง ผู้เล่นผลัดกันวางโทเท็มทีละ 1 ตัวบนช่องว่างใดก็ได้ ตามลำดับแบบงู (Snake Draft): เดินหน้า แล้วย้อนกลับ สลับกันทุกรอบ",
    s2caption: "ตัวอย่าง 3 เผ่า: P1 → P2 → P3 → P3 → P2 → P1 → P1 …",
    s2first: "กฎผู้เริ่มก่อน: เผ่าที่วางโทเท็มตัวสุดท้ายจะได้เดินก่อนในการต่อสู้ จากนั้นเล่นวนตามเข็มนาฬิกา (P1 → P2 → P3 → P4)",
    s2random: "โหมดสุ่มตำแหน่ง (Quick Random Spawn) ใช้ลำดับงูเหมือนกันแต่สุ่มช่องให้ และยังใช้กฎผู้เริ่มก่อนเหมือนเดิม",
    s3: "ขั้นตอนการเล่นใน 1 เทิร์น",
    steps: [
      { title: "ขั้นที่ 1 — เดินหมาก", text: "เลือกโทเท็ม 1 ตัว เดินเป็นเส้นตรงแนวตั้ง แนวนอน หรือแนวทแยงกี่ช่องก็ได้ เหมือนควีนในหมากรุก ห้ามข้ามหรือลงบนหมากตัวอื่นหรือช่องไฟ" },
      { title: "ขั้นที่ 2 — ทิ้งรอยไฟ", text: "ช่องเดิมที่โทเท็มเพิ่งออกมาจะลุกเป็นไฟถาวรทันที" },
      { title: "ขั้นที่ 3 — ยิงศรไฟ", text: "จากช่องใหม่ ยิงศรไฟไปทิศใดก็ได้แบบควีนผ่านช่องว่าง ช่องที่ศรตกจะกลายเป็นไฟถาวรอีก 1 ช่อง" },
    ],
    s4: "กฎเหล็กเรื่องไฟและการตกรอบ",
    s4fire: [
      "ไฟไม่มีวันดับ ทุกช่องไฟจะอยู่จนจบเกม",
      "ไฟขวางทั้งการเดินและการยิงศร รวมถึงรอยไฟของตัวเอง: ศรที่ยิงในเทิร์นเดียวกันจะยิงย้อนผ่านช่องที่เพิ่งออกมาไม่ได้",
      "โทเท็มก็ขวางการเดินและการยิงเช่นกัน ห้ามลงหรือผ่านหมากตัวใดทั้งสิ้น",
    ],
    s4elim: "เผ่าจะตกรอบทันที หากเมื่อเริ่มเทิร์นของตน ไม่มีโทเท็มตัวใดเดินแล้วยิงศรต่อได้ครบทั้งสองขั้น โทเท็มที่เดินได้แต่ไม่มีที่ให้ยิงถือว่าเล่นไม่ได้",
    s4caption: "โทเท็มเผ่ามายาที่มุมถูกไฟล้อมไว้หมด ไม่มีทางเดิน เผ่ามายาจึงตกรอบ",
    s5: "โหมด AI Arena",
    s5p: "ทุกที่นั่งเลือกได้ว่าเป็นคนหรือ AI ทั้งโมเดล LLM โอเพนซอร์สฟรี (Groq / OpenRouter) และบอตออฟไลน์ จะเลือกได้เฉพาะจากรายการท่าที่ถูกกติกาซึ่งเอนจินคำนวณไว้ จึงโกงไม่ได้ ดู AI สู้กันเองได้ ปรับความเร็ว และกดหยุด/เล่นต่อได้",
    s5bots: "บอตอัลกอริทึมวิจัย 9 ตัว (ทำงานบนเซิร์ฟเวอร์ คิดลึก 3–5 วินาทีต่อเทิร์น):",
    s5tele: "ทุกการตัดสินใจถูกบันทึกเป็นข้อมูลวิจัย (ดินแดน Voronoi, ความคล่องตัว, เวลาคิด) เมื่อจบเกมกด “Export Research JSON” หรือ “Export CSV” ในหน้าต่างผู้ชนะ",
    diagramMove: "เดิน",
    diagramTrail: "รอยไฟ",
    diagramShoot: "ยิงศร",
  },
} as const;

/* ---------------------------------------------------------------------------
   Modal
   ------------------------------------------------------------------------- */

function Section({ n, title, children, lang }: { n: number; title: string; children: ReactNode; lang: RulesLang }) {
  return (
    <section aria-labelledby={`rules-s${n}`} className="border-t border-ink/15 pt-5 first:border-t-0 first:pt-0">
      <h3 id={`rules-s${n}`} className={`flex items-center gap-2 text-lg font-bold text-[#7c2d12] ${lang === "en" ? "font-display tracking-wide" : ""}`}>
        <span className="font-display flex h-7 w-7 shrink-0 items-center justify-center rounded-full border-2 border-[#7c2d12] text-sm">{n}</span>
        {title}
      </h3>
      <div className="mt-3 space-y-3 text-sm leading-relaxed text-ink/90">{children}</div>
    </section>
  );
}

export function RulesModal({ onClose }: { onClose: () => void }) {
  const [lang, setLang] = useState<RulesLang>(readLang);
  const closeRef = useRef<HTMLButtonElement>(null);
  const dialogRef = useRef<HTMLDivElement>(null);
  const t = COPY[lang];

  useEffect(() => {
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    closeRef.current?.focus();
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";

    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        onClose();
        return;
      }
      // Keep keyboard focus inside the dialog.
      if (e.key === "Tab" && dialogRef.current) {
        const focusable = dialogRef.current.querySelectorAll<HTMLElement>("button, [href], [tabindex]:not([tabindex='-1'])");
        const first = focusable[0];
        const last = focusable[focusable.length - 1];
        if (!first || !last) return;
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault();
          last.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first.focus();
        }
      }
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.style.overflow = overflow;
      previous?.focus();
    };
  }, [onClose]);

  const choose = (next: RulesLang) => {
    setLang(next);
    saveLang(next);
  };

  return createPortal(
    <div
      className="fixed inset-0 z-[60] flex items-center justify-center bg-black/75 p-3 backdrop-blur-sm sm:p-6"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="rules-title"
        lang={lang}
        className="relative flex max-h-[calc(100dvh-1.5rem)] w-full max-w-2xl flex-col sm:max-h-[calc(100dvh-3rem)]"
      >
        <div className="scroll-rod relative z-10 mx-[-8px] h-4 shrink-0 rounded-full" />
        <div className="parchment flex min-h-0 flex-1 flex-col">
          <header className="flex shrink-0 items-start gap-3 border-b border-ink/15 px-5 pb-3 pt-4 sm:px-8">
            <div className="min-w-0 flex-1">
              <p className={`text-[#7c2d12] ${lang === "en" ? "font-display text-[10px] font-bold uppercase tracking-[0.4em]" : "text-xs font-bold"}`}>📜 {t.eyebrow}</p>
              <h2 id="rules-title" className={`mt-1 text-xl font-black text-ink sm:text-2xl ${lang === "en" ? "font-display" : ""}`}>
                {t.title}
              </h2>
            </div>
            <div role="group" aria-label={t.langLabel} className="flex shrink-0 overflow-hidden rounded-md border-2 border-[#7c2d12] text-xs font-bold">
              {(["th", "en"] as const).map((l) => (
                <button
                  key={l}
                  type="button"
                  lang={l}
                  aria-pressed={lang === l}
                  onClick={() => choose(l)}
                  className={`px-2.5 py-1 transition ${lang === l ? "bg-[#7c2d12] text-[#fde68a]" : "bg-transparent text-[#7c2d12] hover:bg-[#7c2d12]/10"}`}
                >
                  {l === "th" ? "ไทย" : "EN"}
                </button>
              ))}
            </div>
            <button
              ref={closeRef}
              type="button"
              onClick={onClose}
              aria-label={t.close}
              className="-mr-1 flex h-8 w-8 shrink-0 items-center justify-center rounded-full border-2 border-ink/30 text-lg leading-none text-ink transition hover:border-[#7c2d12] hover:bg-[#7c2d12] hover:text-[#fde68a]"
            >
              ×
            </button>
          </header>

          <div className="min-h-0 flex-1 space-y-6 overflow-y-auto px-5 py-5 sm:px-8">
            <Section n={1} title={t.s1} lang={lang}>
              <p>{t.s1p}</p>
              <div className="flex items-center justify-center gap-2 py-1" aria-hidden="true">
                <Totem tribe="P1" className="h-10 w-10" />
                <FireToken className="h-7 w-7" />
                <Totem tribe="P2" className="h-10 w-10" />
                <FireToken className="h-7 w-7" />
                <Totem tribe="P3" className="h-10 w-10" />
                <FireToken className="h-7 w-7" />
                <Totem tribe="P4" className="h-10 w-10" />
              </div>
            </Section>

            <Section n={2} title={t.s2} lang={lang}>
              <table className="w-full overflow-hidden rounded-lg border border-ink/20 text-center text-sm">
                <thead className="bg-[#7c2d12]/10 text-xs text-[#7c2d12]">
                  <tr>
                    <th scope="col" className="py-1.5 font-bold">{t.s2board}</th>
                    <th scope="col" className="py-1.5 font-bold">{t.s2totems}</th>
                  </tr>
                </thead>
                <tbody className="tabular-nums">
                  <tr className="border-t border-ink/15"><td className="py-1.5 font-semibold">6 × 6</td><td>2 – 4</td></tr>
                  <tr className="border-t border-ink/15"><td className="py-1.5 font-semibold">10 × 10</td><td>4 – 6</td></tr>
                  <tr className="border-t border-ink/15"><td className="py-1.5 font-semibold">12 × 12</td><td>4 – 6</td></tr>
                </tbody>
              </table>
              <p>{t.s2tribes}</p>
              <ul className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                {(["P1", "P2", "P3", "P4"] as const).map((p) => (
                  <li key={p} className="flex items-center gap-2 rounded-lg border border-ink/15 bg-white/30 px-2 py-1.5">
                    <Totem tribe={p} className="h-8 w-8 shrink-0" />
                    <span className="min-w-0 text-xs font-bold leading-tight" style={{ color: TRIBES[p].dark }}>
                      {p}
                      <br />
                      {TRIBES[p].short}
                    </span>
                  </li>
                ))}
              </ul>
              <p>{t.s2draft}</p>
              <SnakeDraftDiagram caption={t.s2caption} />
              <p className="rounded-lg border-l-4 border-[#b45309] bg-amber-100/50 px-3 py-2 font-semibold">⚑ {t.s2first}</p>
              <p className="text-xs text-ink/70">{t.s2random}</p>
            </Section>

            <Section n={3} title={t.s3} lang={lang}>
              <ol className="space-y-3">
                {t.steps.map((s, i) => (
                  <li key={i} className="rounded-lg border border-ink/15 bg-white/30 px-3 py-2">
                    <p className="font-bold text-[#7c2d12]">{s.title}</p>
                    <p className="mt-0.5">{s.text}</p>
                  </li>
                ))}
              </ol>
              <div className="grid grid-cols-3 gap-2">
                {[
                  { board: MOVE_BOARD, label: t.diagramMove },
                  { board: TRAIL_BOARD, label: t.diagramTrail },
                  { board: SHOOT_BOARD, label: t.diagramShoot },
                ].map((d, i) => (
                  <figure key={i} className="text-center">
                    <MiniBoard rows={d.board} label={`${i + 1}. ${d.label}`} />
                    <figcaption className="mt-1 text-xs font-bold text-[#7c2d12]">
                      {i + 1}. {d.label}
                    </figcaption>
                  </figure>
                ))}
              </div>
            </Section>

            <Section n={4} title={t.s4} lang={lang}>
              <ul className="space-y-2">
                {t.s4fire.map((line, i) => (
                  <li key={i} className="flex gap-2">
                    <FireToken className="mt-0.5 h-5 w-5 shrink-0" />
                    <span>{line}</span>
                  </li>
                ))}
              </ul>
              <div className="flex flex-col items-center gap-3 rounded-lg border-l-4 border-red-800 bg-red-100/40 px-3 py-3 sm:flex-row sm:items-start">
                <div className="w-32 shrink-0">
                  <MiniBoard rows={TRAPPED_BOARD} label={t.s4caption} />
                </div>
                <div>
                  <p className="font-semibold">☠ {t.s4elim}</p>
                  <p className="mt-1 text-xs text-ink/70">{t.s4caption}</p>
                </div>
              </div>
            </Section>

            <Section n={5} title={t.s5} lang={lang}>
              <p>{t.s5p}</p>
              <p className="font-semibold">🔬 {t.s5bots}</p>
              <ul className="grid gap-1.5 sm:grid-cols-2">
                {BOTS.map((b) => (
                  <li key={b.name} className="rounded-md border border-ink/15 bg-white/30 px-2.5 py-1.5">
                    <p lang="en" className="text-xs font-bold text-[#7c2d12]">{b.name}</p>
                    <p className="text-xs leading-snug text-ink/80">{b.text[lang]}</p>
                  </li>
                ))}
              </ul>
              <p>📊 {t.s5tele}</p>
            </Section>
          </div>
        </div>
        <div className="scroll-rod relative z-10 mx-[-8px] h-4 shrink-0 rounded-full" />
      </div>
    </div>,
    document.body,
  );
}

/** "📜 Rules / กติกา" button that opens the rules scroll. `tone` matches the surface it sits on. */
export function RulesButton({ tone = "stone", className = "" }: { tone?: "stone" | "parchment"; className?: string }) {
  const [open, setOpen] = useState(false);
  const styles =
    tone === "parchment"
      ? "border-[#7c2d12] bg-[#7c2d12]/10 text-[#7c2d12] hover:bg-[#7c2d12] hover:text-[#fde68a]"
      : "border-gold/50 bg-amber-950/60 text-gold hover:bg-amber-950/80";
  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        aria-haspopup="dialog"
        className={`inline-flex items-center gap-1 rounded-md border-2 px-2.5 py-1 text-xs font-bold transition ${styles} ${className}`}
      >
        <span aria-hidden="true">📜</span> Rules / <span lang="th">กติกา</span>
      </button>
      {open && <RulesModal onClose={() => setOpen(false)} />}
    </>
  );
}
