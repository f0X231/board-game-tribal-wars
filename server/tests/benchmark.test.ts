/**
 * Benchmark runner tests. Run: `npx tsx tests/benchmark.test.ts`
 *
 * 1. Graph metrics: Fiedler value = 0 on disconnected graphs and matches the
 *    analytical λ₂ of paths, cycles, complete / bipartite graphs, stars and the
 *    3-cube; Queen-graph construction; board-level partition detection.
 * 2. 100-bit fire bitmask round trips (fixed bit positions + random boards).
 * 3. Reproducibility: scenarios regenerate from their seeds; re-playing a game
 *    with the same seed reproduces the exact move sequence (seeded random agent,
 *    and every research bot under a deterministic node budget via the worker pool).
 * 4. Standard Amazons ruleset (`burnOriginSquare: false`) in the engine and FastBoard.
 * 5. Structured search stats, ablation flags, node-budget clock, resume + output validation.
 */
process.env.GROQ_API_KEY = '';
process.env.OPENROUTER_API_KEY = '';
process.env.MAX_CONCURRENT_BOT_WORKERS = '';
process.env.BOT_QUEUE_LIMIT = '';

import { mkdtempSync, readFileSync, rmSync, writeFileSync, appendFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const { applyAction, createGame, createStateFromBoard, createEmptyBoard, getValidActions, hasValidAction } = await import('../../shared/gameEngine.js');
type Board = import('../../shared/gameEngine.js').Board;
type Cell = import('../../shared/gameEngine.js').Cell;
const {
  connectedComponents, decodeFireBitmask, emptyQueenGraph, emptyQueenGraphFromMask, encodeFireBitmask,
  fiedlerOfGraph, fiedlerValue, graphFromEdges, laplacian, symmetricEigenvalues,
} = await import('../src/benchmark/graphMetrics.js');
const { generateScenarios, placementFromSeed, scenarioBoard, pickScenarios, fromAlgebraic } = await import('../src/benchmark/scenarios.js');
const { defaultAgentConfigs, defaultFlags, parseAgentConfigs } = await import('../src/benchmark/agents.js');
type AgentConfig = import('../src/benchmark/agents.js').AgentConfig;
const { playGame, initialState } = await import('../src/benchmark/game.js');
const { runBenchmark, validateOutputs, planGames } = await import('../src/benchmark/runBenchmark.js');
const { legalActionCount } = await import('../src/benchmark/spatial.js');
const { mulberry32 } = await import('../src/benchmark/rng.js');
const { Clock, FastBoard, slotOf } = await import('../src/bots/evalUtils.js');
const { RESEARCH_BOTS, runResearchBot } = await import('../src/bots/index.js');
const { runResearchTurn, shutdownResearchWorkers, setResearchPoolSize, setResearchQueueLimit, researchPoolStats } = await import('../src/bots/runner.js');

let passed = 0;
const failures: string[] = [];
async function test(name: string, fn: () => void | Promise<void>): Promise<void> {
  const t = performance.now();
  try {
    await fn();
    passed++;
    console.log(`  ✓ ${name} (${((performance.now() - t) / 1000).toFixed(1)}s)`);
  } catch (err) {
    failures.push(`${name}: ${err instanceof Error ? err.message : String(err)}`);
    console.log(`  ✗ ${name}\n    ${err instanceof Error ? err.message : String(err)}`);
  }
}
function assert(cond: unknown, msg: string): asserts cond {
  if (!cond) throw new Error(msg);
}
const close = (a: number, b: number, eps = 1e-8) => Math.abs(a - b) <= eps;

function agent(botId: string, extra: Partial<AgentConfig> = {}): AgentConfig {
  return { agent_id: botId.replace(/^research:/, '').replace(/:/g, '-'), bot_id: botId, label: botId, paper: null, budget_ms: 5000, node_budget: null, flags: defaultFlags(), ...extra };
}

// ---------------------------------------------------------------------------
console.log('Graph metrics');

await test('Fiedler value is exactly 0 on disconnected graphs', () => {
  const twoTriangles = graphFromEdges(6, [[0, 1], [1, 2], [2, 0], [3, 4], [4, 5], [5, 3]]);
  const r = fiedlerOfGraph(twoTriangles);
  assert(r.fiedler_value === 0 && r.is_partitioned && r.components === 2, `two triangles: ${JSON.stringify(r)}`);
  const isolated = graphFromEdges(3, [[0, 1]]);
  assert(fiedlerOfGraph(isolated).fiedler_value === 0, 'isolated vertex');
  // The eigensolver itself also finds λ₂ = 0 (multiplicity = #components) without the BFS shortcut.
  const eig = symmetricEigenvalues(laplacian(twoTriangles), 6);
  assert(close(eig[0]!, 0) && close(eig[1]!, 0) && close(eig[2]!, 3), `spectrum ${eig.join(',')}`);
  assert(fiedlerOfGraph(graphFromEdges(1, [])).fiedler_value === 0, 'single vertex');
});

await test('Fiedler value matches analytical λ₂ (path, cycle, complete, star, K_{m,n}, cube)', () => {
  const path_ = (n: number) => graphFromEdges(n, Array.from({ length: n - 1 }, (_, i) => [i, i + 1] as const));
  const cycle = (n: number) => graphFromEdges(n, Array.from({ length: n }, (_, i) => [i, (i + 1) % n] as const));
  const complete = (n: number) => {
    const e: Array<readonly [number, number]> = [];
    for (let i = 0; i < n; i++) for (let j = i + 1; j < n; j++) e.push([i, j]);
    return graphFromEdges(n, e);
  };
  const star = (n: number) => graphFromEdges(n, Array.from({ length: n - 1 }, (_, i) => [0, i + 1] as const));
  const bip = (m: number, n: number) => {
    const e: Array<readonly [number, number]> = [];
    for (let i = 0; i < m; i++) for (let j = 0; j < n; j++) e.push([i, m + j]);
    return graphFromEdges(m + n, e);
  };
  const cube = graphFromEdges(8, [[0, 1], [0, 2], [0, 4], [1, 3], [1, 5], [2, 3], [2, 6], [3, 7], [4, 5], [4, 6], [5, 7], [6, 7]]);
  const cases: Array<[string, ReturnType<typeof graphFromEdges>, number]> = [
    ['P5', path_(5), 2 - 2 * Math.cos(Math.PI / 5)],
    ['P40', path_(40), 2 - 2 * Math.cos(Math.PI / 40)],
    ['C7', cycle(7), 2 - 2 * Math.cos((2 * Math.PI) / 7)],
    ['C64', cycle(64), 2 - 2 * Math.cos((2 * Math.PI) / 64)],
    ['K6', complete(6), 6],
    ['star9', star(9), 1],
    ['K3,5', bip(3, 5), 3],
    ['Q3', cube, 2],
  ];
  for (const [name, g, expected] of cases) {
    const v = fiedlerOfGraph(g).fiedler_value;
    assert(close(v, expected, 1e-8), `${name}: ${v} vs ${expected}`);
  }
  // Full spectrum of P6: 2 − 2cos(kπ/6), k = 0..5.
  const eig = symmetricEigenvalues(laplacian(path_(6)), 6);
  eig.forEach((x, k) => assert(close(x, 2 - 2 * Math.cos((k * Math.PI) / 6)), `P6 eigenvalue ${k}: ${x}`));
});

await test('Queen graph: 3x3 has 28 edges; a fire wall partitions a 10x10 board', () => {
  const g = emptyQueenGraphFromMask(Array(9).fill(true), 3);
  const edges = g.adj.reduce((s, a) => s + a.length, 0) / 2;
  assert(edges === 28, `3x3 queen graph edges ${edges}`);
  // A blocker in the middle of a row blocks the slide across it.
  const blocked = emptyQueenGraphFromMask([true, false, true, true, true, true, true, true, true], 3);
  assert(!blocked.adj[0]!.includes(1), 'cell 2 must not be adjacent to cell 0 through the blocker');
  const b: Cell[][] = createEmptyBoard(10);
  const open = fiedlerValue(b);
  assert(open.fiedler_value > 1 && !open.is_partitioned && open.vertices === 100, `empty board ${JSON.stringify(open)}`);
  for (let r = 0; r < 10; r++) b[r]![4] = 'FIRE';
  const wall = fiedlerValue(b);
  assert(wall.fiedler_value === 0 && wall.is_partitioned && wall.components === 2, `wall ${JSON.stringify(wall)}`);
  assert(connectedComponents(emptyQueenGraph(b)) === 2, 'components');
  // A single gap in the wall reconnects the halves (diagonal slides through the gap).
  b[7]![4] = 'EMPTY';
  const gap = fiedlerValue(b);
  assert(gap.fiedler_value > 0 && gap.components === 1, `gap ${JSON.stringify(gap)}`);
});

// ---------------------------------------------------------------------------
console.log('Fire bitmask');

await test('100-bit hex bitmask: fixed bits and random round trips', () => {
  const b: Cell[][] = createEmptyBoard(10);
  assert(encodeFireBitmask(b) === '0x' + '0'.repeat(25), 'empty');
  b[0]![0] = 'FIRE'; // a1 = bit 0
  assert(encodeFireBitmask(b) === '0x' + '0'.repeat(24) + '1', `a1 ${encodeFireBitmask(b)}`);
  b[0]![0] = 'EMPTY';
  b[9]![9] = 'FIRE'; // j10 = bit 99 → top digit 8
  assert(encodeFireBitmask(b) === '0x8' + '0'.repeat(24), `j10 ${encodeFireBitmask(b)}`);
  const full: Board = Array.from({ length: 10 }, () => Array<Cell>(10).fill('FIRE'));
  assert(encodeFireBitmask(full) === '0x' + 'f'.repeat(25), 'full board');
  const rnd = mulberry32(7);
  for (let t = 0; t < 500; t++) {
    const board: Cell[][] = createEmptyBoard(10);
    const density = rnd();
    for (let r = 0; r < 10; r++) for (let c = 0; c < 10; c++) if (rnd() < density) board[r]![c] = rnd() < 0.8 ? 'FIRE' : 'P1';
    const hex = encodeFireBitmask(board);
    assert(hex.length === 27, `length ${hex.length}`);
    const grid = decodeFireBitmask(hex, 10);
    for (let r = 0; r < 10; r++) for (let c = 0; c < 10; c++) assert(grid[r]![c] === (board[r]![c] === 'FIRE'), `round trip ${hex} at ${r},${c}`);
  }
  let threw = false;
  try {
    decodeFireBitmask('0x1' + '0'.repeat(25), 10);
  } catch {
    threw = true;
  }
  assert(threw, 'bits beyond 100 must be rejected');
});

// ---------------------------------------------------------------------------
console.log('Scenarios & reproducibility');

const scenarios = generateScenarios();

await test('128 stratified scenarios regenerate deterministically from their seeds', () => {
  assert(scenarios.length === 128, `count ${scenarios.length}`);
  assert(JSON.stringify(generateScenarios()) === JSON.stringify(scenarios), 'generation must be deterministic');
  const ids = scenarios.map((s) => s.scenario_id);
  assert(ids[0] === 's001' && ids[127] === 's128' && new Set(ids).size === 128, 'ids s001..s128');
  const strata = new Map<string, number>();
  for (const s of scenarios) strata.set(s.stratum, (strata.get(s.stratum) ?? 0) + 1);
  assert(strata.size === 8 && [...strata.values()].every((n) => n === 16), `strata ${JSON.stringify([...strata])}`);
  for (const s of scenarios) {
    const p = placementFromSeed(s.seed);
    assert(JSON.stringify(p.white) === JSON.stringify(s.board_white.map(fromAlgebraic)), `${s.scenario_id} white from seed`);
    assert(JSON.stringify(p.black) === JSON.stringify(s.board_black.map(fromAlgebraic)), `${s.scenario_id} black from seed`);
    const st = createStateFromBoard(scenarioBoard(s), ['P1', 'P2']);
    assert(st.status === 'PLAYING' && st.currentPlayer === 'P1' && st.activePlayers.length === 2, `${s.scenario_id} playable`);
    assert(s.symmetry_index > 0 && s.symmetry_index <= 1, 'symmetry index range');
  }
  assert(pickScenarios(scenarios, 5).map((s) => s.scenario_id).join() === 's001,s026,s052,s077,s103', 'pilot subset');
  assert(planGames(pickScenarios(scenarios, 5), defaultAgentConfigs().agents, 'tribal-wars', 200).length === 360, 'pilot = 360 games');
  assert(planGames(scenarios, defaultAgentConfigs().agents, 'tribal-wars', 200).length === 9216, 'full = 9216 games');
});

await test('same seed → identical move sequence (seeded random agent); different seed differs', async () => {
  const spec = { game_id: 't', scenario: scenarios[3]!, swap: 0 as const, white: agent('baseline:random'), black: agent('baseline:random'), seed: 12345, ruleset: 'tribal-wars' as const };
  const a = await playGame(spec);
  const b = await playGame(spec);
  const c = await playGame({ ...spec, seed: 54321 });
  assert(a.game.termination_reason === 'no_legal_moves', a.game.error_msg);
  assert(JSON.stringify(a.actions) === JSON.stringify(b.actions), 'same seed must replay exactly');
  assert(JSON.stringify(a.trajectories.map((t) => t.board_fire_bitmask)) === JSON.stringify(b.trajectories.map((t) => t.board_fire_bitmask)), 'same fire history');
  assert(JSON.stringify(a.actions) !== JSON.stringify(c.actions), 'another seed should give another game');
});

await test('every research bot replays its exact game under a node budget (worker pool)', async () => {
  for (const bot of RESEARCH_BOTS) {
    const spec = {
      game_id: 'det',
      scenario: scenarios[17]!,
      swap: 0 as const,
      white: agent(bot.id, { node_budget: 600 }),
      black: agent('offline:heuristic'),
      seed: 99,
      ruleset: 'tribal-wars' as const,
    };
    const a = await playGame(spec);
    const b = await playGame(spec);
    assert(a.game.termination_reason === 'no_legal_moves', `${bot.id}: ${a.game.error_msg}`);
    assert(a.trajectories.every((t) => !t.fallback), `${bot.id} fell back`);
    assert(JSON.stringify(a.actions) === JSON.stringify(b.actions), `${bot.id}: move sequence differs between runs`);
    const nodes = a.trajectories.filter((t) => t.agent === spec.white.agent_id).map((t) => t.search_nodes);
    assert(nodes.every((n) => typeof n === 'number'), `${bot.id}: search_nodes must be numeric`);
  }
});

// ---------------------------------------------------------------------------
console.log('Standard Amazons ruleset');

await test('burnOriginSquare=false: origin stays empty, +1 fire per turn, engine = FastBoard', () => {
  const s0 = createStateFromBoard(scenarioBoard(scenarios[0]!), ['P1', 'P2'], 'P1', 4, false);
  assert(s0.burnOriginSquare === false, 'flag stored');
  const tw = createStateFromBoard(scenarioBoard(scenarios[0]!), ['P1', 'P2']);
  assert(!('burnOriginSquare' in tw), 'Tribal Wars states stay unchanged');
  let s = s0;
  const rnd = mulberry32(3);
  let turns = 0;
  while (s.status === 'PLAYING') {
    const acts = getValidActions(s);
    const fb = FastBoard.fromState(s);
    assert(fb.allActions(slotOf(s.currentPlayer)).length === acts.length, `turn ${turns}: FastBoard ${fb.allActions(slotOf(s.currentPlayer)).length} vs engine ${acts.length}`);
    assert(legalActionCount(fb, slotOf(s.currentPlayer)) === acts.length, 'legalActionCount');
    const pairs = new Set(acts.map((x) => `${x.from.row},${x.from.col}>${x.to.row},${x.to.col}`)).size;
    assert(fb.movePairs(slotOf(s.currentPlayer)).length === pairs, `turn ${turns}: movePairs ${fb.movePairs(slotOf(s.currentPlayer)).length} vs ${pairs}`);
    const a = acts[Math.floor(rnd() * acts.length)]!;
    const fireBefore = s.board.flat().filter((c) => c === 'FIRE').length;
    const next = applyAction(s, a);
    assert(next.board[a.from.row]![a.from.col] === 'EMPTY' || (a.shoot.row === a.from.row && a.shoot.col === a.from.col), 'origin must stay empty');
    assert(next.board.flat().filter((c) => c === 'FIRE').length === fireBefore + 1, 'exactly one new fire square');
    s = next;
    turns++;
  }
  assert(s.winner !== null && turns > 40, `standard game should be longer (${turns} turns)`);
  // A totem with a single empty neighbour can move there and shoot back (impossible with the trail).
  const b: Cell[][] = createEmptyBoard(6);
  for (let r = 0; r < 6; r++) for (let c = 0; c < 6; c++) b[r]![c] = 'FIRE';
  b[0]![0] = 'P1';
  b[0]![1] = 'EMPTY';
  b[5]![5] = 'P2';
  b[5]![4] = 'EMPTY';
  b[4]![4] = 'EMPTY';
  assert(!hasValidAction(b, 'P1', true) && hasValidAction(b, 'P1', false), 'shot back to the vacated square');
  const g = createGame({ boardSize: 10, playerCount: 2, piecesPerPlayer: 4, placementMode: 'RANDOM', burnOriginSquare: false }, mulberry32(1));
  assert(g.burnOriginSquare === false, 'createGame passes the flag through');
});

await test('research bots play a full standard-amazons benchmark game without fallbacks', async () => {
  const r = await playGame({
    game_id: 'std',
    scenario: scenarios[40]!,
    swap: 0,
    white: agent('research:guo-phased-uct', { node_budget: 800 }),
    black: agent('research:arrow-lsg', { node_budget: 800 }),
    seed: 1,
    ruleset: 'standard-amazons',
  });
  assert(r.game.termination_reason === 'no_legal_moves', r.game.error_msg);
  assert(r.trajectories.every((t) => !t.fallback), `fallbacks: ${r.game.error_msg}`);
  const s0 = initialState(scenarios[40]!, 'standard-amazons');
  assert(s0.burnOriginSquare === false, 'initial state uses the ruleset');
  // Fire grows by exactly 1 per turn.
  assert(Math.round(r.game.fire_coverage_final * 100) === r.game.total_turns, `fire ${r.game.fire_coverage_final} vs ${r.game.total_turns} turns`);
});

// ---------------------------------------------------------------------------
console.log('Stats, ablations, clock, resume');

await test('runResearchTurn returns structured thinkTimeMs / simulations / searchNodes', async () => {
  const st = initialState(scenarios[5]!, 'tribal-wars');
  const mcts = await runResearchTurn(st, 'research:mg-peo-mcts', 150);
  assert(mcts.decision !== null && typeof mcts.thinkTimeMs === 'number', 'decision + thinkTimeMs');
  assert(typeof mcts.simulations === 'number' && mcts.simulations > 0, `MCTS simulations ${mcts.simulations}`);
  assert(typeof mcts.searchNodes === 'number' && mcts.searchNodes > 0, 'MCTS nodes');
  const ab = await runResearchTurn(st, 'research:arrow-lsg', 150);
  assert(ab.simulations === null && typeof ab.searchNodes === 'number' && ab.searchNodes > 0, `alpha-beta stats ${ab.simulations}/${ab.searchNodes}`);
});

await test('worker pool: MAX_CONCURRENT_BOT_WORKERS limit, FIFO queue order, BOT_QUEUE_LIMIT overflow -> fallback', async () => {
  const before = researchPoolStats();
  assert(before.limit === 2, `default pool limit ${before.limit} (MAX_CONCURRENT_BOT_WORKERS default 2)`);
  try {
    setResearchPoolSize(1);
    setResearchQueueLimit(2);
    const st = initialState(scenarios[5]!, 'tribal-wars');
    const order: number[] = [];
    let maxBusy = 0;
    const jobs = [0, 1, 2].map((i) =>
      runResearchTurn(st, 'research:arrow-lsg', 120).then((r) => {
        order.push(i);
        return r;
      }),
    );
    const stats = researchPoolStats();
    maxBusy = Math.max(maxBusy, stats.busy);
    assert(stats.queued === 2 && stats.limit === 1, `queued ${stats.queued}, limit ${stats.limit}`);
    const overflow = await runResearchTurn(st, 'research:arrow-lsg', 120); // queue already holds 2
    assert(overflow.decision === null && overflow.error === 'server busy (bot queue full)', `overflow: ${overflow.error}`);
    const results = await Promise.all(jobs);
    assert(results.every((r) => r.decision !== null), 'queued turn lost');
    assert(JSON.stringify(order) === '[0,1,2]', `not FIFO: ${order.join(',')}`);
    assert(maxBusy <= 1 && researchPoolStats().size <= 1, 'pool exceeded its limit');
  } finally {
    setResearchPoolSize(before.limit);
    setResearchQueueLimit(before.queueLimit);
  }
});

await test('ablation flags: parsing, validation and effect on the bots', () => {
  const file = parseAgentConfigs({
    agents: [
      { bot_id: 'research:guo-phased-uct' },
      { agent_id: 'guo-nobook', bot_id: 'research:guo-phased-uct', flags: { disableOpeningBook: true } },
      { agent_id: 'mg-flat', bot_id: 'research:mg-peo-mcts', flags: { disableMoveGroups: true }, node_budget: 500 },
    ],
  });
  assert(file.agents[1]!.flags.disableOpeningBook && !file.agents[1]!.flags.disableMoveGroups, 'flags parsed');
  assert(file.agents[2]!.node_budget === 500, 'node budget parsed');
  for (const bad of [{ agents: [{ bot_id: 'research:nope' }, { bot_id: 'offline:heuristic' }] }, { agents: [{ bot_id: 'offline:heuristic', flags: { disableEverything: true } }, { bot_id: 'baseline:random' }] }]) {
    let threw = false;
    try {
      parseAgentConfigs(bad);
    } catch {
      threw = true;
    }
    assert(threw, `must reject ${JSON.stringify(bad)}`);
  }
  const st = initialState(scenarios[9]!, 'tribal-wars');
  const book = runResearchBot(st, 'research:guo-phased-uct', 200);
  const noBook = runResearchBot(st, 'research:guo-phased-uct', 200, { options: { disableOpeningBook: true } });
  assert(book.reasoning.includes('Opening book') && !noBook.reasoning.includes('Opening book'), 'opening book switch');
  const flat = runResearchBot(st, 'research:mg-peo-mcts', 200, { options: { disableMoveGroups: true } });
  assert(flat.modelUsed === 'research:mg-peo-mcts' && flat.reasoning.startsWith('Flat UCT'), `flat MCTS: ${flat.reasoning}`);
  const lib = runResearchBot(st, 'research:campya-liberty-mc', 200, { options: { disableLibertyRule: true, disableMoveGroups: true } });
  assert(lib.modelUsed === 'research:campya-liberty-mc' && lib.reasoning.includes('liberty rule disabled'), lib.reasoning);
  const enc = runResearchBot(st, 'research:amazong-guard', 200, { options: { disableEnclosureMalus: true } });
  assert(enc.modelUsed === 'research:amazong-guard' && enc.reasoning.includes('enclosure malus disabled'), enc.reasoning);
  const tds = runResearchBot(st, 'research:tds-endgame', 200, { options: { disableMoveGroups: true } });
  assert(tds.modelUsed === 'research:tds-endgame', tds.reasoning);
});

await test('node-budget clock: expires on nodes, sub-clocks share the budget', () => {
  const c = Clock.fromBudget(60_000, 100);
  assert(!c.expired(), 'fresh');
  const sub = c.slice(0.5);
  assert(sub.nodeLimit === 50, `slice limit ${sub.nodeLimit}`);
  sub.nodes = 50;
  assert(sub.expired() && !c.expired() && c.totalNodes() === 50, 'sub-clock nodes count for the parent');
  c.nodes = 50;
  assert(c.expired() && c.remaining() === 0, 'parent expired at 100 nodes');
  assert(!Clock.fromBudget(60_000).expired(), 'no node limit by default');
});

await test('runner: 7 output files, zero missing fields, automatic resume', async () => {
  const root = mkdtempSync(path.join(os.tmpdir(), 'tw-bench-'));
  try {
    const agentsFile = path.join(root, 'agents.json');
    writeFileSync(agentsFile, JSON.stringify({ agents: [{ bot_id: 'offline:heuristic' }, { bot_id: 'baseline:random' }, { agent_id: 'random-2', bot_id: 'baseline:random' }] }));
    const base = { mode: 'pilot' as const, scenarios: 2, ruleset: 'tribal-wars' as const, concurrency: 2, botBudgetMs: 200, nodeBudget: null, agentsFile, outRoot: root, maxTurns: 200, quiet: true };
    const first = await runBenchmark({ ...base, limitGames: 5 });
    assert(first.planned === 12 && first.played === 5 && first.validation.ok, `first ${JSON.stringify(first)}`);
    // Simulate a crash mid-game: per-turn rows of a game that never reached games.csv.
    appendFileSync(path.join(first.dir, 'trajectories.jsonl'), JSON.stringify({ game_id: 'ghost', turn: 1 }) + '\n');
    appendFileSync(path.join(first.dir, 'spatial_metrics.csv'), 'ghost,0,white,0,0,0,0,0,0,false,,0,0\n');
    const second = await runBenchmark({ ...base, limitGames: null });
    assert(second.skipped === 5 && second.played === 7, `resume ${JSON.stringify({ s: second.skipped, p: second.played })}`);
    const report = validateOutputs(second.dir);
    assert(report.ok, report.issues.join('; '));
    assert(report.counts.games === 12 && report.counts.scenarios === 128, JSON.stringify(report.counts));
    assert(!readFileSync(path.join(second.dir, 'trajectories.jsonl'), 'utf8').includes('ghost'), 'ghost rows pruned');
    const cfg = JSON.parse(readFileSync(path.join(second.dir, 'experiment_config.json'), 'utf8')) as { runs: unknown[]; games_planned: number };
    assert(cfg.runs.length === 2 && cfg.games_planned === 12, 'run history');
    const third = await runBenchmark({ ...base, limitGames: null });
    assert(third.played === 0 && third.skipped === 12, 'nothing left to play');
    let threw = false;
    try {
      await runBenchmark({ ...base, ruleset: 'standard-amazons', version: path.basename(second.dir), limitGames: null });
    } catch {
      threw = true;
    }
    assert(threw, 'resuming with another ruleset must be refused');
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

await shutdownResearchWorkers();
console.log(`\n${passed} passed, ${failures.length} failed`);
if (failures.length > 0) {
  process.exitCode = 1;
  console.error(failures.join('\n'));
}
