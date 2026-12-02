/**
 * Stratified, deterministic 10x10 2-player starting scenarios (4 totems per side).
 *
 * Every candidate position is generated from its own 32-bit seed with
 * mulberry32 (white totems first, then black, uniform over empty squares), so
 * `scenario.seed` alone reproduces `board_white` / `board_black`. Candidate
 * seeds come from `deriveSeed(MASTER_SEED, k)`, k = 0, 1, 2, ...
 *
 * Stratification (2 × 2 × 2 = 8 strata × 16 = 128 scenarios): each geometric
 * feature is split at its median over the first `CALIBRATION_POOL` valid
 * candidates; candidates are then assigned in generation order to the first
 * 16 slots of their stratum.
 *  - centroid_distance  — mean over both sides of the Euclidean distance from
 *                         the side's centroid to the board centre (4.5, 4.5)
 *  - pairwise_spread    — mean pairwise Euclidean distance between a side's own
 *                         totems, averaged over both sides (convex-hull area proxy)
 *  - symmetry_index     — 1 − (mean matched distance between T(white) and black)
 *                         / (board diagonal), maximised over the transforms
 *                         T ∈ {rot180, mirror_rows, mirror_cols}; 1 = perfectly
 *                         symmetric, using the best of the 4! totem matchings
 */
import { createEmptyBoard, getQueenReachable, hasValidAction, type Board, type Cell, type Position } from '../../../shared/gameEngine.js';
import { toAlgebraic } from '../../../shared/telemetry.js';
import { deriveSeed, mulberry32, randInt } from './rng.js';

export const SCENARIO_BOARD_SIZE = 10;
export const SCENARIO_PIECES = 4;
export const SCENARIO_COUNT = 128;
export const MASTER_SEED = 0x20261202;
export const CALIBRATION_POOL = 4096;
const PER_STRATUM = SCENARIO_COUNT / 8;

export interface Scenario {
  scenario_id: string;
  seed: number;
  board_size: number;
  pieces_per_side: number;
  /** Algebraic squares (a1 = row 0, col 0), in generation order. */
  board_white: string[];
  board_black: string[];
  /** `C{0|1}-S{0|1}-Y{0|1}`: centroid / spread / symmetry below (0) or at-or-above (1) the median. */
  stratum: string;
  stratum_index: number;
  centroid_distance: number;
  centroid_distance_white: number;
  centroid_distance_black: number;
  pairwise_spread: number;
  pairwise_spread_white: number;
  pairwise_spread_black: number;
  symmetry_index: number;
  symmetry_transform: 'rot180' | 'mirror_rows' | 'mirror_cols';
  /** Median cut points used for stratification. */
  strata_cuts: { centroid_distance: number; pairwise_spread: number; symmetry_index: number };
}

export interface RawPlacement {
  white: Position[];
  black: Position[];
}

/** Places 4 white then 4 black totems on distinct random squares from `seed`. */
export function placementFromSeed(seed: number, size = SCENARIO_BOARD_SIZE, pieces = SCENARIO_PIECES): RawPlacement {
  const rnd = mulberry32(seed);
  const taken = new Set<number>();
  const pick = (): Position => {
    for (;;) {
      const i = randInt(rnd, size * size);
      if (!taken.has(i)) {
        taken.add(i);
        return { row: Math.floor(i / size), col: i % size };
      }
    }
  };
  const white = Array.from({ length: pieces }, pick);
  const black = Array.from({ length: pieces }, pick);
  return { white, black };
}

export function boardFromPlacement(p: RawPlacement, size = SCENARIO_BOARD_SIZE): Board {
  const b: Cell[][] = createEmptyBoard(size);
  for (const pos of p.white) b[pos.row]![pos.col] = 'P1';
  for (const pos of p.black) b[pos.row]![pos.col] = 'P2';
  return b;
}

