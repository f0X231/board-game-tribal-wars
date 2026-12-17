/**
 * Graph-theoretic board metrics and compact board encodings for the benchmark.
 *
 * Empty-cell Queen graph: one vertex per EMPTY square; two vertices share an
 * (undirected, unweighted) edge when a Queen could slide directly from one to
 * the other, i.e. they lie on a common rank / file / diagonal and every square
 * strictly between them is EMPTY. The Fiedler value is the second-smallest
 * eigenvalue λ₂ of the unnormalized Laplacian L = D − A (algebraic
 * connectivity): λ₂ = 0 exactly when the graph is disconnected.
 */
import type { Board } from '../../../shared/gameEngine.js';

/** `is_partitioned` threshold on the Fiedler value. */
export const PARTITION_THRESHOLD = 0.01;

// ---------------------------------------------------------------------------
// Graph construction
// ---------------------------------------------------------------------------

export interface CellGraph {
  /** Number of vertices. */
  readonly n: number;
  /** Board index (row * size + col) of each vertex. */
  readonly cells: ReadonlyArray<number>;
  /** Adjacency lists (vertex indices). */
  readonly adj: ReadonlyArray<ReadonlyArray<number>>;
}

const RAY_DIRS: ReadonlyArray<readonly [number, number]> = [
  [0, 1],
  [1, 0],
  [1, 1],
  [1, -1],
];

/** Builds the empty-cell Queen graph from a boolean "is empty" grid (row-major, `size × size`). */
export function emptyQueenGraphFromMask(empty: ReadonlyArray<boolean>, size: number): CellGraph {
  const vertexOf = new Int32Array(size * size).fill(-1);
  const cells: number[] = [];
  for (let i = 0; i < size * size; i++) {
    if (empty[i]) {
      vertexOf[i] = cells.length;
      cells.push(i);
    }
  }
  const adj: number[][] = cells.map(() => []);
  for (const i of cells) {
    const r0 = Math.floor(i / size);
    const c0 = i % size;
    const u = vertexOf[i]!;
    // Walk 4 forward directions only; each edge is added to both endpoints.
    for (const [dr, dc] of RAY_DIRS) {
      let r = r0 + dr;
      let c = c0 + dc;
      while (r >= 0 && r < size && c >= 0 && c < size && empty[r * size + c]) {
        const v = vertexOf[r * size + c]!;
        adj[u]!.push(v);
        adj[v]!.push(u);
        r += dr;
        c += dc;
      }
    }
  }
  return { n: cells.length, cells, adj };
}

export function emptyQueenGraph(board: Board): CellGraph {
  const size = board.length;
  const empty: boolean[] = [];
  for (let r = 0; r < size; r++) for (let c = 0; c < size; c++) empty.push(board[r]![c] === 'EMPTY');
  return emptyQueenGraphFromMask(empty, size);
}

/** Number of connected components (BFS). An empty graph has 0 components. */
export function connectedComponents(g: CellGraph): number {
  const seen = new Uint8Array(g.n);
  const queue = new Int32Array(g.n);
  let comps = 0;
  for (let s = 0; s < g.n; s++) {
    if (seen[s]) continue;
    comps++;
    let head = 0;
    let tail = 0;
    queue[tail++] = s;
    seen[s] = 1;
    while (head < tail) {
      const u = queue[head++]!;
      for (const v of g.adj[u]!) {
        if (!seen[v]) {
          seen[v] = 1;
          queue[tail++] = v;
        }
      }
    }
  }
  return comps;
}

/** Dense unnormalized Laplacian L = D − A (row-major `n × n`). */
export function laplacian(g: CellGraph): Float64Array {
  const n = g.n;
  const L = new Float64Array(n * n);
  for (let u = 0; u < n; u++) {
    const nb = g.adj[u]!;
    L[u * n + u] = nb.length;
    for (const v of nb) L[u * n + v] = -1;
  }
  return L;
}

// ---------------------------------------------------------------------------
// Symmetric eigensolver (cyclic Jacobi)
// ---------------------------------------------------------------------------

/**
 * All eigenvalues of a symmetric matrix (row-major `n × n`), ascending.
 * Cyclic Jacobi rotations (Numerical Recipes formulation, eigenvalues only):
 * quadratically convergent and very accurate; ~6–10 sweeps for n ≤ 100.
 * The input is not modified.
 */
