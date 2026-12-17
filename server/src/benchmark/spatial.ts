/**
 * Per-position spatial metrics for the benchmark (2-player: white = P1, black = P2).
 * Ruleset-aware: every count follows `state.burnOriginSquare` (via FastBoard).
 */
import type { GameState, PlayerId } from '../../../shared/gameEngine.js';
import { EMPTY, FIRE, FastBoard, INF, kingDistance, queenDistance, slotOf } from '../bots/evalUtils.js';
import { fiedlerValue } from './graphMetrics.js';

export const WHITE: PlayerId = 'P1';
export const BLACK: PlayerId = 'P2';
export const colorOf = (p: PlayerId): 'white' | 'black' => (p === WHITE ? 'white' : 'black');

/** Exact number of complete legal turns (move × arrow) for `slot`. */
export function legalActionCount(fb: FastBoard, slot: number): number {
  const list = Array.from(fb.pieces[slot]!);
  const dests: number[] = [];
  let n = 0;
  for (const from of list) {
    dests.length = 0;
    const nd = fb.rays(from, dests, 0);
    for (let i = 0; i < nd; i++) {
      const to = dests[i]!;
      const k = fb.move(slot, from, to);
      n += fb.reach(to);
      fb.unmove(slot, from, to, k);
    }
  }
  return n;
}

/** Queen mobility: Σ over the side's totems of reachable empty squares (movement only). */
export function queenMobility(fb: FastBoard, slot: number): number {
  let n = 0;
  for (const c of fb.pieces[slot]!) n += fb.reach(c);
  return n;
}

/** Totems that cannot move at all. */
export function trappedCount(fb: FastBoard, slot: number): number {
  let n = 0;
  for (const c of fb.pieces[slot]!) if (fb.reach(c) === 0) n++;
  return n;
}

/** Move-group branching: number of (from, to) movements that leave at least one legal arrow. */
export function branchingFactor(fb: FastBoard, slot: number): number {
  return fb.movePairs(slot).length;
}

export interface TurnMetrics {
  legal_actions_count: number;
  mobility_current: number;
  mobility_opponent: number;
  branching_factor: number;
}

export function turnMetrics(state: GameState): TurnMetrics {
  const fb = FastBoard.fromState(state);
  const me = slotOf(state.currentPlayer);
  const opp = slotOf(state.currentPlayer === WHITE ? BLACK : WHITE);
  return {
    legal_actions_count: legalActionCount(fb, me),
    mobility_current: queenMobility(fb, me),
    mobility_opponent: queenMobility(fb, opp),
    branching_factor: branchingFactor(fb, me),
  };
}

export interface SpatialMetrics {
  fire_coverage_ratio: number;
  /** Squares closer (in Queen moves) to white than to black, minus the reverse (ties / unreachable = neutral). */
  voronoi_queen_margin: number;
  /** Same with King-move distance. */
  voronoi_king_margin: number;
  mobility_white: number;
  mobility_black: number;
  fiedler_value: number;
  is_partitioned: boolean;
  trapped_white: number;
  trapped_black: number;
}

function margin(dW: Uint8Array, dB: Uint8Array, cells: Uint8Array): number {
  let m = 0;
  for (let i = 0; i < cells.length; i++) {
    if (cells[i] !== EMPTY) continue;
    const w = dW[i]!;
    const b = dB[i]!;
    if (w === INF && b === INF) continue;
    if (w < b) m++;
    else if (b < w) m--;
  }
  return m;
}

export function spatialMetrics(state: GameState): SpatialMetrics {
  const fb = FastBoard.fromState(state);
  const w = slotOf(WHITE);
  const b = slotOf(BLACK);
  const dW = new Uint8Array(fb.size);
  const dB = new Uint8Array(fb.size);
  const queue = new Int16Array(fb.size + 8);
  queenDistance(fb, 1 << w, dW, queue);
  queenDistance(fb, 1 << b, dB, queue);
  const vq = margin(dW, dB, fb.cells);
  kingDistance(fb, 1 << w, dW, queue);
  kingDistance(fb, 1 << b, dB, queue);
  const vk = margin(dW, dB, fb.cells);
  let fire = 0;
  for (let i = 0; i < fb.size; i++) if (fb.cells[i] === FIRE) fire++;
  const f = fiedlerValue(state.board);
  return {
    fire_coverage_ratio: Math.round((fire / fb.size) * 1e6) / 1e6,
    voronoi_queen_margin: vq,
    voronoi_king_margin: vk,
    mobility_white: queenMobility(fb, w),
    mobility_black: queenMobility(fb, b),
    fiedler_value: f.fiedler_value,
    is_partitioned: f.is_partitioned,
    trapped_white: trappedCount(fb, w),
    trapped_black: trappedCount(fb, b),
  };
}
