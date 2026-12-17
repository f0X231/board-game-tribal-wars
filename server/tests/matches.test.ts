/**
 * Match recorder + /api/matches tests. Run: `npx tsx tests/matches.test.ts`.
 * Spawns the real server (tsx) on a free port with a temporary MATCH_DATA_DIR.
 */
import { spawn } from 'node:child_process';
import { mkdtemp, readdir, rm } from 'node:fs/promises';
import { createServer } from 'node:net';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { createGame } from '../../shared/gameEngine.js';
import { heuristicAction, heuristicPlacement } from '../../shared/aiBots.js';
import {
  CSV_COLUMNS,
  applyDecision,
  buildMatchTelemetry,
  describeTransition,
  type Decision,
  type MatchMeta,
  type MatchSummary,
  type MatchTelemetry,
  type TelemetryEvent,
} from '../../shared/telemetry.js';
import { MatchStore } from '../src/matchRecorder.js';
import { parseMatchSubmission } from '../src/matchValidation.js';

let passed = 0;
const failures: string[] = [];
async function test(name: string, fn: () => void | Promise<void>): Promise<void> {
  try {
    await fn();
    passed++;
    console.log(`  ✓ ${name}`);
  } catch (err) {
    failures.push(`${name}: ${err instanceof Error ? err.message : String(err)}`);
    console.log(`  ✗ ${name}\n    ${err instanceof Error ? err.message : String(err)}`);
  }
}
function assert(cond: unknown, msg: string): asserts cond {
  if (!cond) throw new Error(msg);
}

/** A complete heuristic-vs-heuristic 6x6 match, recorded like the client does. */
function recordMatch(matchId: string): MatchTelemetry {
  const config = { boardSize: 6, playerCount: 2, piecesPerPlayer: 2, placementMode: 'MANUAL' } as const;
  let s = createGame(config);
  const events: TelemetryEvent[] = [];
  while (s.status === 'PLAYING') {
    const meta = { player: s.currentPlayer, controller: 'offline:heuristic', modelUsed: 'offline:heuristic', fallback: false, reasoning: 'because, "reasons"', thinkTimeMs: 12 };
    const d: Decision = s.phase === 'PLACEMENT' ? { ...meta, kind: 'placement', placement: heuristicPlacement(s)! } : { ...meta, kind: 'move', move: heuristicAction(s)! };
    const next = applyDecision(s, d);
    events.push(describeTransition(s, next, d, events.length));
    s = next;
  }
  const meta: MatchMeta = {
    matchId,
    source: 'client',
    startedAt: '2026-11-21T10:00:00.000Z',
    endedAt: '2026-11-21T10:02:00.000Z',
    config,
    seats: [
      { player: 'P1', controller: 'human', modelId: null, label: 'Human' },
      { player: 'P2', controller: 'ai', modelId: 'offline:heuristic', label: 'Heuristic Shaman' },
    ],
  };
  return buildMatchTelemetry(meta, events, s);
}

const roundTrip = <T>(v: T) => JSON.parse(JSON.stringify(v)) as unknown;

/** Returns a JSON copy of `value` with the property at `path` replaced (for tampering tests). */
function tamper(value: unknown, path: ReadonlyArray<string | number>, replacement: unknown): unknown {
  const copy = roundTrip(value);
  let node: unknown = copy;
  for (const key of path.slice(0, -1)) node = (node as Record<string | number, unknown>)[key];
  (node as Record<string | number, unknown>)[path.at(-1)!] = replacement;
  return copy;
}

console.log('\nsubmission validation');
await test('accepts a full telemetry log and a compact { meta, decisions } body', () => {
  const t = recordMatch('m-valid');
  assert(parseMatchSubmission(roundTrip(t)).ok, 'full log rejected');
  const compact = { meta: t.meta, decisions: t.events.map((e) => e.decision) };
  assert(parseMatchSubmission(roundTrip(compact)).ok, 'compact body rejected');
});

