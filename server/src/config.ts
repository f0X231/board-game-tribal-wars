import path from 'node:path';
import { fileURLToPath } from 'node:url';
import dotenv from 'dotenv';

dotenv.config({ quiet: true });

function list(value: string | undefined): string[] | null {
  if (value === undefined || value.trim() === '') return null;
  return value.split(',').map((s) => s.trim()).filter(Boolean);
}

/** `true` for 1/true/yes/on (case-insensitive), `false` for 0/false/no/off, else `fallback`. */
function flag(value: string | undefined, fallback: boolean): boolean {
  const v = value?.trim().toLowerCase();
  if (v === undefined || v === '') return fallback;
  if (['1', 'true', 'yes', 'on'].includes(v)) return true;
  if (['0', 'false', 'no', 'off'].includes(v)) return false;
  return fallback;
}

/** Non-negative integer from the environment, else `fallback`. */
function int(value: string | undefined, fallback: number): number {
  const n = Number(value?.trim() || NaN);
  return Number.isFinite(n) && n >= 0 ? Math.floor(n) : fallback;
}

/** `/server` package root, whether running from `src/` (tsx) or `dist/server/src/` (built). */
function serverRoot(): string {
  const here = path.dirname(fileURLToPath(import.meta.url));
  const distMarker = `${path.sep}dist${path.sep}`;
  const i = here.lastIndexOf(distMarker);
  return i >= 0 ? here.slice(0, i) : path.resolve(here, '..');
}

const SERVER_ROOT = serverRoot();
const isProduction = process.env.NODE_ENV === 'production';

/** Server configuration. API keys stay in /server/.env and are never sent to the client. */
export const config = {
  port: Number(process.env.PORT ?? 4000),
  /** `NODE_ENV=production` (set by render.yaml): admin endpoints are closed unless ADMIN_API_SECRET is set. */
  isProduction,
  /**
   * Browser origins allowed by CORS (Express now, Socket.IO in Phase 4): `CORS_ORIGINS`,
   * comma-separated. `CLIENT_ORIGIN` is still read as a legacy alias.
   */
  clientOrigins: list(process.env.CORS_ORIGINS) ?? list(process.env.CLIENT_ORIGIN) ?? ['http://localhost:3000'],
  /**
   * Feature flags for the external LLM providers (default off). When off, `GET /api/models`
   * hides the provider and `POST /api/ai-turn` answers 403. The CLI research scripts
   * (`npm run experiment` / `npm run benchmark`) call the engine directly and ignore these.
   */
  enableGroq: flag(process.env.ENABLE_GROQ, false),
  enableOpenRouter: flag(process.env.ENABLE_OPENROUTER, false),
  openRouterApiKey: process.env.OPENROUTER_API_KEY?.trim() || null,
  groqApiKey: process.env.GROQ_API_KEY?.trim() || null,
  /** Optional overrides for the advertised model lists (free-tier catalogs change often). */
  openRouterModels: list(process.env.OPENROUTER_MODELS),
  groqModels: list(process.env.GROQ_MODELS),
  /** Optional base-URL overrides (proxies / local test doubles). */
  openRouterBaseUrl: process.env.OPENROUTER_BASE_URL?.trim() || 'https://openrouter.ai/api/v1',
  groqBaseUrl: process.env.GROQ_BASE_URL?.trim() || 'https://api.groq.com/openai/v1',
  /**
   * Per-turn thinking budget of the `research:*` search bots (ms). Clamped to
   * 100-5000; every turn is also cut off at a hard 5000 ms ceiling.
   */
  botTimeBudgetMs: Number(process.env.BOT_TIME_BUDGET_MS ?? 3500),
  /** Hard limit for one LLM call before falling back to the offline heuristic. */
  llmTimeoutMs: Number(process.env.LLM_TIMEOUT_MS ?? 10_000),
  /**
   * Max research-bot worker threads serving `/api/ai-turn` (default 2 for Render free/starter).
   * Further requests wait in a FIFO queue. `npm run benchmark` overrides it with `--concurrency`.
   */
  maxConcurrentBotWorkers: Math.max(1, Math.min(64, int(process.env.MAX_CONCURRENT_BOT_WORKERS, 2))),
  /** Max research-bot turns waiting for a worker (0 = unlimited); beyond it the turn falls back to the heuristic bot. */
  botQueueLimit: int(process.env.BOT_QUEUE_LIMIT, 16),
  /** Per-IP request limit on `/api/*` per minute (0 = off). `/api/health` is exempt. */
  rateLimitPerMinute: int(process.env.RATE_LIMIT_PER_MINUTE, 120),
  /** Express `trust proxy` (needed behind Render's proxy for real client IPs). E.g. `1`. */
  trustProxy: process.env.TRUST_PROXY?.trim() || null,
  /** `POST /api/matches` writes to disk only when true (default false). Research scripts always save. */
  autoSaveMatches: flag(process.env.AUTO_SAVE_MATCHES, false),
  /**
   * Where completed match telemetry is stored (gitignored). Relative paths resolve against
   * the `/server` folder, so `./data/prod-matches` works from any working directory.
   */
  matchDataDir: path.resolve(SERVER_ROOT, process.env.MATCH_DATA_DIR?.trim() || path.join('data', 'matches')),
  /** Secret for the research archive (`x-admin-secret` header). Unset = open locally, closed in production. */
  adminApiSecret: process.env.ADMIN_API_SECRET?.trim() || null,
} as const;
