import { createHash, timingSafeEqual } from 'node:crypto';
import cors from 'cors';
import express, { type NextFunction, type Request, type Response } from 'express';
import { config } from './config.js';
import { AiRequestError, assertProviderEnabled, chooseAiTurn } from './aiService.js';
import { getModelCatalog } from './models.js';
import { parseGameState } from './stateValidation.js';
import { MatchStore } from './matchRecorder.js';
import { parseMatchSubmission } from './matchValidation.js';
import { GameRuleError } from '../../shared/gameEngine.js';
import { rateLimit } from './rateLimit.js';
import { CSV_COLUMNS, matchToCsv, rebuildMatchTelemetry } from '../../shared/telemetry.js';

const app = express();

app.disable('x-powered-by');
// Behind Render's proxy, trust X-Forwarded-For so rate limiting sees the real client IP.
if (config.trustProxy !== null) app.set('trust proxy', /^\d+$/.test(config.trustProxy) ? Number(config.trustProxy) : config.trustProxy);
// CORS first, so 403/429 answers still carry CORS headers the browser can read.
app.use(cors({ origin: config.clientOrigins }));
// Per-IP limit on every /api/* route (RATE_LIMIT_PER_MINUTE, 0 = off); health checks are exempt.
app.use('/api', rateLimit({ max: config.rateLimitPerMinute, skip: (req) => req.path === '/health' }));
// Match logs are larger than single game states; parse them first (the second parser then skips).
app.use('/api/matches', express.json({ limit: '8mb' }));
app.use(express.json({ limit: '64kb' }));

const matches = new MatchStore(config.matchDataDir);

function sameSecret(given: string, expected: string): boolean {
  // Hash first so the comparison is constant-time regardless of length.
  const a = createHash('sha256').update(given).digest();
  const b = createHash('sha256').update(expected).digest();
  return timingSafeEqual(a, b);
}

/**
 * Guards the research archive (`GET /api/matches*`). With ADMIN_API_SECRET set, the
 * `x-admin-secret` header must match. Without it the archive is open in local
 * development and closed (403) when NODE_ENV=production.
 */
function requireAdmin(req: Request, res: Response, next: NextFunction): void {
  const secret = config.adminApiSecret;
  if (secret === null) {
    if (config.isProduction) {
      res.status(403).json({ error: 'Research archive is disabled on this server.' });
      return;
    }
    next();
    return;
  }
  const given = req.get('x-admin-secret');
  if (given === undefined || !sameSecret(given, secret)) {
    res.status(403).json({ error: 'Forbidden: a valid x-admin-secret header is required.' });
    return;
  }
  next();
}

app.get('/api/health', (_req, res) => {
  res.json({ ok: true });
});

/**
 * Available AI models: offline bots + live free models discovered from Groq and
 * OpenRouter (cached 15 min; `?refresh=true` forces a reload; curated fallback
 * list if discovery fails). `available: false` = provider key missing in server/.env.
 */
app.get('/api/models', async (req: Request, res: Response, next: NextFunction) => {
  try {
    res.json(await getModelCatalog({ refresh: req.query.refresh === 'true' || req.query.refresh === '1', respectFeatureFlags: true }));
  } catch (err) {
    next(err);
  }
});

/**
 * Body: `{ state: GameState, modelId: string }`.
 * Returns `{ kind: 'placement', placement }` or `{ kind: 'move', move }` plus
 * `reasoning`, `modelUsed`, `modelRequested`, `fallback`, `latencyMs`.
 */
app.post('/api/ai-turn', async (req: Request, res: Response, next: NextFunction) => {
  try {
    const body: unknown = req.body;
    if (typeof body !== 'object' || body === null) {
      res.status(400).json({ error: 'Expected a JSON body { state, modelId }.' });
      return;
    }
    const { state: rawState, modelId } = body as { state?: unknown; modelId?: unknown };
    if (typeof modelId !== 'string' || modelId.length === 0 || modelId.length > 160) {
      res.status(400).json({ error: 'modelId must be a non-empty string.' });
      return;
    }
    // ENABLE_GROQ / ENABLE_OPENROUTER off -> 403 before any state parsing or provider call.
    assertProviderEnabled(modelId);
    const parsed = parseGameState(rawState);
    if (!parsed.ok) {
      res.status(400).json({ error: parsed.error });
      return;
    }
    const result = await chooseAiTurn(parsed.state, modelId);
    console.log(
      `[ai-turn] ${parsed.state.currentPlayer} ${parsed.state.phase} via ${result.modelUsed}` +
        `${result.fallback ? ` (fallback from ${modelId})` : ''} in ${result.latencyMs}ms`,
    );
    res.json(result);
  } catch (err) {
    next(err);
  }
});

/**
 * Saves a completed match. Body: a `MatchTelemetry` (or `{ meta, decisions }`).
 * The server replays the decisions through the engine and recomputes every metric;
 * client-computed numbers are never trusted. 201 created, 409 duplicate id, 400 invalid/illegal.
 * With AUTO_SAVE_MATCHES=false (default) nothing is stored: 200 `{ saved: false, reason }`.
 */