await test('rejects path-traversal ids, bad configs, bad seats and malformed decisions', () => {
  const t = recordMatch('m-x');
  const bad = (path: ReadonlyArray<string | number>, value: unknown, why: string) => {
    assert(!parseMatchSubmission(tamper(t, path, value)).ok, `accepted: ${why}`);
  };
  bad(['meta', 'matchId'], '../../etc/passwd', 'traversal id');
  bad(['meta', 'config', 'boardSize'], 8, 'board 8');
  bad(['meta', 'config', 'piecesPerPlayer'], 6, '6 pieces on 6x6');
  bad(['meta', 'seats'], t.meta.seats.slice(0, 1), 'missing seat');
  bad(['meta', 'seats', 1, 'player'], 'P3', 'seat out of order');
  bad(['events', 0, 'decision', 'placement'], { row: 9, col: 0 }, 'off-board placement');
  bad(['events', 3, 'decision', 'thinkTimeMs'], -5, 'negative think time');
  bad(['events', 3, 'decision', 'kind'], 'teleport', 'unknown kind');
  bad(['events'], [], 'empty log');
  bad(['meta', 'startedAt'], 'yesterday', 'bad date');
});

await test('client-supplied metrics are ignored (source forced to client, text clipped)', () => {
  let t = tamper(recordMatch('m-y'), ['meta', 'source'], 'experiment');
  t = tamper(t, ['events', 0, 'metrics', 'players', 0, 'queenVoronoiCells'], 9999);
  t = tamper(t, ['events', 5, 'decision', 'reasoning'], 'x'.repeat(5000));
  const r = parseMatchSubmission(t);
  assert(r.ok, 'rejected');
  assert(r.meta.source === 'client', 'source not forced');
  assert(r.decisions[5]!.reasoning!.length === 2000, 'reasoning not clipped');
});

console.log('\nmatch store');
const dir = await mkdtemp(path.join(tmpdir(), 'tw-matches-'));
await test('save / load / list round-trip and no overwrite', async () => {
  const store = new MatchStore(dir);
  const t = recordMatch('m-store-1');
  assert((await store.save(t)) === 'created', 'not created');
  assert((await store.save(t)) === 'exists', 'overwrote existing match');
  const loaded = await store.load('m-store-1');
  assert(JSON.stringify(loaded) === JSON.stringify(t), 'load mismatch');
  assert((await store.load('../secret')) === null, 'traversal load not refused');
  assert((await store.list()).length === 1, 'list');
});

console.log('\nHTTP API (research setup: AUTO_SAVE_MATCHES=true, ADMIN_API_SECRET set)');
const serverDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const ADMIN_SECRET = 'test-admin-secret';
/**
 * Every production-hardening variable is set explicitly (empty = unset) so a developer's
 * server/.env or shell cannot change what the tests see.
 */
const BASE_ENV = {
  OPENROUTER_API_KEY: '', GROQ_API_KEY: '', NODE_ENV: '', ENABLE_GROQ: '', ENABLE_OPENROUTER: '', AUTO_SAVE_MATCHES: '',
  ADMIN_API_SECRET: '', RATE_LIMIT_PER_MINUTE: '', TRUST_PROXY: '', CORS_ORIGINS: '', CLIENT_ORIGIN: '',
};
async function startServer(env: Record<string, string>): Promise<{ base: string; child: ReturnType<typeof spawn> }> {
  const port = await new Promise<number>((resolve) => {
    const srv = createServer().listen(0, () => {
      const p = (srv.address() as { port: number }).port;
      srv.close(() => resolve(p));
    });
  });
  const child = spawn(process.execPath, ['--import', 'tsx', 'src/index.ts'], {
    cwd: serverDir,
    env: { ...process.env, ...BASE_ENV, PORT: String(port), ...env },
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  const base = `http://localhost:${port}`;
  for (let i = 0; i < 100; i++) {
    try {
      if ((await fetch(`${base}/api/health`)).ok) break;
    } catch {
      await new Promise((r) => setTimeout(r, 100));
    }
  }
  return { base, child };
}

const { base, child } = await startServer({ MATCH_DATA_DIR: dir, AUTO_SAVE_MATCHES: 'true', ADMIN_API_SECRET: ADMIN_SECRET });
const admin = { 'x-admin-secret': ADMIN_SECRET };
const get = (url: string) => fetch(`${base}${url}`, { headers: admin });

const post = (body: unknown) =>
  fetch(`${base}/api/matches`, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) });

await test('POST /api/matches stores a replayed log (201), duplicate -> 409', async () => {
  const t = recordMatch('m-http-1');
  const res = await post(t);
  assert(res.status === 201, `status ${res.status}`);
  const body = (await res.json()) as { saved: boolean; matchId: string; summary: MatchSummary };
  assert(body.saved === true && body.matchId === 'm-http-1' && body.summary.winner === t.summary.winner, 'summary mismatch');
  assert((await post(t)).status === 409, 'duplicate not refused');
});

