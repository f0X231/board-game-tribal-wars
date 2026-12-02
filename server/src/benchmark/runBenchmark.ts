/**
 * General Mathematical Framework Benchmark Runner v1.0
 *
 *   npm run benchmark -- --pilot                      # 5 scenarios × 36 pairs × 2 colours = 360 games
 *   npm run benchmark -- --full --concurrency 4       # 128 × 36 × 2 = 9,216 games
 *   npm run benchmark -- --pilot --scenarios 1 --bot-budget-ms 200 --concurrency 4   # smoke check
 *
 * Options:
 *   --pilot | --full        scenario set (pilot = 5 evenly spread stratified scenarios; default --pilot)
 *   --scenarios N           override the number of scenarios (evenly spread over the 128)
 *   --ruleset R             tribal-wars (default; vacated square burns) | standard-amazons (arrow square only)
 *   --concurrency N         games played in parallel (= bot worker threads)                       (default 1)
 *   --bot-budget-ms MS      per-turn thinking budget for research bots, 100–5000                (default 3500)
 *   --node-budget N         per-turn search-node budget (deterministic searches)                 (default none)
 *   --agents FILE           custom agent_configs.json (ablations); default = the 9 research bots
 *   --version NAME          output folder under server/data/benchmark/   (default v1.0-<ruleset>-<pilot|full>)
 *   --out-root DIR          benchmark root folder                                (default server/data/benchmark)
 *   --max-turns N           safety cap per game                                                   (default 200)
 *   --limit-games N         only play the first N not-yet-completed games (debugging)
 *
 * Resume is automatic: games whose game_id is already in games.csv are skipped,
 * and partial rows of unfinished games are dropped from the per-turn files.
 */
import { appendFileSync, existsSync, readFileSync, writeFileSync } from 'node:fs';
import { mkdir } from 'node:fs/promises';
import { execFileSync } from 'node:child_process';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { parseArgs } from 'node:util';
import { DEFAULT_BOT_BUDGET_MS, HARD_CEILING_MS, clampBudget } from '../bots/index.js';
import { setResearchPoolSize, shutdownResearchWorkers } from '../bots/runner.js';
import { defaultAgentConfigs, loadAgentConfigs, type AgentConfig, type AgentConfigFile } from './agents.js';
import { DEFAULT_MAX_TURNS, RULESETS, playGame, type GameRow, type GameSpec, type Ruleset, type SpatialRow, type TrajectoryRecord } from './game.js';
import { PARTITION_THRESHOLD } from './graphMetrics.js';
import { deriveSeed } from './rng.js';
import { MASTER_SEED, SCENARIO_COUNT, generateScenarios, pickScenarios, scenariosToJsonl, type Scenario } from './scenarios.js';

export const BENCHMARK_VERSION = '1.0';
export const PILOT_SCENARIOS = 5;

export const GAMES_COLUMNS = [
  'game_id', 'scenario_id', 'swap', 'agent_white', 'agent_black', 'seed', 'winner',
  'total_turns', 'termination_reason', 'duration_ms', 'fire_coverage_final', 'error_msg',
] as const;
export const SPATIAL_COLUMNS = [
  'game_id', 'turn', 'player', 'fire_coverage_ratio', 'voronoi_queen_margin', 'voronoi_king_margin',
  'mobility_white', 'mobility_black', 'fiedler_value', 'is_partitioned', 'partition_turn', 'trapped_white', 'trapped_black',
] as const;
export const TRAJECTORY_KEYS = [
  'game_id', 'turn', 'player', 'agent', 'board_white', 'board_black', 'board_fire_bitmask', 'selected_action',
  'legal_actions_count', 'mobility_current', 'mobility_opponent', 'branching_factor', 'think_ms', 'simulations', 'search_nodes', 'fallback',
] as const;
/** Columns / keys that may legitimately be empty / null. */
const NULLABLE = new Set(['error_msg', 'partition_turn', 'simulations', 'search_nodes']);

export const OUTPUT_FILES = [
  'games.csv', 'trajectories.jsonl', 'spatial_metrics.csv', 'initial_scenarios.jsonl',
  'agent_configs.json', 'experiment_config.json', 'README.txt',
] as const;

