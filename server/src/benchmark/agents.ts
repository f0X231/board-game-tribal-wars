/**
 * Benchmark agents (`agent_configs.json`) and their per-turn decision function.
 *
 * Agent kinds:
 *  - `research:<bot>`      — the 9 research bots (worker pool, time and optional node budget, ablation flags)
 *  - `offline:heuristic`   — deterministic 1-ply mobility heuristic (`/shared/aiBots.ts`)
 *  - `baseline:random`     — uniform legal action from a PRNG seeded by (game seed, turn)
 */
import { readFile } from 'node:fs/promises';
import { getValidActions, type GameState, type MoveAction } from '../../../shared/gameEngine.js';
import { heuristicAction } from '../../../shared/aiBots.js';
import { BOT_OPTION_KEYS, type BotOptions } from '../bots/common.js';
import { DEFAULT_BOT_BUDGET_MS, RESEARCH_BOTS, clampBudget, findResearchBot } from '../bots/index.js';
import { runResearchTurn } from '../bots/runner.js';
import { deriveSeed, mulberry32, randInt } from './rng.js';

export type AgentFlags = Record<(typeof BOT_OPTION_KEYS)[number], boolean>;

export interface AgentConfig {
  /** Unique short id used in games.csv (e.g. `guo-phased-uct` or `guo-phased-uct-nobook`). */
  agent_id: string;
  /** `research:<bot>`, `offline:heuristic` or `baseline:random`. */
  bot_id: string;
  label: string;
  paper: string | null;
  /** Wall-clock thinking budget per turn (100–5000 ms; research bots only). */
  budget_ms: number;
  /** Optional search-node budget per turn (deterministic search when it binds before the time budget). */
  node_budget: number | null;
  /** Ablation switches (Analysis 4); all `false` = the published algorithm. */
  flags: AgentFlags;
}

export interface AgentConfigFile {
  schema_version: 1;
  description: string;
  agents: AgentConfig[];
}

export const NON_RESEARCH_AGENTS = ['offline:heuristic', 'baseline:random'] as const;

export function defaultFlags(): AgentFlags {
  return { disableOpeningBook: false, disableLibertyRule: false, disableEnclosureMalus: false, disableMoveGroups: false };
}

const shortId = (botId: string) => botId.replace(/^research:/, '').replace(/[^A-Za-z0-9._-]/g, '-');

export function defaultAgentConfigs(budgetMs = DEFAULT_BOT_BUDGET_MS, nodeBudget: number | null = null): AgentConfigFile {
  return {
    schema_version: 1,
    description:
      'Benchmark agents. Every unique pair plays every scenario twice (colours swapped). ' +
      'Add entries with the same bot_id and different flags (and a new agent_id) for ablations.',
    agents: RESEARCH_BOTS.map((b) => ({
      agent_id: shortId(b.id),
      bot_id: b.id,
      label: b.label,
      paper: b.paper,
      budget_ms: clampBudget(budgetMs),
      node_budget: nodeBudget,
      flags: defaultFlags(),
    })),
  };
}