/** Every totem can move and both sides have a complete Tribal Wars turn (also valid for standard Amazons). */
export function isPlayable(p: RawPlacement, size = SCENARIO_BOARD_SIZE): boolean {
  const board = boardFromPlacement(p, size);
  for (const pos of [...p.white, ...p.black]) if (getQueenReachable(board, pos).length === 0) return false;
  return hasValidAction(board, 'P1') && hasValidAction(board, 'P2');
}

// ---------------------------------------------------------------------------
// Geometric features
// ---------------------------------------------------------------------------

const dist = (a: Position, b: Position) => Math.hypot(a.row - b.row, a.col - b.col);

export function centroidDistance(side: ReadonlyArray<Position>, size = SCENARIO_BOARD_SIZE): number {
  const c = (size - 1) / 2;
  const r = side.reduce((s, p) => s + p.row, 0) / side.length;
  const k = side.reduce((s, p) => s + p.col, 0) / side.length;
  return Math.hypot(r - c, k - c);
}

export function pairwiseSpread(side: ReadonlyArray<Position>): number {
  let sum = 0;
  let n = 0;
  for (let i = 0; i < side.length; i++) {
    for (let j = i + 1; j < side.length; j++) {
      sum += dist(side[i]!, side[j]!);
      n++;
    }
  }
  return n > 0 ? sum / n : 0;
}

function permutations(n: number): number[][] {
  if (n === 0) return [[]];
  const out: number[][] = [];
  for (const rest of permutations(n - 1)) {
    for (let i = 0; i <= rest.length; i++) out.push([...rest.slice(0, i), n - 1, ...rest.slice(i)]);
  }
  return out;
}

const TRANSFORMS = {
  rot180: (p: Position, s: number): Position => ({ row: s - 1 - p.row, col: s - 1 - p.col }),
  mirror_rows: (p: Position, s: number): Position => ({ row: s - 1 - p.row, col: p.col }),
  mirror_cols: (p: Position, s: number): Position => ({ row: p.row, col: s - 1 - p.col }),
} as const;

export function symmetryIndex(white: ReadonlyArray<Position>, black: ReadonlyArray<Position>, size = SCENARIO_BOARD_SIZE): { index: number; transform: Scenario['symmetry_transform'] } {
  const perms = permutations(white.length);
  const diag = Math.hypot(size - 1, size - 1);
  let best = -Infinity;
  let bestT: Scenario['symmetry_transform'] = 'rot180';
  for (const name of ['rot180', 'mirror_rows', 'mirror_cols'] as const) {
    const t = white.map((p) => TRANSFORMS[name](p, size));
    let minCost = Infinity;
    for (const perm of perms) {
      let cost = 0;
      for (let i = 0; i < t.length; i++) cost += dist(t[i]!, black[perm[i]!]!);
      if (cost < minCost) minCost = cost;
    }
    const idx = 1 - minCost / t.length / diag;
    if (idx > best + 1e-12) {
      best = idx;
      bestT = name;
    }
  }
  return { index: best, transform: bestT };
}

const round = (x: number) => Math.round(x * 1e6) / 1e6;

interface Candidate {
  seed: number;
  p: RawPlacement;
  cw: number;
  cb: number;
  sw: number;
  sb: number;
  centroid: number;
  spread: number;
  sym: number;
  symT: Scenario['symmetry_transform'];
}

function candidate(seed: number): Candidate | null {
  const p = placementFromSeed(seed);
  if (!isPlayable(p)) return null;
  const cw = centroidDistance(p.white);
  const cb = centroidDistance(p.black);
  const sw = pairwiseSpread(p.white);
  const sb = pairwiseSpread(p.black);
  const s = symmetryIndex(p.white, p.black);
  return { seed, p, cw, cb, sw, sb, centroid: (cw + cb) / 2, spread: (sw + sb) / 2, sym: s.index, symT: s.transform };
}

function median(xs: number[]): number {
  const s = [...xs].sort((a, b) => a - b);
  const m = s.length >> 1;
  return s.length % 2 ? s[m]! : (s[m - 1]! + s[m]!) / 2;
}