/** `/server` package root, whether running from `src/` (tsx) or `dist/server/src/` (built). */
function serverRoot(): string {
  const here = path.dirname(fileURLToPath(import.meta.url));
  const distMarker = `${path.sep}dist${path.sep}`;
  const i = here.lastIndexOf(distMarker);
  return i >= 0 ? here.slice(0, i) : path.resolve(here, '..', '..');
}

export const DEFAULT_OUT_ROOT = path.join(serverRoot(), 'data', 'benchmark');

// ---------------------------------------------------------------------------
// CSV helpers
// ---------------------------------------------------------------------------

function csvCell(v: string | number | boolean | null): string {
  if (v === null) return '';
  let s = String(v);
  if (typeof v === 'string' && /^[=+\-@\t\r]/.test(s)) s = `'${s}`; // spreadsheet formula injection
  return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

export function csvLine(values: ReadonlyArray<string | number | boolean | null>): string {
  return values.map(csvCell).join(',') + '\n';
}

/** Minimal RFC-4180 line parser (quoted fields, doubled quotes). */
export function parseCsvLine(line: string): string[] {
  const out: string[] = [];
  let cur = '';
  let q = false;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i]!;
    if (q) {
      if (ch === '"' && line[i + 1] === '"') {
        cur += '"';
        i++;
      } else if (ch === '"') q = false;
      else cur += ch;
    } else if (ch === '"') q = true;
    else if (ch === ',') {
      out.push(cur);
      cur = '';
    } else cur += ch;
  }
  out.push(cur);
  return out;
}

const gameCsvLine = (g: GameRow) => csvLine(GAMES_COLUMNS.map((c) => g[c]));
const spatialCsvLine = (r: SpatialRow) => csvLine(SPATIAL_COLUMNS.map((c) => r[c]));

// ---------------------------------------------------------------------------
// Plan
// ---------------------------------------------------------------------------

export interface BenchmarkOptions {
  mode: 'pilot' | 'full';
  scenarios?: number;
  ruleset: Ruleset;
  concurrency: number;
  botBudgetMs: number;
  nodeBudget: number | null;
  agentsFile: string | null;
  version?: string;
  outRoot: string;
  maxTurns: number;
  limitGames: number | null;
  /** Echoed into experiment_config.json / README.txt. */
  command?: string;
  quiet?: boolean;
}

export function planGames(scenarios: ReadonlyArray<Scenario>, agents: ReadonlyArray<AgentConfig>, ruleset: Ruleset, maxTurns: number): GameSpec[] {
  const pairs: Array<[AgentConfig, AgentConfig]> = [];
  for (let i = 0; i < agents.length; i++) for (let j = i + 1; j < agents.length; j++) pairs.push([agents[i]!, agents[j]!]);
  const specs: GameSpec[] = [];
  for (const scenario of scenarios) {
    pairs.forEach(([a, b], p) => {
      for (const swap of [0, 1] as const) {
        specs.push({
          game_id: `${scenario.scenario_id}-p${String(p + 1).padStart(2, '0')}-sw${swap}`,
          scenario,
          swap,
          white: swap === 0 ? a : b,
          black: swap === 0 ? b : a,
          seed: deriveSeed(scenario.seed, p, swap),
          ruleset,
          maxTurns,
        });
      }
    });
  }
  return specs;
}

/** Fingerprint of everything that changes game outcomes (resume safety). */
function fingerprint(ruleset: Ruleset, agents: AgentConfigFile, maxTurns: number): string {
  return JSON.stringify({ ruleset, maxTurns, agents: agents.agents.map((a) => [a.agent_id, a.bot_id, a.budget_ms, a.node_budget, a.flags]) });
}

function gitCommit(): string | null {
  try {
    return execFileSync('git', ['rev-parse', 'HEAD'], { cwd: serverRoot(), stdio: ['ignore', 'pipe', 'ignore'] }).toString().trim();
  } catch {
    return null;
  }
}

/** game_ids already in games.csv. */
function completedGames(file: string): Set<string> {
  const done = new Set<string>();
  if (!existsSync(file)) return done;
  const lines = readFileSync(file, 'utf8').split('\n').slice(1);
  for (const l of lines) if (l.trim()) done.add(parseCsvLine(l)[0]!);
  return done;
}

