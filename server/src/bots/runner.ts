/**
 * Runs research bots in a small pool of worker threads with a hard per-turn
 * ceiling. If a worker misses the ceiling it is terminated and replaced, and
 * the caller gets `null` (→ heuristic fallback), so a turn never exceeds 5 s.
 */
import { Worker } from 'node:worker_threads';
import type { GameState } from '../../../shared/gameEngine.js';
import type { AiDecision } from '../../../shared/apiTypes.js';
import { HARD_CEILING_MS, clampBudget, runResearchBot, type ResearchRunOptions } from './index.js';
import type { BotJob } from './worker.js';

type Reply = { id: number; ok: true; decision: AiDecision } | { id: number; ok: false; error: string };

interface PoolWorker {
  worker: Worker;
  busy: boolean;
}

let poolSize = 2;
const pool: PoolWorker[] = [];
const waiting: Array<() => void> = [];
let nextId = 1;
let workersUnavailable = false;

/** Under tsx the sources are `.ts`; after `tsc` they are `.js`. */
function workerUrl(): URL {
  const ext = import.meta.url.endsWith('.ts') ? '.ts' : '.js';
  return new URL(`./worker${ext}`, import.meta.url);
}

/** Parent flags that make no sense for a worker module (e.g. from `node -e`). */
const WORKER_EXEC_ARGV = process.execArgv.filter((a) => !a.startsWith('--input-type') && a !== '-e' && a !== '--eval');
/** Set once any worker has answered; until then a crash means workers cannot run here. */
let workersProven = false;

function spawn(): PoolWorker {
  const w: PoolWorker = { worker: new Worker(workerUrl(), { execArgv: WORKER_EXEC_ARGV }), busy: false };
  w.worker.unref();
  return w;
}

async function acquire(): Promise<PoolWorker> {
  for (;;) {
    const free = pool.find((w) => !w.busy);
    if (free) {
      free.busy = true;
      return free;
    }
    if (pool.length < poolSize) {
      const w = spawn();
      w.busy = true;
      pool.push(w);
      return w;
    }
    await new Promise<void>((resolve) => waiting.push(resolve));
  }
}

function release(w: PoolWorker): void {
  w.busy = false;
  waiting.shift()?.();
}

function replace(w: PoolWorker): void {
  void w.worker.terminate();
  const i = pool.indexOf(w);
  if (i >= 0) pool.splice(i, 1);
  waiting.shift()?.();
}

/**
 * Sets the number of bot worker threads (default 2; the benchmark raises it to
 * its `--concurrency`). Shrinking only takes effect as idle workers retire.
 */
export function setResearchPoolSize(n: number): void {
  poolSize = Math.max(1, Math.min(64, Math.floor(n)));
  for (let i = 0; i < poolSize; i++) waiting.shift()?.();
}

export interface ResearchTurn {
  decision: AiDecision | null;
  /** Why `decision` is null (ceiling missed / worker error). */
  error: string | null;
  elapsedMs: number;
  /** Wall-clock think time of the decision (same as `elapsedMs`; excludes pool queue time). */
  thinkTimeMs: number;
  /** Monte-Carlo simulations of the search (MCTS bots), otherwise null. */
  simulations: number | null;
  /** Search nodes visited, null when no decision was returned. */
  searchNodes: number | null;
}

/** Completes a `ResearchTurn` with the structured stats carried by the decision. */
function turn(decision: AiDecision | null, error: string | null, elapsedMs: number): ResearchTurn {
  return {
    decision,
    error,
    elapsedMs,
    thinkTimeMs: elapsedMs,
    simulations: decision?.searchStats?.simulations ?? null,
    searchNodes: decision?.searchStats?.searchNodes ?? null,
  };
}

/**
 * Decides a research-bot turn. Queue time for a busy pool is not counted against
 * the ceiling; the search itself is limited to `budgetMs` and killed at 5000 ms.
 */
export async function runResearchTurn(state: GameState, botId: string, budgetMs: number, run: ResearchRunOptions = {}): Promise<ResearchTurn> {
  const budget = clampBudget(budgetMs);
  if (workersUnavailable) return inProcess(state, botId, budget, run);
  let w: PoolWorker;
  try {
    w = await acquire();
  } catch {
    workersUnavailable = true;
    return inProcess(state, botId, budget, run);
  }
  const started = performance.now();
  const id = nextId++;
  return new Promise<ResearchTurn>((resolve) => {
    let settled = false;
    const finish = (r: ResearchTurn, healthy: boolean) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      w.worker.off('message', onMessage);
      w.worker.off('error', onError);
      if (healthy) release(w);
      else replace(w);
      resolve(r);
    };
    const onMessage = (msg: Reply) => {
      if (msg.id !== id) return;
      const elapsedMs = performance.now() - started;
      workersProven = true;
      if (msg.ok) finish(turn(msg.decision, null, elapsedMs), true);
      else finish(turn(null, msg.error, elapsedMs), true);
    };
    const onError = (err: Error) => {
      if (!workersProven) {
        // Workers cannot start in this runtime: run research bots on the main thread from now on.
        workersUnavailable = true;
        console.warn(`[bots] worker threads unavailable (${err.message}); running research bots in-process`);
        settled = true;
        clearTimeout(timer);
        replace(w);
        resolve(inProcess(state, botId, budget, run));
        return;
      }
      finish(turn(null, `worker crashed: ${err.message}`, performance.now() - started), false);
    };
    const timer = setTimeout(
      () => finish(turn(null, `exceeded the ${HARD_CEILING_MS} ms ceiling`, performance.now() - started), false),
      HARD_CEILING_MS,
    );
    w.worker.on('message', onMessage);
    w.worker.on('error', onError);
    const job: BotJob = { id, state, botId, budgetMs: budget, run };
    w.worker.postMessage(job);
  });
}

/** Fallback when worker threads cannot start (e.g. unusual runtimes): run on the main thread. */
function inProcess(state: GameState, botId: string, budget: number, run: ResearchRunOptions): ResearchTurn {
  const started = performance.now();
  try {
    const decision = runResearchBot(state, botId, budget, run);
    return turn(decision, null, performance.now() - started);
  } catch (err) {
    return turn(null, err instanceof Error ? err.message : String(err), performance.now() - started);
  }
}

/** Stops all bot workers (tests / graceful shutdown). */
export async function shutdownResearchWorkers(): Promise<void> {
  await Promise.all(pool.splice(0).map((w) => w.worker.terminate()));
}