/** Generates the 128 stratified scenarios (pure function of `masterSeed`). */
export function generateScenarios(masterSeed = MASTER_SEED): Scenario[] {
  const pool: Candidate[] = [];
  let k = 0;
  while (pool.length < CALIBRATION_POOL) {
    const c = candidate(deriveSeed(masterSeed, k++));
    if (c) pool.push(c);
  }
  const cuts = {
    centroid_distance: median(pool.map((c) => c.centroid)),
    pairwise_spread: median(pool.map((c) => c.spread)),
    symmetry_index: median(pool.map((c) => c.sym)),
  };
  const strataOf = (c: Candidate) =>
    (c.centroid >= cuts.centroid_distance ? 4 : 0) + (c.spread >= cuts.pairwise_spread ? 2 : 0) + (c.sym >= cuts.symmetry_index ? 1 : 0);
  const buckets: Candidate[][] = Array.from({ length: 8 }, () => []);
  const fill = (c: Candidate) => {
    const b = buckets[strataOf(c)]!;
    if (b.length < PER_STRATUM) b.push(c);
  };
  pool.forEach(fill);
  // Rare strata: keep generating (deterministically) until every stratum is full.
  while (buckets.some((b) => b.length < PER_STRATUM)) {
    if (k > 5_000_000) throw new Error('Scenario stratification did not converge.');
    const c = candidate(deriveSeed(masterSeed, k++));
    if (c) fill(c);
  }
  const out: Scenario[] = [];
  buckets.forEach((bucket, si) => {
    for (const c of bucket) {
      out.push({
        scenario_id: `s${String(out.length + 1).padStart(3, '0')}`,
        seed: c.seed,
        board_size: SCENARIO_BOARD_SIZE,
        pieces_per_side: SCENARIO_PIECES,
        board_white: c.p.white.map(toAlgebraic),
        board_black: c.p.black.map(toAlgebraic),
        stratum: `C${si >> 2}-S${(si >> 1) & 1}-Y${si & 1}`,
        stratum_index: si,
        centroid_distance: round(c.centroid),
        centroid_distance_white: round(c.cw),
        centroid_distance_black: round(c.cb),
        pairwise_spread: round(c.spread),
        pairwise_spread_white: round(c.sw),
        pairwise_spread_black: round(c.sb),
        symmetry_index: round(c.sym),
        symmetry_transform: c.symT,
        strata_cuts: { centroid_distance: round(cuts.centroid_distance), pairwise_spread: round(cuts.pairwise_spread), symmetry_index: round(cuts.symmetry_index) },
      });
    }
  });
  return out;
}

/** Parses an algebraic square (`a1`..`l12`) back to a position. */
export function fromAlgebraic(sq: string): Position {
  const m = /^([a-l])(\d{1,2})$/.exec(sq);
  if (!m) throw new Error(`Bad square "${sq}".`);
  return { row: Number(m[2]) - 1, col: m[1]!.charCodeAt(0) - 97 };
}

/** Battle-ready board of a scenario (P1 = white, P2 = black). */
export function scenarioBoard(s: Pick<Scenario, 'board_white' | 'board_black' | 'board_size'>): Board {
  return boardFromPlacement({ white: s.board_white.map(fromAlgebraic), black: s.board_black.map(fromAlgebraic) }, s.board_size);
}

/** `count` scenarios spread evenly over the stratified list (pilot subsets). */
export function pickScenarios(all: ReadonlyArray<Scenario>, count: number): Scenario[] {
  const n = Math.max(1, Math.min(all.length, Math.floor(count)));
  if (n >= all.length) return [...all];
  return Array.from({ length: n }, (_, i) => all[Math.floor((i * all.length) / n)]!);
}

export function scenariosToJsonl(list: ReadonlyArray<Scenario>): string {
  return list.map((s) => JSON.stringify(s)).join('\n') + '\n';
}