/** Drops per-turn rows of games that never reached games.csv (interrupted run). Returns rows removed. */
function pruneUnfinished(dir: string, done: Set<string>): number {
  let removed = 0;
  const tFile = path.join(dir, 'trajectories.jsonl');
  if (existsSync(tFile)) {
    const lines = readFileSync(tFile, 'utf8').split('\n').filter((l) => l.trim());
    const keep = lines.filter((l) => done.has((JSON.parse(l) as { game_id: string }).game_id));
    if (keep.length !== lines.length) {
      removed += lines.length - keep.length;
      writeFileSync(tFile, keep.map((l) => l + '\n').join(''));
    }
  }
  const sFile = path.join(dir, 'spatial_metrics.csv');
  if (existsSync(sFile)) {
    const [header, ...lines] = readFileSync(sFile, 'utf8').split('\n').filter((l) => l.trim());
    const keep = lines.filter((l) => done.has(parseCsvLine(l)[0]!));
    if (keep.length !== lines.length) {
      removed += lines.length - keep.length;
      writeFileSync(sFile, [header, ...keep].map((l) => l + '\n').join(''));
    }
  }
  return removed;
}

// ---------------------------------------------------------------------------
// Output validation ("zero missing fields")
// ---------------------------------------------------------------------------

export interface ValidationReport {
  ok: boolean;
  issues: string[];
  counts: { games: number; trajectories: number; spatial: number; scenarios: number };
}

export function validateOutputs(dir: string): ValidationReport {
  const issues: string[] = [];
  const counts = { games: 0, trajectories: 0, spatial: 0, scenarios: 0 };
  for (const f of OUTPUT_FILES) if (!existsSync(path.join(dir, f))) issues.push(`missing file ${f}`);
  const checkCsv = (file: string, columns: ReadonlyArray<string>, key: 'games' | 'spatial') => {
    const p = path.join(dir, file);
    if (!existsSync(p)) return;
    const [header, ...rows] = readFileSync(p, 'utf8').split('\n').filter((l) => l.length > 0);
    if (header !== columns.join(',')) issues.push(`${file}: header mismatch`);
    rows.forEach((l, i) => {
      const cells = parseCsvLine(l);
      if (cells.length !== columns.length) issues.push(`${file} row ${i + 2}: ${cells.length} fields (expected ${columns.length})`);
      columns.forEach((c, k) => {
        if (!NULLABLE.has(c) && (cells[k] ?? '') === '') issues.push(`${file} row ${i + 2}: empty ${c}`);
      });
    });
    counts[key] = rows.length;
  };
  checkCsv('games.csv', GAMES_COLUMNS, 'games');
  checkCsv('spatial_metrics.csv', SPATIAL_COLUMNS, 'spatial');
  const tFile = path.join(dir, 'trajectories.jsonl');
  if (existsSync(tFile)) {
    readFileSync(tFile, 'utf8').split('\n').filter((l) => l.trim()).forEach((l, i) => {
      const rec = JSON.parse(l) as Record<string, unknown>;
      for (const k of TRAJECTORY_KEYS) {
        if (!(k in rec)) issues.push(`trajectories.jsonl line ${i + 1}: missing ${k}`);
        else if (rec[k] === null && !NULLABLE.has(k)) issues.push(`trajectories.jsonl line ${i + 1}: null ${k}`);
      }
      counts.trajectories++;
    });
  }
  const sc = path.join(dir, 'initial_scenarios.jsonl');
  if (existsSync(sc)) counts.scenarios = readFileSync(sc, 'utf8').split('\n').filter((l) => l.trim()).length;
  // Cross-file consistency: every game has turn rows equal to total_turns (+1 spatial row for turn 0).
  const gFile = path.join(dir, 'games.csv');
  if (existsSync(gFile) && existsSync(tFile) && existsSync(path.join(dir, 'spatial_metrics.csv'))) {
    const tCount = new Map<string, number>();
    readFileSync(tFile, 'utf8').split('\n').filter((l) => l.trim()).forEach((l) => {
      const id = (JSON.parse(l) as { game_id: string }).game_id;
      tCount.set(id, (tCount.get(id) ?? 0) + 1);
    });
    const sCount = new Map<string, number>();
    readFileSync(path.join(dir, 'spatial_metrics.csv'), 'utf8').split('\n').slice(1).filter((l) => l.trim()).forEach((l) => {
      const id = parseCsvLine(l)[0]!;
      sCount.set(id, (sCount.get(id) ?? 0) + 1);
    });
    readFileSync(gFile, 'utf8').split('\n').slice(1).filter((l) => l.trim()).forEach((l) => {
      const c = parseCsvLine(l);
      const id = c[0]!;
      const turns = Number(c[7]);
      if ((tCount.get(id) ?? 0) !== turns) issues.push(`${id}: ${tCount.get(id) ?? 0} trajectory rows for ${turns} turns`);
      if ((sCount.get(id) ?? 0) !== turns + 1) issues.push(`${id}: ${sCount.get(id) ?? 0} spatial rows for ${turns} turns (+1 initial)`);
    });
  }
  return { ok: issues.length === 0, issues: issues.slice(0, 50), counts };
}