await test('POST /api/matches rejects tampered (illegal) and unfinished logs with 400', async () => {
  const t = tamper(recordMatch('m-http-bad'), ['events', 4, 'decision', 'move'], { from: { row: 0, col: 0 }, to: { row: 5, col: 5 }, shoot: { row: 1, col: 1 } });
  const illegal = await post(t);
  assert(illegal.status === 400, `illegal status ${illegal.status}`);
  assert(((await illegal.json()) as { error: string }).error.startsWith('Illegal match log'), 'error text');
  const full = recordMatch('m-http-unfinished');
  const unfinished = tamper(full, ['events'], full.events.slice(0, -1));
  assert((await post(unfinished)).status === 400, 'unfinished accepted');
});

await test('GET /api/matches lists summaries', async () => {
  const res = await get('/api/matches');
  const body = (await res.json()) as { matches: MatchSummary[]; count: number };
  assert(res.ok && body.count === 2, `count ${body.count}`);
  const m = body.matches.find((x) => x.matchId === 'm-http-1')!;
  assert(m.boardSize === 6 && m.totalTurns > 0 && m.models === 'P1=human, P2=offline:heuristic', 'summary fields');
});

await test('GET /api/matches/:id/export returns JSON and CSV attachments', async () => {
  const json = await get('/api/matches/m-http-1/export?format=json');
  assert(json.ok && json.headers.get('content-disposition')?.includes('tribal-wars-m-http-1.json'), 'json headers');
  const parsed = (await json.json()) as MatchTelemetry;
  assert(parsed.events.length > 0 && parsed.events[0]!.metrics.players.length === 2, 'json body');
  assert(parsed.meta.source === 'client', 'source');

  const csv = await get('/api/matches/m-http-1/export?format=csv');
  assert(csv.ok && csv.headers.get('content-type')?.startsWith('text/csv'), 'csv type');
  const lines = (await csv.text()).trim().split('\n');
  assert(lines[0] === CSV_COLUMNS.join(','), 'csv header');
  assert(lines.length === parsed.events.length + 1, 'one row per decision');

  assert((await get('/api/matches/m-http-1/export?format=xml')).status === 400, 'bad format');
  assert((await get('/api/matches/nope/export')).status === 404, 'missing match');
  assert((await get('/api/matches/..%2F..%2Fpackage/export')).status === 404, 'traversal');
});

await test('GET /api/matches/export-all returns the whole archive as JSON and CSV (one header)', async () => {
  const json = await get('/api/matches/export-all');
  assert(json.ok && json.headers.get('content-disposition')?.includes('tribal-wars-archive.json'), 'json headers');
  const all = (await json.json()) as MatchTelemetry[];
  const ids = all.map((m) => m.matchId).sort();
  assert(JSON.stringify(ids) === JSON.stringify(['m-http-1', 'm-store-1']), `archive ${ids.join(',')}`);
  const csv = await get('/api/matches/export-all?format=csv');
  const lines = (await csv.text()).trim().split('\n');
  assert(csv.ok && lines[0] === CSV_COLUMNS.join(','), 'csv header');
  assert(lines.filter((l) => l === CSV_COLUMNS.join(',')).length === 1, 'header repeated');
  assert(lines.length === all.reduce((n, m) => n + m.events.length, 0) + 1, 'one row per decision');
  assert((await get('/api/matches/export-all?format=xml')).status === 400, 'bad format');
});

await test('archive endpoints require x-admin-secret (403 without / with a wrong one)', async () => {
  for (const url of ['/api/matches', '/api/matches/export-all', '/api/matches/m-http-1/export']) {
    assert((await fetch(`${base}${url}`)).status === 403, `${url} open without secret`);
    assert((await fetch(`${base}${url}`, { headers: { 'x-admin-secret': 'wrong' } })).status === 403, `${url} wrong secret`);
  }
});

await test('only server-written files exist in the data dir', async () => {
  const files = (await readdir(dir)).sort();
  assert(JSON.stringify(files) === JSON.stringify(['m-http-1.json', 'm-store-1.json']), files.join(','));
});

child.kill();