/** Validates and normalises an agent config file (missing flags default to `false`). */
export function parseAgentConfigs(raw: unknown): AgentConfigFile {
  if (typeof raw !== 'object' || raw === null || !Array.isArray((raw as { agents?: unknown }).agents)) {
    throw new Error('agent_configs.json must be an object with an "agents" array.');
  }
  const list = (raw as { agents: unknown[] }).agents;
  const seen = new Set<string>();
  const agents = list.map((entry, i): AgentConfig => {
    if (typeof entry !== 'object' || entry === null) throw new Error(`agents[${i}] must be an object.`);
    const e = entry as Record<string, unknown>;
    const botId = e.bot_id;
    if (typeof botId !== 'string') throw new Error(`agents[${i}].bot_id must be a string.`);
    const bot = findResearchBot(botId);
    if (!bot && !(NON_RESEARCH_AGENTS as ReadonlyArray<string>).includes(botId)) throw new Error(`agents[${i}]: unknown bot_id "${botId}".`);
    const agentId = typeof e.agent_id === 'string' && e.agent_id.trim() ? e.agent_id.trim() : shortId(botId);
    if (!/^[A-Za-z0-9._-]{1,64}$/.test(agentId)) throw new Error(`agents[${i}].agent_id "${agentId}" may only use letters, digits, . _ -`);
    if (seen.has(agentId)) throw new Error(`Duplicate agent_id "${agentId}".`);
    seen.add(agentId);
    const flags = defaultFlags();
    const rawFlags = e.flags;
    if (rawFlags !== undefined) {
      if (typeof rawFlags !== 'object' || rawFlags === null) throw new Error(`agents[${i}].flags must be an object.`);
      for (const [k, v] of Object.entries(rawFlags)) {
        if (!(BOT_OPTION_KEYS as ReadonlyArray<string>).includes(k)) throw new Error(`agents[${i}]: unknown flag "${k}" (known: ${BOT_OPTION_KEYS.join(', ')}).`);
        if (typeof v !== 'boolean') throw new Error(`agents[${i}].flags.${k} must be true/false.`);
        flags[k as keyof AgentFlags] = v;
      }
    }
    const nb = e.node_budget;
    if (nb !== undefined && nb !== null && (typeof nb !== 'number' || !Number.isInteger(nb) || nb < 1)) {
      throw new Error(`agents[${i}].node_budget must be a positive integer or null.`);
    }
    return {
      agent_id: agentId,
      bot_id: botId,
      label: typeof e.label === 'string' ? e.label : (bot?.label ?? botId),
      paper: typeof e.paper === 'string' ? e.paper : (bot?.paper ?? null),
      budget_ms: clampBudget(typeof e.budget_ms === 'number' ? e.budget_ms : DEFAULT_BOT_BUDGET_MS),
      node_budget: typeof nb === 'number' ? nb : null,
      flags,
    };
  });
  if (agents.length < 2) throw new Error('At least 2 agents are needed.');
  return {
    schema_version: 1,
    description: typeof (raw as { description?: unknown }).description === 'string' ? (raw as { description: string }).description : '',
    agents,
  };
}

export async function loadAgentConfigs(file: string): Promise<AgentConfigFile> {
  return parseAgentConfigs(JSON.parse(await readFile(file, 'utf8')) as unknown);
}

export interface AgentTurn {
  action: MoveAction;
  thinkMs: number;
  simulations: number | null;
  searchNodes: number | null;
  /** The agent failed (ceiling / crash / illegal) and the heuristic decided instead. */
  fallback: boolean;
  error: string | null;
}

function onlyTrue(flags: AgentFlags): BotOptions {
  const o: { -readonly [K in keyof BotOptions]: boolean } = {};
  for (const k of BOT_OPTION_KEYS) if (flags[k]) o[k] = true;
  return o;
}

function fallbackTurn(state: GameState, thinkMs: number, error: string): AgentTurn {
  const action = heuristicAction(state) ?? getValidActions(state)[0];
  if (!action) throw new Error('No legal action for the side to move.');
  return { action, thinkMs, simulations: null, searchNodes: null, fallback: true, error };
}

/** Decides one battle turn for `state.currentPlayer`. */
export async function decideTurn(agent: AgentConfig, state: GameState, gameSeed: number, turn: number): Promise<AgentTurn> {
  if (agent.bot_id === 'baseline:random') {
    const t0 = performance.now();
    const actions = getValidActions(state);
    const action = actions[randInt(mulberry32(deriveSeed(gameSeed, turn)), actions.length)];
    if (!action) throw new Error('No legal action for the side to move.');
    return { action, thinkMs: performance.now() - t0, simulations: null, searchNodes: null, fallback: false, error: null };
  }
  if (agent.bot_id === 'offline:heuristic') {
    const t0 = performance.now();
    const action = heuristicAction(state);
    if (!action) throw new Error('No legal action for the side to move.');
    return { action, thinkMs: performance.now() - t0, simulations: null, searchNodes: null, fallback: false, error: null };
  }
  const r = await runResearchTurn(state, agent.bot_id, agent.budget_ms, { options: onlyTrue(agent.flags), nodeBudget: agent.node_budget });
  if (!r.decision || r.decision.kind !== 'move') return fallbackTurn(state, r.thinkTimeMs, r.error ?? 'no decision');
  const fellBack = r.decision.modelUsed !== agent.bot_id;
  return {
    action: r.decision.move,
    thinkMs: r.thinkTimeMs,
    simulations: r.simulations,
    searchNodes: r.searchNodes,
    fallback: fellBack,
    error: fellBack ? r.decision.reasoning : null,
  };
}