// ---------------------------------------------------------------------------
// README
// ---------------------------------------------------------------------------

function readme(cfg: { version: string; ruleset: Ruleset; mode: string; scenarios: number; agents: number; games: number; command: string; budget: number; nodeBudget: number | null }): string {
  const pairs = (cfg.agents * (cfg.agents - 1)) / 2;
  return `TRIBAL WARS — GENERAL MATHEMATICAL FRAMEWORK BENCHMARK v${BENCHMARK_VERSION}
Output folder: ${cfg.version}
Ruleset: ${cfg.ruleset}${cfg.ruleset === 'standard-amazons' ? ' (fire only on the arrow square; burnOriginSquare = false)' : ' (vacated square + arrow square burn; burnOriginSquare = true)'}
Mode: ${cfg.mode} — ${cfg.scenarios} scenario(s) x ${pairs} agent pairs x 2 colour swaps = ${cfg.games} games

SETUP
  Board 10x10, 2 players, 4 totems each, no draft (fixed scenario positions).
  White = P1 (moves first), Black = P2. A turn = Queen move -> (fire trail) -> Queen arrow.
  A side that cannot complete a turn when it is to move loses (termination_reason = no_legal_moves).
  swap = 0: the first agent of the pair plays White; swap = 1: colours exchanged on the same scenario.
  Research bots: ${cfg.budget} ms per turn (hard ceiling ${HARD_CEILING_MS} ms)${cfg.nodeBudget ? `, node budget ${cfg.nodeBudget}` : ''}; a bot that misses
  the ceiling or errors is replaced for that turn by offline:heuristic (trajectory fallback = true, error_msg).
  Squares use algebraic notation: file a..j = column 0..9, rank 1..10 = row 0..9 (a1 = row 0, col 0).

FILES
1. games.csv — one row per finished game
   game_id              <scenario_id>-p<pair #>-sw<swap>
   scenario_id          s001..s128 (initial_scenarios.jsonl)
   swap                 0 | 1
   agent_white/black    agent_id from agent_configs.json
   seed                 game seed = deriveSeed(scenario seed, pair index, swap) (stochastic agents only)
   winner               white | black | none (none = error or max_turns)
   total_turns          completed battle turns
   termination_reason   no_legal_moves | max_turns | error
   duration_ms          wall-clock time of the game
   fire_coverage_final  FIRE squares / 100 after the last turn
   error_msg            empty, or turn-level fallbacks / the error that ended the game

2. trajectories.jsonl — one JSON object per turn (state BEFORE the action)
   game_id, turn (1-based), player (white|black), agent
   board_white, board_black   sorted algebraic squares of each side's totems
   board_fire_bitmask         "0x" + 25 hex digits: bit (row*10 + col) set = FIRE (big-endian hex)
   selected_action            {from, to, shoot} algebraic squares
   legal_actions_count        exact number of complete legal turns (move x arrow) for the mover
   mobility_current           mover's Queen mobility: sum over its totems of reachable empty squares
   mobility_opponent          the same for the opponent
   branching_factor           movement pairs (from, to) that leave >= 1 arrow (move-group layer-1 branching)
   think_ms                   decision wall-clock time (worker round trip; excludes pool queueing)
   simulations                Monte-Carlo playouts (MCTS bots), null for non-MCTS decisions
   search_nodes               search nodes visited (alpha-beta nodes / MCTS iterations / fill nodes), null for non-search agents
   fallback                   true if the heuristic decided instead of the agent

3. spatial_metrics.csv — one row per position: turn 0 = initial position, turn t = after turn t
   player                     side that just moved (turn 0: side to move)
   fire_coverage_ratio        FIRE squares / 100
   voronoi_queen_margin       empty squares strictly closer (Queen-move distance) to White minus those closer to Black
   voronoi_king_margin        the same with King-move distance
   mobility_white/black       Queen mobility (see above)
   fiedler_value              lambda_2 of the unnormalized Laplacian L = D - A of the empty-cell Queen graph
                              (vertices = EMPTY squares; edge = direct unobstructed Queen slide); 0 if disconnected.
                              Cyclic Jacobi eigensolver; rounded to 1e-9.
   is_partitioned             fiedler_value < ${PARTITION_THRESHOLD}
   partition_turn             first turn of this game with is_partitioned = true (empty before that)
   trapped_white/black        totems with no Queen move

4. initial_scenarios.jsonl — the 128 stratified scenarios (all of them, even for pilot runs)
   seed alone regenerates board_white / board_black: mulberry32(seed), 4 white then 4 black squares,
   uniform over unused squares (index = floor(r * 100), row = index / 10, col = index % 10).
   Candidate seeds: deriveSeed(${MASTER_SEED}, k). Strata = median splits of centroid_distance (C),
   pairwise_spread (S, convex-hull area proxy) and symmetry_index (Y) -> 8 strata x 16 scenarios.

5. agent_configs.json — agents (bot_id, budget_ms, node_budget, ablation flags:
   disableOpeningBook, disableLibertyRule, disableEnclosureMalus, disableMoveGroups)
6. experiment_config.json — run parameters, environment, git commit, run history (resumes)
7. README.txt — this file

REPRODUCTION (from /server)
  ${cfg.command}
  Pilot sign-off (360 games):   npm run benchmark -- --pilot --concurrency 4
  Full benchmark (9,216 games): npm run benchmark -- --full --concurrency 4
  Standard Amazons validation:  npm run benchmark -- --pilot --ruleset standard-amazons
  Ablations:                    npm run benchmark -- --pilot --agents my_agents.json --version v1.0-ablation
  Bit-exact replays:            add --node-budget N (searches stop on nodes, not time; keep --bot-budget-ms high
                                enough that the node budget binds first)
  Re-running the same command resumes: finished game_ids in games.csv are skipped.

NOTES
  Time-budgeted searches depend on CPU speed and load; keep --concurrency below the number of physical cores
  and compare think_ms / search_nodes across runs. Scenario generation and game seeds are fully deterministic.
`;
}