console.log('\nHTTP API (production defaults: NODE_ENV=production, no secret, auto-save off, providers off)');
const prodDir = await mkdtemp(path.join(tmpdir(), 'tw-prod-matches-'));
const RATE_LIMIT = 12;
const prod = await startServer({
  NODE_ENV: 'production',
  MATCH_DATA_DIR: prodDir,
  GROQ_API_KEY: 'unused-key',
  RATE_LIMIT_PER_MINUTE: String(RATE_LIMIT),
  CORS_ORIGINS: 'http://localhost:3000, https://tribal-wars.example.app',
});
let prodRequests = 0;
const prodFetch = (url: string, init?: RequestInit) => {
  prodRequests++;
  return fetch(`${prod.base}${url}`, init);
};

await test('AUTO_SAVE_MATCHES off: POST /api/matches -> 200 { saved: false } and nothing is written', async () => {
  const res = await prodFetch('/api/matches', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(recordMatch('m-prod-1')) });
  const body = (await res.json()) as { saved: boolean; reason: string };
  assert(res.status === 200 && body.saved === false && body.reason === 'Auto-save disabled', JSON.stringify(body));
  assert((await readdir(prodDir)).length === 0, 'file written');
});

await test('no ADMIN_API_SECRET in production: archive endpoints are 403 even with a header', async () => {
  for (const url of ['/api/matches', '/api/matches/export-all', '/api/matches/x/export']) {
    assert((await prodFetch(url, { headers: { 'x-admin-secret': '' } })).status === 403, `${url} open`);
  }
});

await test('GET /api/models hides disabled providers, keeps 9 research bots + offline:heuristic', async () => {
  const res = await prodFetch('/api/models');
  const body = (await res.json()) as { models: { id: string; provider: string }[]; providers: Record<string, boolean> };
  assert(res.ok && !body.models.some((m) => m.provider === 'groq' || m.provider === 'openrouter'), 'LLM models exposed');
  assert(body.models.filter((m) => m.provider === 'research').length === 9 && body.models.some((m) => m.id === 'offline:heuristic'), 'bots missing');
  assert(body.providers.groq === false && body.providers.openrouter === false, JSON.stringify(body.providers));
});

await test('POST /api/ai-turn: groq:* / openrouter:* -> 403, offline bot still answers', async () => {
  const state = createGame({ boardSize: 6, playerCount: 2, piecesPerPlayer: 2, placementMode: 'RANDOM' });
  const turn = (modelId: string) =>
    prodFetch('/api/ai-turn', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ state, modelId }) });
  for (const id of ['groq:openai/gpt-oss-120b', 'openrouter:openrouter/free']) {
    const res = await turn(id);
    const body = (await res.json()) as { error: string };
    assert(res.status === 403 && body.error === 'Provider disabled in production', `${id}: ${res.status} ${body.error}`);
  }
  const ok = await turn('offline:heuristic');
  assert(ok.status === 200, `offline status ${ok.status}`);
});

await test('CORS_ORIGINS: listed origins allowed, others not', async () => {
  const allowed = await prodFetch('/api/models', { headers: { origin: 'https://tribal-wars.example.app' } });
  assert(allowed.headers.get('access-control-allow-origin') === 'https://tribal-wars.example.app', 'listed origin refused');
  const other = await prodFetch('/api/models', { headers: { origin: 'https://evil.example.com' } });
  assert(other.headers.get('access-control-allow-origin') === null, 'unlisted origin allowed');
});

await test(`rate limit: ${RATE_LIMIT} requests/min per IP -> 429 with Retry-After; /api/health exempt`, async () => {
  while (prodRequests < RATE_LIMIT) {
    const res = await prodFetch('/api/models');
    assert(res.status === 200, `request ${prodRequests} limited early (${res.status})`);
  }
  const limited = await prodFetch('/api/models');
  assert(limited.status === 429 && Number(limited.headers.get('retry-after')) > 0, `status ${limited.status}`);
  assert((await fetch(`${prod.base}/api/health`)).ok, 'health limited');
});

prod.child.kill();
await rm(prodDir, { recursive: true, force: true });
await rm(dir, { recursive: true, force: true });
console.log(`\n${passed} passed, ${failures.length} failed`);
if (failures.length > 0) {
  process.exitCode = 1;
  console.error(failures.join('\n'));
}