export function symmetricEigenvalues(matrix: Float64Array, n: number, maxSweeps = 60): number[] {
  if (n === 0) return [];
  const a = Float64Array.from(matrix);
  let scale = 0;
  for (let i = 0; i < n * n; i++) scale += a[i]! * a[i]!;
  const tol = 1e-24 * Math.max(scale, 1e-300);
  for (let sweep = 0; sweep < maxSweeps; sweep++) {
    let off = 0;
    for (let p = 0; p < n; p++) for (let q = p + 1; q < n; q++) off += a[p * n + q]! * a[p * n + q]!;
    if (off <= tol) break;
    for (let p = 0; p < n - 1; p++) {
      for (let q = p + 1; q < n; q++) {
        const apq = a[p * n + q]!;
        if (apq === 0) continue;
        const app = a[p * n + p]!;
        const aqq = a[q * n + q]!;
        const theta = (aqq - app) / (2 * apq);
        const t = Math.abs(theta) > 1e150 ? 1 / (2 * theta) : Math.sign(theta || 1) / (Math.abs(theta) + Math.sqrt(theta * theta + 1));
        const c = 1 / Math.sqrt(t * t + 1);
        const s = t * c;
        a[p * n + p] = app - t * apq;
        a[q * n + q] = aqq + t * apq;
        a[p * n + q] = 0;
        a[q * n + p] = 0;
        for (let r = 0; r < n; r++) {
          if (r === p || r === q) continue;
          const arp = a[r * n + p]!;
          const arq = a[r * n + q]!;
          const nrp = c * arp - s * arq;
          const nrq = s * arp + c * arq;
          a[r * n + p] = nrp;
          a[p * n + r] = nrp;
          a[r * n + q] = nrq;
          a[q * n + r] = nrq;
        }
      }
    }
  }
  const eig: number[] = [];
  for (let i = 0; i < n; i++) eig.push(a[i * n + i]!);
  return eig.sort((x, y) => x - y);
}

// ---------------------------------------------------------------------------
// Fiedler value
// ---------------------------------------------------------------------------

export interface FiedlerResult {
  /** λ₂ of L = D − A (0 for disconnected graphs and graphs with < 2 vertices). */
  fiedler_value: number;
  is_partitioned: boolean;
  vertices: number;
  edges: number;
  components: number;
}

/**
 * Algebraic connectivity of a graph. Disconnected graphs return exactly 0
 * (λ₂ = 0 has multiplicity = #components, so no eigensolve is needed);
 * connected graphs are solved with cyclic Jacobi on the dense Laplacian.
 */
export function fiedlerOfGraph(g: CellGraph): FiedlerResult {
  let edges = 0;
  for (const nb of g.adj) edges += nb.length;
  edges /= 2;
  const components = connectedComponents(g);
  let value = 0;
  if (g.n >= 2 && components === 1) {
    const eig = symmetricEigenvalues(laplacian(g), g.n);
    value = Math.max(0, eig[1]!);
  }
  // Round away floating noise so CSV output is stable across platforms.
  value = Math.round(value * 1e9) / 1e9;
  return { fiedler_value: value, is_partitioned: value < PARTITION_THRESHOLD, vertices: g.n, edges, components };
}

export function fiedlerValue(board: Board): FiedlerResult {
  return fiedlerOfGraph(emptyQueenGraph(board));
}

/** Builds a graph from an explicit edge list (tests / analytical checks). */
export function graphFromEdges(n: number, edges: ReadonlyArray<readonly [number, number]>): CellGraph {
  const adj: number[][] = Array.from({ length: n }, () => []);
  for (const [u, v] of edges) {
    adj[u]!.push(v);
    adj[v]!.push(u);
  }
  return { n, cells: Array.from({ length: n }, (_, i) => i), adj };
}

// ---------------------------------------------------------------------------
// Fire-grid bitmask (100 bits on 10x10 → "0x" + 25 hex chars)
// ---------------------------------------------------------------------------

/**
 * Encodes the FIRE squares of a board as a hex bitmask. Bit `row * size + col`
 * (row 0 = rank 1, col 0 = file a) is set for every FIRE square; the string is
 * big-endian (most significant hex digit first), zero-padded to
 * ⌈size² / 4⌉ digits — 25 digits for 10x10 — and prefixed with `0x`.
 */
export function encodeFireBitmask(board: Board): string {
  const size = board.length;
  let mask = 0n;
  for (let r = 0; r < size; r++) {
    for (let c = 0; c < size; c++) if (board[r]![c] === 'FIRE') mask |= 1n << BigInt(r * size + c);
  }
  return '0x' + mask.toString(16).padStart(Math.ceil((size * size) / 4), '0');
}

/** Inverse of `encodeFireBitmask`: `true` = FIRE, as a `size × size` grid. */
export function decodeFireBitmask(hex: string, size: number): boolean[][] {
  if (!/^0x[0-9a-f]+$/.test(hex)) throw new Error(`Invalid fire bitmask "${hex}".`);
  const mask = BigInt(hex);
  if (mask >> BigInt(size * size) !== 0n) throw new Error(`Fire bitmask has bits beyond ${size}x${size}.`);
  const grid: boolean[][] = [];
  for (let r = 0; r < size; r++) {
    const row: boolean[] = [];
    for (let c = 0; c < size; c++) row.push(((mask >> BigInt(r * size + c)) & 1n) === 1n);
    grid.push(row);
  }
  return grid;
}