// ---------------------------------------------------------------------------
// Runner
// ---------------------------------------------------------------------------

export interface BenchmarkSummary {
  dir: string;
  planned: number;
  skipped: number;
  played: number;
  errors: number;
  validation: ValidationReport;
}

export async function runBenchmark(opts: BenchmarkOptions): Promise<BenchmarkSummary> {
  const log = (s: string) => {
    if (!opts.quiet) console.log(s);
  };
  const version = opts.version ?? `v${BENCHMARK_VERSION}-${opts.ruleset}-${opts.mode}`;
  if (!/^[A-Za-z0-9._-]{1,80}$/.test(version)) throw new Error(`--version "${version}" may only use letters, digits, . _ -`);
  const dir = path.join(opts.outRoot, version);
  await mkdir(dir, { recursive: true });

  // Scenarios (canonical copy + run copy).
  const all = generateScenarios();
  const jsonl = scenariosToJsonl(all);
  writeFileSync(path.join(opts.outRoot, 'initial_scenarios.jsonl'), jsonl);
  writeFileSync(path.join(dir, 'initial_scenarios.jsonl'), jsonl);
  const count = opts.scenarios ?? (opts.mode === 'full' ? SCENARIO_COUNT : PILOT_SCENARIOS);
  const scenarios = pickScenarios(all, count);

  // Agents.
  const agents: AgentConfigFile = opts.agentsFile ? await loadAgentConfigs(opts.agentsFile) : defaultAgentConfigs(opts.botBudgetMs, opts.nodeBudget);
  const configFile = path.join(dir, 'experiment_config.json');
  const fp = fingerprint(opts.ruleset, agents, opts.maxTurns);
  type Run = { started_at: string; finished_at: string | null; command: string; games_played: number; games_skipped: number };
  let runs: Run[] = [];
  if (existsSync(configFile)) {
    const prev = JSON.parse(readFileSync(configFile, 'utf8')) as { fingerprint?: string; runs?: Run[] };
    if (prev.fingerprint && prev.fingerprint !== fp) {
      throw new Error(`${configFile} was produced with a different ruleset / agent configuration; use another --version to start a new benchmark.`);
    }
    runs = prev.runs ?? [];
  }
  writeFileSync(path.join(dir, 'agent_configs.json'), JSON.stringify(agents, null, 2) + '\n');

  const specs = planGames(scenarios, agents.agents, opts.ruleset, opts.maxTurns);
  const gamesFile = path.join(dir, 'games.csv');
  const trajFile = path.join(dir, 'trajectories.jsonl');
  const spatialFile = path.join(dir, 'spatial_metrics.csv');
  if (!existsSync(gamesFile)) writeFileSync(gamesFile, GAMES_COLUMNS.join(',') + '\n');
  if (!existsSync(spatialFile)) writeFileSync(spatialFile, SPATIAL_COLUMNS.join(',') + '\n');
  if (!existsSync(trajFile)) writeFileSync(trajFile, '');
  const done = completedGames(gamesFile);
  const pruned = pruneUnfinished(dir, done);
  if (pruned > 0) log(`Resume: dropped ${pruned} per-turn row(s) of unfinished games.`);
  let todo = specs.filter((s) => !done.has(s.game_id));
  const skipped = specs.length - todo.length;
  if (opts.limitGames !== null) todo = todo.slice(0, opts.limitGames);

  const command = opts.command ?? 'npm run benchmark';
  const run: Run = { started_at: new Date().toISOString(), finished_at: null, command, games_played: 0, games_skipped: skipped };
  runs.push(run);
  const writeConfig = () => {
    const pairs = (agents.agents.length * (agents.agents.length - 1)) / 2;
    const cfg = {
      benchmark: 'General Mathematical Framework Benchmark Runner',
      benchmark_version: BENCHMARK_VERSION,
      version,
      mode: opts.mode,
      ruleset: opts.ruleset,
      burn_origin_square: opts.ruleset === 'tribal-wars',
      board_size: 10,
      players: 2,
      pieces_per_side: 4,
      first_mover: 'white',
      master_seed: MASTER_SEED,
      scenario_ids: scenarios.map((s) => s.scenario_id),
      agents: agents.agents.map((a) => a.agent_id),
      pairs,
      colour_swaps: 2,
      games_planned: specs.length,
      bot_budget_ms: opts.botBudgetMs,
      node_budget: opts.nodeBudget,
      hard_ceiling_ms: HARD_CEILING_MS,
      concurrency: opts.concurrency,
      max_turns: opts.maxTurns,
      partition_threshold: PARTITION_THRESHOLD,
      fingerprint: fp,
      environment: {
        node: process.version,
        platform: `${process.platform}-${process.arch}`,
        cpus: os.cpus().length,
        cpu_model: os.cpus()[0]?.model ?? null,
        git_commit: gitCommit(),
      },
      runs,
    };
    writeFileSync(configFile, JSON.stringify(cfg, null, 2) + '\n');
  };
  writeConfig();
  writeFileSync(
    path.join(dir, 'README.txt'),
    readme({ version, ruleset: opts.ruleset, mode: opts.mode, scenarios: scenarios.length, agents: agents.agents.length, games: specs.length, command, budget: opts.botBudgetMs, nodeBudget: opts.nodeBudget }),
  );

  log(`Benchmark ${version}: ${scenarios.length} scenario(s) × ${agents.agents.length} agents → ${specs.length} games (${skipped} already done, ${todo.length} to play, concurrency ${opts.concurrency})`);
  log(`Output: ${dir}`);

  setResearchPoolSize(opts.concurrency);
  let next = 0;
  let played = 0;
  let errors = 0;
  const started = performance.now();
  const worker = async () => {
    for (;;) {
      const spec = todo[next++];
      if (!spec) return;
      const r = await playGame(spec);
      // Synchronous appends: per-turn rows first, games.csv last (= commit marker for resume).
      appendFileSync(trajFile, r.trajectories.map((t: TrajectoryRecord) => JSON.stringify(t) + '\n').join(''));
      appendFileSync(spatialFile, r.spatial.map(spatialCsvLine).join(''));
      appendFileSync(gamesFile, gameCsvLine(r.game));
      played++;
      run.games_played = played;
      if (r.game.termination_reason === 'error') errors++;
      const eta = ((performance.now() - started) / played) * (todo.length - played) / 1000;
      log(
        `[${played}/${todo.length}] ${r.game.game_id} ${r.game.agent_white} vs ${r.game.agent_black} → ${r.game.winner} ` +
          `(${r.game.total_turns} turns, ${(r.game.duration_ms / 1000).toFixed(1)} s, ${r.game.termination_reason}${r.game.error_msg ? ', ' + r.game.error_msg.slice(0, 80) : ''}) ETA ${Math.round(eta)} s`,
      );
      if (played % 10 === 0) writeConfig();
    }
  };
  await Promise.all(Array.from({ length: Math.max(1, opts.concurrency) }, worker));
  run.finished_at = new Date().toISOString();
  writeConfig();

  const validation = validateOutputs(dir);
  log(validation.ok ? `Validation OK: ${JSON.stringify(validation.counts)}` : `Validation FAILED:\n  ${validation.issues.join('\n  ')}`);
  return { dir, planned: specs.length, skipped, played, errors, validation };
}

