# Deploying Tribal Wars

Two services from one repository:

| Part | Host | Folder | URL example |
|---|---|---|---|
| API (Express, research bots) | **Render** (Web Service) | `/server` (+ `/shared`) | `https://tribal-wars-api.onrender.com` |
| Web app (Next.js) | **Vercel** | `/client` (+ `/shared`) | `https://your-app.vercel.app` |

Deploy the **server first**: the client needs its URL at build time.

---

## 1. Server on Render

### Option A: Blueprint (recommended)
1. Render dashboard → **New → Blueprint** → pick this repository. Render reads [`render.yaml`](render.yaml).
2. When prompted, set **`CORS_ORIGINS`** to your Vercel URL (e.g. `https://your-app.vercel.app`). If you don't know it yet, use a placeholder and update it after step 2.
3. **Apply**. `ADMIN_API_SECRET` is generated automatically. Copy it from the service's *Environment* tab if you need the research archive.

### Option B: Manual Web Service
| Setting | Value |
|---|---|
| Runtime | Node (version from env `NODE_VERSION=24`) |
| Root Directory | *(empty: repo root, because the build compiles `../shared`)* |
| Build Command | `cd server && npm ci --include=dev && npm run build` |
| Start Command | `cd server && npm start` |
| Health Check Path | `/api/health` |

`npm run build` runs `tsc` into `server/dist/` (`dist/server/src/**`, including the worker thread `bots/worker.js`, plus `dist/shared/**`). `npm start` runs `node dist/server/src/index.js`. `--include=dev` is required: TypeScript is a devDependency and `NODE_ENV=production` would otherwise skip it.

### Server environment variables

| Variable | Production value | Local default | Purpose |
|---|---|---|---|
| `NODE_ENV` | `production` | *(unset)* | Closes the archive when no `ADMIN_API_SECRET` is set |
| `CORS_ORIGINS` | `https://your-app.vercel.app` | `http://localhost:3000` | Allowed browser origins, comma-separated, no trailing slash |
| `TRUST_PROXY` | `1` | *(unset)* | Real client IP behind Render's proxy (rate limiting) |
| `ENABLE_GROQ` / `ENABLE_OPENROUTER` | `false` | `false` | When off: provider hidden from `/api/models`, `/api/ai-turn` → **403** |
| `GROQ_API_KEY` / `OPENROUTER_API_KEY` | *(leave empty)* | *(yours)* | Only used when the matching flag is `true` |
| `BOT_TIME_BUDGET_MS` | **`1000`** | `3500` | Research-bot thinking time per turn (100–5000) |
| `MAX_CONCURRENT_BOT_WORKERS` | `2` | `2` | Bot worker threads; extra turns wait in a FIFO queue |
| `BOT_QUEUE_LIMIT` | `16` | `16` | Queue cap; beyond it the turn is played by `offline:heuristic` |
| `RATE_LIMIT_PER_MINUTE` | `120` | `120` | Per-IP limit on `/api/*` → **429** (`/api/health` exempt; `0` = off) |
| `AUTO_SAVE_MATCHES` | `false` | `false` | `POST /api/matches` stores matches only when `true` |
| `MATCH_DATA_DIR` | `./data/prod-matches` | `./data/matches` | Kept apart from research data (`server/data/` is gitignored) |
| `ADMIN_API_SECRET` | *(generated, 32+ random chars)* | *(unset = open)* | Required as `x-admin-secret` header for the archive |

`PORT` is provided by Render; don't set it.

**Why 120 requests/min, not 60:** the browser sends every AI turn to the server, offline bots included. An AI-vs-AI match at the fastest speed (0.5 s) makes about 110 requests per minute. With a lower limit, those turns get a 429 and quietly fall back to the in-browser bot.

**Disk:** the free plan's filesystem is wiped on every deploy and restart. If you turn on `AUTO_SAVE_MATCHES`, use a paid plan with a [persistent disk](https://render.com/docs/disks) mounted at `/opt/render/project/src/server/data`.

**Free-plan cold starts:** a free service sleeps after ~15 minutes idle, and the first request can take about a minute while it wakes. The Lobby shows "Contacting the AI Arena server…" in the meantime. Use the Starter plan for an always-on API.

### Check the server
```bash
API=https://tribal-wars-api.onrender.com
curl -s $API/api/health                                   # {"ok":true}
curl -s $API/api/models | grep -c '"provider":"research"' # research bots listed
curl -s -o /dev/null -w '%{http_code}\n' $API/api/matches  # 403 (archive protected)
curl -s -H "x-admin-secret: $ADMIN_API_SECRET" $API/api/matches          # archive list
curl -s -H "x-admin-secret: $ADMIN_API_SECRET" "$API/api/matches/export-all?format=csv" -o archive.csv
```

---

## 2. Client on Vercel
1. Vercel → **Add New → Project** → import this repository.
2. **Root Directory:** `client`. Keep **"Include files outside of the Root Directory in the Build Step"** turned on: the client imports `../shared`.
3. Framework preset **Next.js**. Keep the default build command (`next build`) and output.
4. **Environment Variables** (Production + Preview):

   | Variable | Value |
   |---|---|
   | `NEXT_PUBLIC_API_URL` | `https://tribal-wars-api.onrender.com` (no trailing slash) |

5. **Deploy**, then add the final Vercel domain to the server's `CORS_ORIGINS` on Render. Changing the variable restarts the service.

`NEXT_PUBLIC_API_URL` is baked into the bundle at build time, so redeploy the client after changing it. It is public: never put API keys or `ADMIN_API_SECRET` in any `NEXT_PUBLIC_*` variable. Without it the client falls back to `http://localhost:4000`. See [`client/.env.example`](client/.env.example).

**Preview deployments** get their own `*.vercel.app` URLs. Add the ones you use to `CORS_ORIGINS`. Otherwise the Lobby shows "server unreachable" and bots run in the browser.

---

## 3. What players see in production
- Lobby seats: **Human**, **Built-in Offline Bots**, **Research Algorithms (9 Papers)**. No Groq/OpenRouter models and no "Custom model ID" option.
- Victory modal: "Server archive is off. Use the export buttons to keep this match." The **Export Research JSON / CSV** buttons download the match locally.
- The Lobby's **Research Archive** bar is hidden, because `GET /api/matches` answers 403.

## 4. Local research is unchanged
- `npm run experiment` / `npm run benchmark` call the engine directly. They ignore `ENABLE_*`, `AUTO_SAVE_MATCHES`, the rate limit and the admin secret, and save to `server/data/…` as before. `--bot-budget-ms` and `--concurrency` still override the budget and worker count.
- For the full local Lobby (LLM seats, browser matches archived, Research Archive bar), put this in `server/.env`:
  ```env
  ENABLE_GROQ=true
  ENABLE_OPENROUTER=true
  AUTO_SAVE_MATCHES=true
  # leave ADMIN_API_SECRET and NODE_ENV unset
  ```