app.post('/api/matches', async (req: Request, res: Response, next: NextFunction) => {
  try {
    if (!config.autoSaveMatches) {
      res.status(200).json({ saved: false, reason: 'Auto-save disabled' });
      return;
    }
    const parsed = parseMatchSubmission(req.body);
    if (!parsed.ok) {
      res.status(400).json({ error: parsed.error });
      return;
    }
    let telemetry;
    try {
      telemetry = rebuildMatchTelemetry(parsed.meta, parsed.decisions);
    } catch (err) {
      if (err instanceof GameRuleError) {
        res.status(400).json({ error: `Illegal match log: ${err.message}` });
        return;
      }
      throw err;
    }
    if ((await matches.save(telemetry)) === 'exists') {
      res.status(409).json({ error: `Match ${telemetry.matchId} is already recorded.` });
      return;
    }
    console.log(`[matches] saved ${telemetry.matchId} (${telemetry.events.length} decisions, winner ${telemetry.summary.winner ?? 'none'})`);
    res.status(201).json({ saved: true, matchId: telemetry.matchId, summary: telemetry.summary });
  } catch (err) {
    next(err);
  }
});

/** Summary metadata of every recorded match, newest first. Admin only. */
app.get('/api/matches', requireAdmin, async (_req, res: Response, next: NextFunction) => {
  try {
    const list = await matches.list();
    res.json({ matches: list, count: list.length });
  } catch (err) {
    next(err);
  }
});

/**
 * Whole archive in one file. Admin only. `?format=json` (default): array of full
 * telemetry logs, newest first. `?format=csv`: every match's turn rows under one header.
 */
app.get('/api/matches/export-all', requireAdmin, async (req: Request, res: Response, next: NextFunction) => {
  try {
    const format = typeof req.query.format === 'string' ? req.query.format : 'json';
    if (format !== 'json' && format !== 'csv') {
      res.status(400).json({ error: 'format must be json or csv' });
      return;
    }
    const all = await matches.loadAll();
    res.setHeader('Content-Disposition', `attachment; filename="tribal-wars-archive.${format}"`);
    if (format === 'json') {
      res.type('application/json').send(JSON.stringify(all, null, 2));
      return;
    }
    // matchToCsv starts with the header row; keep it once.
    const bodies = all.map((m) => matchToCsv(m).split('\n').slice(1).join('\n'));
    res.type('text/csv; charset=utf-8').send(CSV_COLUMNS.join(',') + '\n' + bodies.join(''));
  } catch (err) {
    next(err);
  }
});

/** `?format=json` (default): full nested telemetry. `?format=csv`: flattened turn-by-turn rows. Admin only. */
app.get('/api/matches/:id/export', requireAdmin, async (req: Request<{ id: string }>, res: Response, next: NextFunction) => {
  try {
    const format = typeof req.query.format === 'string' ? req.query.format : 'json';
    if (format !== 'json' && format !== 'csv') {
      res.status(400).json({ error: 'format must be json or csv' });
      return;
    }
    const match = await matches.load(req.params.id);
    if (!match) {
      res.status(404).json({ error: 'Match not found' });
      return;
    }
    res.setHeader('Content-Disposition', `attachment; filename="tribal-wars-${match.matchId}.${format}"`);
    if (format === 'csv') res.type('text/csv; charset=utf-8').send(matchToCsv(match));
    else res.type('application/json').send(JSON.stringify(match, null, 2));
  } catch (err) {
    next(err);
  }
});

app.use((_req, res) => {
  res.status(404).json({ error: 'Not found' });
});

app.use((err: unknown, _req: Request, res: Response, _next: NextFunction) => {
  if (err instanceof AiRequestError) {
    res.status(err.status).json({ error: err.message });
    return;
  }
  if (err instanceof SyntaxError) {
    res.status(400).json({ error: 'Malformed JSON body.' });
    return;
  }
  // body-parser errors (e.g. 413 payload too large) carry an HTTP status.
  const status = typeof err === 'object' && err !== null && 'status' in err && typeof err.status === 'number' ? err.status : 0;
  if (status >= 400 && status < 500) {
    res.status(status).json({ error: status === 413 ? 'Request body too large.' : 'Bad request.' });
    return;
  }
  console.error('[server] unexpected error', err);
  res.status(500).json({ error: 'Internal server error' });
});

app.listen(config.port, () => {
  const keys = [config.openRouterApiKey ? 'OpenRouter' : null, config.groqApiKey ? 'Groq' : null].filter(Boolean);
  console.log(`Tribal Wars server listening on http://localhost:${config.port}`);
  const enabled = [config.enableGroq ? 'Groq' : null, config.enableOpenRouter ? 'OpenRouter' : null].filter(Boolean);
  console.log(`LLM providers: keys for ${keys.length ? keys.join(', ') : 'none'}; enabled: ${enabled.length ? enabled.join(', ') : 'none (offline + research bots only)'}`);
  console.log(`CORS origins: ${config.clientOrigins.join(', ')}`);
  console.log(
    `Bot workers: ${config.maxConcurrentBotWorkers} (queue ${config.botQueueLimit || 'unlimited'}), budget ${config.botTimeBudgetMs} ms; ` +
      `rate limit: ${config.rateLimitPerMinute > 0 ? `${config.rateLimitPerMinute}/min per IP` : 'off'}`,
  );
  console.log(
    `Match auto-save: ${config.autoSaveMatches ? `on -> ${config.matchDataDir}` : 'off'}; research archive: ` +
      `${config.adminApiSecret ? 'x-admin-secret required' : config.isProduction ? 'disabled (no ADMIN_API_SECRET)' : 'open (local dev)'}`,
  );
});