// ---------------------------------------------------------------------------
// CLI
// ---------------------------------------------------------------------------

function intArg(name: string, v: string | undefined, min: number, max: number): number | undefined {
  if (v === undefined) return undefined;
  const n = Number(v);
  if (!Number.isInteger(n) || n < min || n > max) throw new Error(`--${name} must be an integer in ${min}..${max} (got "${v}").`);
  return n;
}

export function parseCli(argv: ReadonlyArray<string>): BenchmarkOptions {
  const { values } = parseArgs({
    args: [...argv],
    options: {
      pilot: { type: 'boolean' },
      full: { type: 'boolean' },
      scenarios: { type: 'string' },
      ruleset: { type: 'string' },
      concurrency: { type: 'string' },
      'bot-budget-ms': { type: 'string' },
      'node-budget': { type: 'string' },
      agents: { type: 'string' },
      version: { type: 'string' },
      'out-root': { type: 'string' },
      'max-turns': { type: 'string' },
      'limit-games': { type: 'string' },
    },
    strict: true,
  });
  if (values.pilot && values.full) throw new Error('Use either --pilot or --full.');
  const ruleset = (values.ruleset ?? 'tribal-wars') as Ruleset;
  if (!RULESETS.includes(ruleset)) throw new Error(`--ruleset must be one of ${RULESETS.join(', ')}.`);
  const opts: BenchmarkOptions = {
    mode: values.full ? 'full' : 'pilot',
    ruleset,
    concurrency: intArg('concurrency', values.concurrency, 1, 64) ?? 1,
    botBudgetMs: clampBudget(intArg('bot-budget-ms', values['bot-budget-ms'], 100, 5000) ?? DEFAULT_BOT_BUDGET_MS),
    nodeBudget: intArg('node-budget', values['node-budget'], 1, 1_000_000_000) ?? null,
    agentsFile: values.agents ? path.resolve(values.agents) : null,
    outRoot: values['out-root'] ? path.resolve(values['out-root']) : DEFAULT_OUT_ROOT,
    maxTurns: intArg('max-turns', values['max-turns'], 1, 10_000) ?? DEFAULT_MAX_TURNS,
    limitGames: intArg('limit-games', values['limit-games'], 1, 1_000_000) ?? null,
    command: ['npm run benchmark --', ...argv].join(' '),
  };
  const sc = intArg('scenarios', values.scenarios, 1, SCENARIO_COUNT);
  if (sc !== undefined) opts.scenarios = sc;
  if (values.version) opts.version = values.version;
  return opts;
}

const invokedDirectly = process.argv[1] !== undefined && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);
if (invokedDirectly) {
  try {
    const summary = await runBenchmark(parseCli(process.argv.slice(2)));
    console.log(`Done: ${summary.played} played, ${summary.skipped} skipped, ${summary.errors} error game(s).`);
    process.exitCode = summary.validation.ok ? 0 : 1;
  } catch (err) {
    console.error(err instanceof Error ? err.message : err);
    process.exitCode = 1;
  } finally {
    await shutdownResearchWorkers();
  }
}
