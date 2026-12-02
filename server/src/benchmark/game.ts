/**
 * Plays one benchmark game from a fixed scenario and returns every output row
 * (games.csv row, trajectories.jsonl records, spatial_metrics.csv rows).
 */
import { applyAction, createStateFromBoard, getPlayerPieces, validateAction, type GameState, type MoveAction } from '../../../shared/gameEngine.js';
import { toAlgebraic } from '../../../shared/telemetry.js';
import { decideTurn, type AgentConfig } from './agents.js';
import { encodeFireBitmask } from './graphMetrics.js';
import { scenarioBoard, type Scenario } from './scenarios.js';
import { BLACK, WHITE, colorOf, spatialMetrics, turnMetrics } from './spatial.js';

export type Ruleset = 'tribal-wars' | 'standard-amazons';
export const RULESETS: ReadonlyArray<Ruleset> = ['tribal-wars', 'standard-amazons'];
/** Safety cap; a 10x10 game burns ≥ 1 square per turn, so it can never be reached normally. */
export const DEFAULT_MAX_TURNS = 200;

export type TerminationReason = 'no_legal_moves' | 'max_turns' | 'error';

export interface GameSpec {
  game_id: string;
  scenario: Scenario;
  swap: 0 | 1;
  white: AgentConfig;
  black: AgentConfig;
  seed: number;
  ruleset: Ruleset;
  maxTurns?: number;
}

export interface GameRow {
  game_id: string;
  scenario_id: string;
  swap: number;
  agent_white: string;
  agent_black: string;
  seed: number;
  winner: 'white' | 'black' | 'none';
  total_turns: number;
  termination_reason: TerminationReason;
  duration_ms: number;
  fire_coverage_final: number;
  error_msg: string;
}

export interface TrajectoryRecord {
  game_id: string;
  turn: number;
  player: 'white' | 'black';
  agent: string;
  /** Position BEFORE `selected_action` (algebraic squares, sorted). */
  board_white: string[];
  board_black: string[];
  board_fire_bitmask: string;
  selected_action: { from: string; to: string; shoot: string };
  legal_actions_count: number;
  mobility_current: number;
  mobility_opponent: number;
  branching_factor: number;
  think_ms: number;
  simulations: number | null;
  search_nodes: number | null;
  fallback: boolean;
}

export interface SpatialRow {
  game_id: string;
  turn: number;
  player: 'white' | 'black';
  fire_coverage_ratio: number;
  voronoi_queen_margin: number;
  voronoi_king_margin: number;
  mobility_white: number;
  mobility_black: number;
  fiedler_value: number;
  is_partitioned: boolean;
  partition_turn: number | null;
  trapped_white: number;
  trapped_black: number;
}

export interface GameResult {
  game: GameRow;
  trajectories: TrajectoryRecord[];
  spatial: SpatialRow[];
  /** Full action sequence (reproducibility checks). */
  actions: MoveAction[];
}

const squares = (state: GameState, p: typeof WHITE) => getPlayerPieces(state.board, p).map(toAlgebraic).sort();

export function initialState(scenario: Scenario, ruleset: Ruleset): GameState {
  return createStateFromBoard(scenarioBoard(scenario), [WHITE, BLACK], WHITE, scenario.pieces_per_side, ruleset === 'tribal-wars');
}

export async function playGame(spec: GameSpec): Promise<GameResult> {
  const started = performance.now();
  const maxTurns = spec.maxTurns ?? DEFAULT_MAX_TURNS;
  const trajectories: TrajectoryRecord[] = [];
  const spatial: SpatialRow[] = [];
  const actions: MoveAction[] = [];
  const errors: string[] = [];
  let partitionTurn: number | null = null;
  let termination: TerminationReason = 'no_legal_moves';
  let state = initialState(spec.scenario, spec.ruleset);

  const recordSpatial = (s: GameState, turn: number, player: 'white' | 'black') => {
    const m = spatialMetrics(s);
    if (m.is_partitioned && partitionTurn === null) partitionTurn = turn;
    spatial.push({ game_id: spec.game_id, turn, player, ...m, partition_turn: partitionTurn });
  };
  recordSpatial(state, 0, colorOf(state.currentPlayer));

  try {
    while (state.status === 'PLAYING') {
      if (state.turnNumber >= maxTurns) {
        termination = 'max_turns';
        break;
      }
      const mover = state.currentPlayer;
      const agent = mover === WHITE ? spec.white : spec.black;
      const turn = state.turnNumber + 1;
      const before = turnMetrics(state);
      const t = await decideTurn(agent, state, spec.seed, turn);
      if (t.error) errors.push(`turn ${turn} (${agent.agent_id}): ${t.error}`);
      const illegal = validateAction(state, t.action);
      if (illegal !== null) throw new Error(`turn ${turn} (${agent.agent_id}) illegal action: ${illegal}`);
      trajectories.push({
        game_id: spec.game_id,
        turn,
        player: colorOf(mover),
        agent: agent.agent_id,
        board_white: squares(state, WHITE),
        board_black: squares(state, BLACK),
        board_fire_bitmask: encodeFireBitmask(state.board),
        selected_action: { from: toAlgebraic(t.action.from), to: toAlgebraic(t.action.to), shoot: toAlgebraic(t.action.shoot) },
        ...before,
        think_ms: Math.round(t.thinkMs * 10) / 10,
        simulations: t.simulations,
        search_nodes: t.searchNodes,
        fallback: t.fallback,
      });
      actions.push(t.action);
      state = applyAction(state, t.action);
      recordSpatial(state, turn, colorOf(mover));
    }
  } catch (err) {
    termination = 'error';
    errors.push(err instanceof Error ? err.message : String(err));
  }

  const last = spatial[spatial.length - 1]!;
  const winner = termination === 'no_legal_moves' && state.winner ? colorOf(state.winner) : 'none';
  return {
    game: {
      game_id: spec.game_id,
      scenario_id: spec.scenario.scenario_id,
      swap: spec.swap,
      agent_white: spec.white.agent_id,
      agent_black: spec.black.agent_id,
      seed: spec.seed,
      winner,
      total_turns: state.turnNumber,
      termination_reason: termination,
      duration_ms: Math.round(performance.now() - started),
      fire_coverage_final: last.fire_coverage_ratio,
      error_msg: errors.join(' | ').slice(0, 2000),
    },
    trajectories,
    spatial,
    actions,
  };
}
