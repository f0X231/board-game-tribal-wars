# PROGRESS.md - Tribal Wars Development Tracker

> **Note for AI Assistants:** Always read this file at the start of a session to understand the current project status. After completing any task or feature, update the checkboxes (`[x]`) and log any architectural decisions or known issues below.

---

## Phase 1: Project Setup & Core Engine (`/shared`)
- [x] Initialize monorepo folder structure (`/client`, `/server`, `/shared`)
- [x] Create `CLAUDE.md`, `.gitignore`, and `.claude/skills/` guidelines
- [x] Implement core game rules and types in `/shared/gameEngine.ts`
  - [x] Board sizes (`6x6`, `10x10`, `12x12`) & piece count validation (`2-4` or `4-6`)
  - [x] Queen movement & unobstructed pathfinding
  - [x] Atomic turn execution (Move -> Leave permanent fire trail -> Shoot fire arrow)
  - [x] Player elimination & last-player-standing win condition
- [x] Write unit tests to verify edge cases (e.g., player can move but has no valid shot)
- [x] Full-match simulation (`/shared/simulateMatch.ts`): 50 random matches across all 9 board/player configs + 4 critical edge cases + ASCII replay — all passing

## Phase 2: Local Playable Board UI (`/client`)
- [x] Upgrade engine to **Snake Draft placement** (`phase: 'PLACEMENT' | 'PLAYING'`, `placePiece`, `placementMode: 'MANUAL' | 'RANDOM'`, last placer moves first)
- [x] Aztec tribal art direction (stone frame, carved ochre/obsidian tiles, 4 tribe totems, animated ember fire tokens)
- [x] Build Match Setup Lobby (select board size, 2-4 players, pieces per player, placement mode) — parchment scroll style
- [x] Build responsive CSS Grid board component (`6x6`, `10x10`, `12x12`)
- [x] Implement placement UX + 3-step interactive turn UX (`SELECT_PIECE` -> `SELECT_MOVE` -> `SELECT_SHOOT`, Cancel Move)
- [x] HUD: phase badge, active tribe banner, tribe roster, battle log, Reset / Back to Lobby, Victory modal
- [x] Add visual distinction for P1–P4 pieces and permanent fire tiles
- [x] Test full local pass-and-play match from start to finish

## Phase 3: AI Arena & Free Open-Source Models (`/server`)
- [x] Set up Express + TypeScript server entry point and `.env.example` (`/server/src/index.ts`, ESM, `npm run dev|build|start|test`)
- [x] Integrate OpenAI SDK configured for OpenRouter (`:free` models) and Groq (overridable model lists via env)
- [x] Built-in offline bots (`offline:heuristic` mobility/centre bot, `offline:random`) in `/shared/aiBots.ts` — work without API keys
- [x] Build anti-hallucination prompt formatter (engine-ranked shortlist of legal actions/placements → LLM returns `actionIndex`/`placementIndex`)
- [x] Both phases supported (`PLACEMENT` snake draft + `PLAYING` battle)
- [x] Implement fallback move logic (missing key, >10s timeout, invalid JSON, bad index, HTTP error → `offline:heuristic` with `(Fallback)` note; browser-side fallback if server is down)
- [x] API: `GET /api/models`, `POST /api/ai-turn`, `GET /api/health` with strict `GameState` validation
- [x] Lobby seat configuration (Human / AI model per tribe) + AI turn speed (0.5s / 1.2s / 2.5s)
- [x] Build AI vs AI Spectator Mode with turn delay, Pause/Resume AI, and live reasoning log UI
- [x] Tests: `/server/tests/aiService.test.ts` (17 tests incl. fake LLM provider) + headless-browser E2E (spectator, human vs AI, pause, server-down fallback)

## Phase 3.5: Research Telemetry, Voronoi Analytics & Match Recording
- [x] Persistent piece ids in `GameState.pieces` (`P1_1`, `P2_3`, ... kept in deployment order, follow moves; `getPieceIdAt`, `assignPieceIds`) — all existing tests unchanged
- [x] `/shared/telemetry.ts`: Queen-move & King-move Voronoi (multi-source BFS), contested / neutral squares, exclusive safe regions (connected components), active vs trapped pieces, exact legal move-arrow counts, opponents' mobility delta, algebraic notation (`a1`–`l12`), distances/directions, fire coverage, board snapshots
- [x] Deterministic replay (`replayDecisions`, `rebuildMatchTelemetry`), RANDOM spawn recovery (`spawnDecisions`), fixed-column CSV export (`matchToCsv`, formula-injection safe)
- [x] `/server/src/matchRecorder.ts` file archive (`server/data/matches/<matchId>.json`, gitignored, never overwrites)
- [x] API: `POST /api/matches` (server replays decisions and recomputes every metric), `GET /api/matches`, `GET /api/matches/:id/export?format=json|csv`
- [x] Headless batch runner `npm run experiment -- --models a,b --games N` (seat rotation, seeded RANDOM spawns, rate-limit pause, results table)
- [x] Client: per-decision `thinkTimeMs`, live telemetry on every placement/turn, auto-submit on victory, Post-Match Analytics + "Export Research JSON" / "Export CSV" in the Victory modal (works offline)
- [x] Tests: shared 34 + telemetry 10 + simulation 50/50; server 17 + matches 9 (incl. real HTTP); headless-browser E2E (AI vs AI draft, RANDOM spawn, human vs AI, server down)

## Phase 3.6: Live Free-Model Discovery & Request Compatibility
- [x] `GET /api/models[?refresh=true]`: live discovery from Groq `/models` (active chat models; no whisper/orpheus/prompt-guard/safeguard) and OpenRouter `/models` (zero-priced or `:free`, text-only, `openrouter/free` first); 15-min cache, curated Nov-2026 fallback list, per-provider `discovery` status
- [x] Request compatibility: never sends `response_format`; regex JSON extraction (also from `reasoning` when `content` is empty); per-model request profiles with automatic downgrade on HTTP 400/422 (Groq `reasoning_effort` low/none, OpenRouter reasoning off → capped 512 → bare, using `supported_parameters` + `reasoning.mandatory`); one retry on 429
- [x] Lobby: models grouped *Built-in Offline Bots* / *Groq (Live Free Models)* / *OpenRouter (Live Free Models)*, **⟳ Refresh Models**, **✎ Custom model ID** per seat
- [x] Verified live (Nov 21): all 4 Groq models + 7/12 OpenRouter models answered a battle turn with zero 400/404 (rest: upstream 429 rate limits, 1 timeout, 1 token-limit); 2 one-game experiments Groq vs OpenRouter → 32/33 LLM decisions without fallback; browser match gpt-oss-20b (custom id) vs Nemotron 3.5 Super VL → 17/17 without fallback

## Phase 3.7: Deep-Search Research Bots (7 Papers)
- [x] Shared high-performance core `/server/src/bots/evalUtils.ts`: flat `Uint8Array` board, precomputed Queen-ray tables, incremental Zobrist hashing, allocation-free make/unmake (trail + arrow fire), multi-source Queen/King BFS (`Uint8Array`/`Int16Array`), territory features (t1, t2, c1, c2, w, mobility), 8-connected regions, plodding fill bounds, single-agent endgame filling, `Clock` deadlines
- [x] Search engines `/server/src/bots/search.ts`: anytime iterative-deepening paranoid alpha-beta for 2–4 tribes (TT, aspiration windows, NegaScout/PVS, killers; verified equal to brute-force minimax) + Move-Group UCT MCTS
- [x] 7 bots, each with its own PLACEMENT (snake-draft search) and PLAYING strategy and search stats in `reasoning`: `research:anky-rel-territory`, `research:mg-peo-mcts`, `research:cgt-subgame`, `research:amazong-guard`, `research:tas-move-cat`, `research:arrow-lsg`, `research:tds-endgame`
- [x] Thinking budget `BOT_TIME_BUDGET_MS` (default 3500, 100–5000) and a hard 5000 ms ceiling per turn; worker-thread pool (`runner.ts`) keeps the API responsive, with in-process fallback if workers cannot start
- [x] `GET /api/models` group "Research Algorithms (7 Papers)"; Lobby group + 🔬 icon; HUD "Thinking deeply (3–5s)…" indicator; stats in the Battle Log and `MatchTelemetry` reasoning
- [x] `npm run experiment`: `--bot-budget-ms` (default 3500), `--jsonl` / `--csv` tournament exports, "max think ms" column
- [x] Tests `server/tests/researchBots.test.ts` (23): engine parity, board restore after a deadline, alpha-beta vs minimax, all 7 bots × {6,10,12} × {2,4} tribes × both phases, worker path at 3500 ms and 5000 ms under the 5 s ceiling, 4 complete bot-vs-bot matches
- [x] Verified: 10x10 tournament arrow-lsg vs mg-peo-mcts at 1500 ms (2 games, 0% fallback, max 1358 ms/turn, JSONL + CSV export); default-budget game at 3500 ms (max 3196 ms/turn); live `/api/ai-turn` on 12x12/4p in 3.3 s with `/api/health` answering in 3 ms meanwhile

## Phase 3.8: Research Bots #8 and #9
- [x] `research:campya-liberty-mc` (Kloetzer, Iida & Bouzy 2007): split-action UCT (movement / arrow levels), liberty-rule playouts (rescue own totems with 1–2 liberties, enclose enemy ones), isolated-totem pruning while contested regions exist, accessibility cut-off (`D1_me < D1_opp` + mobility) after 6 plies (24 in the endgame)
- [x] `research:guo-phased-uct` (Guo, Li & Bao 2011): fire-ratio phases (14/92, 50/92), opening book on the first battle turn (star points + centre), UCT K = 0.5 / 0.4 / 0.3 with retention 96/28 → 64/20 → 48/14, phase evaluations (mobility-led → t1 + t2 + mobility → territory), hierarchical rollout sampling
- [x] Registered in `bots/index.ts` (feeds `/api/models`, `chooseAiTurn`, the worker pool and the experiment runner); Lobby group label now counts the bots ("Research Algorithms (9 Papers)")
- [x] Tests: `server/tests/researchBots.test.ts` now 35 — playout-move legality (liberty rule, hierarchical sampling), isolated detection, Guo phases + book, both new bots on 6/10/12 × 2/4 tribes × both phases, 3500 ms and 5000 ms worker runs under the 5 s ceiling, 2-tribe matches and a 4-tribe 10x10 match
- [x] Verified: 10x10 experiment campya vs guo at 1500 ms (2 games, 1–1, 0% fallback, max 1357 ms/turn); Guo moved through book → Opening → Midgame → Endgame

## Phase 3.9: Round-Robin Research Tournaments
- [x] `npm run experiment -- --round-robin --models all-research|a,b,c...`: every unique 1v1 pair (9 bots = 36 pairs), `--games` per pair (default 2, seats swapped), matches saved with `--tag`
- [x] Round-Robin Leaderboard (rank, wins, losses, win %, avg Queen Voronoi, avg exclusive, avg/max think ms, fallback %) + head-to-head table; summary JSON `server/data/round-robin-<time>-<tag>.json` (config, leaderboard, head-to-head, match ids)
- [x] Verified: 9-bot round-robin on 6x6 at 100 ms (72/72 matches, 0% fallback, summary + 72 tagged match files); regular mode and argument errors unchanged

## Phase 3.10: General Mathematical Framework Benchmark Runner v1.0
- [x] Engine ruleset flag `burnOriginSquare?: boolean` (`GameConfig` / `GameState`, default `true`; `false` = standard Amazons, fire only on the arrow square), threaded through validation, elimination and `FastBoard` (incl. move-pair / playout / TT-legality generators); written to the state only when `false`
- [x] `server/src/benchmark/scenarios.ts`: 128 deterministic 10x10 2-player scenarios (4 totems/side, mulberry32 per-scenario seed), stratified 2×2×2 by centroid distance, pairwise spread (hull-area proxy) and symmetry index (8 strata × 16) → `server/data/benchmark/initial_scenarios.jsonl`
- [x] `server/src/benchmark/graphMetrics.ts`: empty-cell Queen graph, unnormalized-Laplacian Fiedler value (cyclic Jacobi, exact 0 for disconnected graphs, ~6 ms on 10x10), `is_partitioned` / `partition_turn`, 100-bit fire bitmask (`0x` + 25 hex)
- [x] Structured search stats: `ResearchTurn` now has `thinkTimeMs`, `simulations`, `searchNodes` (`AiDecision.searchStats`); `Clock` tracks sub-clock nodes and supports an optional deterministic node budget
- [x] Ablation flags in `agent_configs.json`: `disableOpeningBook` (Guo), `disableLibertyRule` (CAMPYA), `disableEnclosureMalus` (AMAZONG), `disableMoveGroups` (flat UCT in all Move-Group MCTS bots)
- [x] `npm run benchmark` (`--pilot` 360 games / `--full` 9,216 games, `--scenarios`, `--concurrency`, `--ruleset tribal-wars|standard-amazons`, `--bot-budget-ms`, `--node-budget`, `--agents`, `--version`), automatic resume (skips `game_id`s in `games.csv`, prunes rows of unfinished games, refuses a changed configuration), 7 output files + built-in output validation
- [x] Tests `server/tests/benchmark.test.ts` (13): Fiedler = 0 on disconnected graphs and analytical λ₂ (P_n, C_n, K_n, star, K_{m,n}, Q3), bitmask round trips, same-seed replays (seeded random agent + all 9 bots under a node budget through the worker pool), standard-Amazons engine/FastBoard parity, stats, ablations, resume
- [x] Verified: smoke run `--pilot --scenarios 1 --bot-budget-ms 200 --concurrency 4` → 72/72 games, 0 errors, 0 fallbacks, max think 216 ms, all 7 files with zero missing fields (~96 s)

## Phase 3.11: Python Research Analysis Pipeline (`/analysis`)
- [x] Full benchmark v1.0 completed: 9,216/9,216 games (dataset folder `server/data/benchmark/v1.0-tribal-wars-full/`)
- [x] Isolated venv `analysis/.venv` + `analysis/requirements.txt`; `analysis/.gitignore` keeps the venv and `output/` out of git
- [x] `common.py` (paths, `--version` / `--bootstrap`, loaders, scenario-cluster statistics, CSV/LaTeX tables, figure style)
- [x] `00_audit.py`, `01_phase_transition.py`, `02_opening_geometry.py`, `03_percolation.py`, `04_leaderboard.py`, `run_all.py` → `analysis/output/<version>/` (`RESULTS_SUMMARY.md`, `figures/` at 300 DPI, `tables/`, `results/`)
- [x] Verified on v1.0: 16 audit checks pass, 2 warnings (one 14,887 s turn with the only fallback, `s083-p19-sw1` turn 25); Bradley-Terry fit matches statsmodels, Holm matches statsmodels, region labelling matches a BFS on 1,500 boards; also runs end to end on a throwaway 1,152-game standard-Amazons set (100 ms budget, deleted afterwards)
- [x] Standard-Amazons benchmark `--version v1.0-amazons` (pilot: 2,304 games on 32 of the 128 scenarios, 3,500 ms) and `run_all.py --version v1.0-amazons`
- [ ] Optional: full 128-scenario Amazons run (9,216 games) to tighten the scenario-level comparisons (geometry, positional maps)

## Phase 3.14: Cross-Game Comparison (`analysis/05_cross_game_comparison.py`)
- [x] Paired design: Tribal Wars restricted to the same 32 scenarios ("TW-32", identical `game_id`s, agents and colours) vs Amazons ("AM-32"), joint scenario-cluster bootstrap for every difference; TW-128 as reference
- [x] Percolation: p_c (λ₂ < 0.01, army separation), event-time distributions, paired turn ratios AM/TW (2 = coverage scaling, 1 = turn scaling), Fiedler decay constant k on a common coverage window
- [x] Phase transition on the coverage scale: 3-feature turn-by-turn logits, R² landmarks (0.25/0.5/0.75), β(p) alignment test (same coverage vs same turn), peaks and dominant features
- [x] Opening geometry: slopes per SD for centroid / hull / symmetry in each game plus a paired slope-difference test, per-scenario score correlation, side-by-side D4-pooled positional heatmaps with permutation tests
- [x] Rankings: Bradley-Terry Elo per game, exact Spearman ρ / Kendall τ with bootstrap CIs, ΔElo per agent, pairwise head-to-head agreement
- [x] Outputs in `analysis/output/comparison/`: `CROSS_GAME_REPORT.md`, 8 figures at 300 DPI, 12 CSV + LaTeX tables, `results/05_cross_game.json` (~20 s run); regenerated the missing `analysis/output/v1.0/` with `run_all.py --version v1.0`

## Phase 3.15: Deep Dive & Mathematician's Technical Report (`analysis/06_deep_tribal_wars.py`, `analysis/07_mathematical_report.py`)
- [x] Full replay of all 349,835 turns with invariant checks (trapped counts never decrease, 100% agreement with logged metrics, fire coverage = 0.02 × turn, every partitioned position has λ₂ = 0 exactly)
- [x] Self-trapping & trail-induced attrition: per-turn trap attribution (dead-end moves, team-mates sealed, traps dealt), exact Spearman bot-level correlations with Holm, within-agent fixed-effects models, MCTS vs alpha-beta exact family contrast, mobility share vs Elo by regime (ρ = +0.97 **not reproduced**: +0.23 in regimes I–II, +0.73 in III)
- [x] First-move advantage & fairness frontier: joint Bradley-Terry + geometry models M0–M3 (first move, ΔC centroid, ΔH convex hull, symmetry), bootstrap Equilibrium Compensation Curve (ΔC* = 1.34 squares [0.81, 2.33])
- [x] 3-regime taxonomy (turns 1–14 / 15–28 / 29+ from the 03 p_c values): descriptives and pooled per-regime logits under population and per-game boundaries, Holm-corrected
- [x] Complexity bounds (TW vs AM), random-deletion null model for p_c, λ₂ step statistics, smallest region at first partition; outputs in `analysis/output/v1.0/deep_dive/` (~60 s run)
- [x] `TRIBAL_WARS_MATHEMATICAL_REPORT.md` + `.tex` in `analysis/output/`, generated from the 00–06 result files by one builder (14 tables, 8 figures, 26 numbered definitions/propositions/conjectures/problems); the `.tex` is ASCII-only but not compiled here (no TeX engine or pandoc installed)

## Phase 3.16: PDF Editions of the Mathematical Report (`analysis/08_build_pdfs.py`)
- [x] `07_mathematical_report.py` builds the document once per language: English `TRIBAL_WARS_MATHEMATICAL_REPORT.md` / `.tex` (unchanged) and a full Thai translation `TRIBAL_WARS_MATHEMATICAL_REPORT_TH.md` with the same numbers, table/figure/theorem numbering and formulas (the build asserts both editions stay in step)
- [x] `08_build_pdfs.py`: Markdown → HTML (math lifted out before Markdown, typeset with KaTeX), journal styling (Source Serif 4 / Sarabun, theorem boxes, booktabs-style tables, table of contents), headless Chrome via Playwright → A4 PDFs with running headers and page-numbered footers
- [x] Outputs `analysis/output/TRIBAL_WARS_MATHEMATICAL_REPORT_EN.pdf` (17 pages) and `_TH.pdf` (19 pages): 261/262 formulas, 14 tables, 8 figures, 26 theorem boxes each
- [x] Build-time checks fail the run on any KaTeX error, unloaded image, missing web font, raw TeX left in the PDF text, or too little Thai text; `--preview` rasterizes every page (+ contact sheets) to `analysis/output/_build/` — both editions inspected page by page
- [x] New packages in `analysis/requirements.txt`: `playwright`, `markdown`, `pypdfium2`

## Phase 4: Online Multiplayer (`/server` & `/client`)
- [ ] Implement Socket.IO Room Manager (`create_room`, `join_room`, `start_game`)
- [ ] Enforce server-authoritative move validation using `/shared/gameEngine.ts`
- [ ] Handle player disconnections and turn timers
- [ ] Add animations for movement trails, fire arrow trajectories, and elimination alerts

---

## Current Focus
- **Completed:** Phase 3.16 — PDF editions (`analysis/.venv/bin/python analysis/08_build_pdfs.py [--preview]`, after `07_mathematical_report.py`): English and Thai PDFs of the mathematical report in `analysis/output/`, verified for math, figures and Thai rendering. Needs network access (KaTeX from jsDelivr, fonts from Google Fonts) and Google Chrome or Playwright's Chromium.
- **Completed:** Phase 3.15 — deep dive (`analysis/.venv/bin/python analysis/06_deep_tribal_wars.py`) and the mathematician's technical report (`analysis/07_mathematical_report.py` → `analysis/output/TRIBAL_WARS_MATHEMATICAL_REPORT.md` / `.tex`). Main results: self-trapping is an endgame phenomenon (32 of 26,311 self-traps before the first partition); MCTS agents +220 Elo, gap opens only after p ≈ 0.29, no mechanism metric survives Holm; first move 41.6 Elo in the joint model, cancelled by a 1.34-square centroid offset; null model p_c 0.32 / 0.84 vs observed 0.286 / 0.570.
- **Completed:** Phase 3.11 — Python analysis pipeline (`analysis/.venv/bin/python analysis/run_all.py --version v1.0`) run on the full 9,216-game benchmark; findings in `analysis/output/v1.0/RESULTS_SUMMARY.md`.
- **Previously completed:** Phase 3.10 — Benchmark Runner v1.0 (`npm run benchmark -- --pilot|--full`), standard-Amazons ruleset flag, Fiedler/partition metrics, structured bot search stats, ablation flags. Tests: server 23 + 9 + 35 + 13, shared 34 + 10, simulation 50/50; `tsc --noEmit` clean in all packages; server build passes.
- **Completed:** Phase 3.14 — cross-game comparison (`analysis/.venv/bin/python analysis/05_cross_game_comparison.py`), report in `analysis/output/comparison/CROSS_GAME_REPORT.md`. Main results: percolation landmarks scale with fire coverage (turn ratio AM/TW 1.87–2.07, Fiedler k 15.9 vs 14.3 per unit coverage); R² rises in step with coverage, but Tribal Wars tops out at 0.72 against 0.94; agent rankings generalize (Spearman ρ = 0.88, Kendall τ = 0.72); opening-geometry effects are underpowered at 32 scenarios.
- **Next research step (optional):** full 128-scenario Amazons run to tighten the geometry / positional-map comparison.
- **Previously completed:** Phase 3.9 — `--round-robin` tournaments with leaderboard + summary JSON (`npm run experiment -- --round-robin --models all-research`).
- **Previously completed:** Phase 3.8 — research bots #8 `campya-liberty-mc` and #9 `guo-phased-uct` (9 research bots total). Tests: server 23 + 9 + 35, shared 34 + 10; `tsc --noEmit` and builds clean in all packages.
- **Previously completed:** Phase 3.7 — 7 deep-search research bots (Amazons papers adapted to Tribal Wars) with a 3–5 s anytime budget, worker threads, Lobby group, HUD indicator, experiment `--bot-budget-ms` / `--jsonl` / `--csv`. Tests: server 23 + 9 + 23, shared 34 + 10; `tsc --noEmit` and builds clean in all packages.
- **Previously completed:** Phase 3.6 — Live free-model discovery (Groq + OpenRouter), adaptive request profiles (no more 400/404 from retired models or unsupported params), Lobby Refresh Models + Custom Model ID. Server tests 23 + 9.
- **Previously completed:** Phase 3.5 — Research telemetry. Piece ids, Voronoi/mobility analytics in `/shared/telemetry.ts`, match archive + JSON/CSV export endpoints, `npm run experiment`, client auto-save and Victory-modal analytics/exports. `tsc --noEmit` clean and builds pass in all packages; tests: shared 34 + telemetry 10 + simulation 50/50, server 17 + 9.
- **Previously completed:** Phase 3 — AI Arena. `/server` Express API with offline bots + OpenRouter/Groq LLMs and fallback; `/client` AI seats, spectator pacing, Pause/Resume, reasoning log. `tsc --noEmit` clean in `/shared`, `/server`, `/client`; `npm run build` passes in `/server` and `/client`; tests: shared 31 + simulation 50/50, server 17.
- **Next Immediate Task:** Phase 4 — Socket.IO room manager (`create_room`, `join_room`, `start_game`) with server-authoritative validation (`multiplayer-sync` skill).
- **Known limits (research bots):** depth reached at 3.5 s is about 4–5 plies on 12x12/4 tribes and deeper on 6x6; search is selective (top-K / 50% pruning), so a reported "WIN"/"LOSS" is a proof only within the pruned tree. Multi-tribe search is paranoid (all opponents minimise our score). A turn uses ~92% of the budget (safety margin for the 5 s ceiling).
- **Known limits:** OpenRouter free models are frequently rate-limited upstream (HTTP 429) and some mandatory-reasoning models exceed the 10s budget (`LLM_TIMEOUT_MS`); those turns fall back to `offline:heuristic` and are flagged `fallback` in telemetry.

## Decisions & Notes Log
- **2026-12-18:** PDFs are rendered with headless Chrome + KaTeX rather than LaTeX (no TeX engine or pandoc on this machine; Chrome handles Thai line breaking and the Sarabun font natively). The Thai edition is generated from the same data by `07_mathematical_report.py` (text through `L(en, th)`, data labels through a Thai dictionary that raises on any missing key) instead of translating the generated Markdown by hand, so a data change cannot leave the two editions with different numbers. Figure-internal labels (matplotlib PNGs) stay in English in both editions; captions are translated. Playwright uses the installed Google Chrome first, so no browser download is needed.
- **2026-12-18:** Technical report is built by `analysis/07_mathematical_report.py` from the result JSON/CSV files (one document model rendered to Markdown and LaTeX), so the two versions cannot drift and every number is regenerated with the data. The brief's ρ = +0.97 (mobility vs Elo) is reported as not reproduced rather than reverse-engineered. Bot family (MCTS vs alpha-beta) is read from the data (playout counts on > 50% of turns). Regime boundaries come from the 03 p_c values (turns 14 / 28). Scenario s078 is partitioned at turn 0 (corner j10 walled by totems) and is disclosed, not dropped. The 14,887 s think time on the single fallback turn (s083-p19-sw1, turn 25) is most likely a host suspension (about 4.1 h), not search; it is disclosed and excluded from timing statements.
- **2026-12-18:** Cross-game comparison uses the 32 shared scenarios as a paired design (each Amazons game has a Tribal Wars twin with the same `game_id`), not TW-128 vs AM-32, so ruleset differences are not confounded with scenario sampling; both games are resampled jointly by scenario. "Coverage vs turn" is tested as the turn ratio AM/TW (2 = same fire coverage, 1 = same turn). A landmark the point estimate never reaches gets no CI (the bootstrap draws that reach it are a biased subset). The analysis uses 3 phase-transition features (`trapped_diff` left out, as requested), so its β values differ slightly from `01_phase_transition.py`.
- **2026-11-19:** Project initialized as **Tribal Wars**. Decided on Full-Stack TypeScript (`Next.js` client, `Node.js/Express/Socket.IO` server, pure TS `shared` engine) and OpenAI-compatible free LLM APIs (OpenRouter/Groq).
- **2026-11-19:** Core engine implemented. Public API: `createGame(config, random?)`, `createStateFromBoard`, `getValidActions`, `validateAction`/`isValidAction`, `applyAction` (throws `GameRuleError`), `tryApplyAction`, `hasValidAction`. `Math.random` is used only in `createGame` (injectable RNG for reproducible setups); initial placement is random over the whole board and retried until every player has a legal turn.
- **2026-11-19:** Elimination semantics: after each turn, every *opponent* of the mover who cannot complete move+shot is eliminated (fire is permanent and vacated squares become fire, so "stuck" is permanent; this matches "eliminated at start of their turn"). The mover is evaluated at their own next turn, so a mover who traps everyone else wins even if they are now stuck too (no draws).
- **2026-11-19:** `shared/package.json` switched to `"type": "module"` (required by the tsconfig's `verbatimModuleSyntax` + `nodenext`). Relative imports in `/shared` use `.js` extensions. Tests run with `npm test` in `/shared` (`npx tsx`); `tsx` is not a dependency of `/shared` (it is already in `/server` devDependencies).
- **2026-11-19:** Phase 1 verification: `npm run simulate` in `/shared` runs seeded (reproducible) matches and checks per-turn invariants (fire +2/turn, fire never disappears, piece counts constant, eliminated players truly stuck, current player always has a legal action). No engine changes were required.
- **2026-11-19:** **Snake Draft placement** added to match the official rulebook. `GameState` gained `phase`, `placementOrder`, `placementIndex`; `createGame` now defaults to `placementMode: 'MANUAL'` (empty board). `status` (`PLAYING`/`FINISHED`) still means "match running vs. over" and is independent of `phase`. If a totem is boxed in by the draft, that player is eliminated as the battle starts and the turn passes clockwise.
- **2026-11-19:** `/client` imports the engine via the `@shared/*` tsconfig path alias; `next.config.ts` sets `turbopack.root` to the repo root so Turbopack can resolve `../shared`. No new npm dependencies (font: Cinzel via `next/font/google`).
- **2026-11-19:** UI structure: `useLocalMatch` (reducer: engine state + turn step + battle log) → `MatchScreen` (`Board`, `Hud`, `VictoryModal`); SVG art (totems, fire tokens, torches, spears) lives in `components/art.tsx` with shared gradients in a single hidden `<defs>`.
- **2026-11-19:** Phase 3 AI Arena. LLMs choose an index from an engine-ranked shortlist (top 20 actions / top 15 placements) because 12x12 boards have thousands of legal actions. Heuristic bots live in `/shared/aiBots.ts` so the server and the browser fallback share them. API contract types live in `/shared/apiTypes.ts`.
- **2026-11-19:** AI turn pacing is client-side for local matches (`MatchConfig.aiDelayMs`); CLAUDE.md's server-side delay applies to Phase 4 online rooms. Client API base URL: `NEXT_PUBLIC_API_URL` (default `http://localhost:4000`); server CORS: `CLIENT_ORIGIN` (default `http://localhost:3000`).
- **2026-11-19:** `/server` switched to `"type": "module"`; `tsc` builds with `rootDir: ".."` into `dist/server` + `dist/shared`. Inside `/shared`, cross-file imports use `.ts` extensions (Turbopack can't resolve `.js` → `.ts`), with `rewriteRelativeImportExtensions` in the shared/server tsconfigs and `allowImportingTsExtensions` in the client tsconfig.
- **2026-11-21:** Research telemetry. `GameState` gained `pieces` (persistent ids, deployment order, so a `RANDOM` spawn can be replayed). Metrics are computed only in `/shared/telemetry.ts`; the server never trusts client numbers — `POST /api/matches` replays the submitted decisions through the engine and rebuilds the whole log (illegal/unfinished logs → 400, duplicate id → 409). Server copy and client export are byte-identical JSON.
- **2026-11-21:** Metric definitions: Voronoi sources are the totems of *active* tribes (eliminated tribes own nothing); exclusive regions use 8-connected empty components bordered by exactly one active tribe; legal action counts are exact move-arrow pairs (Σ over destinations of their Queen rays — verified against brute force); `opponentsMobilityDelta = after − before` (negative = options taken away). Directions use algebraic notation: `N` = higher rank (row + 1). `thinkTimeMs`: human = time since the decision became available; AI = request/compute latency without spectator pacing; `null` for random spawns.
- **2026-11-21:** Match archive path: `MATCH_DATA_DIR` (default `server/data/matches`, gitignored). `/api/matches*` accepts JSON bodies up to 8 MB; other routes keep the 64 KB limit.
- **2026-11-21:** Groq retired `llama-3.3-70b-versatile`, `llama-3.1-8b-instant` and `mixtral-8x7b-32768` (cause of the 404/400 fallbacks in early research logs). Model lists are now discovered live; `GROQ_MODELS` / `OPENROUTER_MODELS` only override the curated fallback. Root cause of most "empty reply" failures was free reasoning models spending the whole `max_tokens` budget on reasoning, not `response_format` (which was never sent) — fixed with per-model reasoning controls (`max_tokens` raised to 2048).
- **2026-11-22:** Research bots run server-side only (no client copy): CPU search for 3–5 s would freeze the browser, and the client falls back to `offline:heuristic` if the server is unreachable. Adaptations to Tribal Wars: a turn burns two squares (vacated square + arrow), so territory "turn" values are ⌊squares / 2⌋; a blocker leaving its territory seals it with fire, so blocker territories are discounted rather than lost; 3–4 tribes use paranoid search against the union of opponents. Placement uses up to 50% of the budget (a draft has up to 24 picks). No new dependencies (`node:worker_threads` only).
- **2026-12-02:** Benchmark v1.0 decisions. White = P1 moves first from fixed scenarios (no draft); every unique agent pair plays each scenario twice with colours swapped; game seed = `deriveSeed(scenario seed, pair, swap)` (only stochastic agents use it — research bots are seeded from the position hash). Time-budgeted searches are not bit-reproducible across machines/loads, so `--node-budget` makes searches stop on node counts instead (deterministic; the time budget remains a safety cap). `branching_factor` = legal (from, to) movement pairs (move-group layer 1); `mobility_*` = Σ Queen reach; Voronoi margins are White − Black over empty squares (ties neutral). A bot that misses the 5 s ceiling is replaced for that turn by `offline:heuristic` (`fallback: true`, noted in `error_msg`). Output lives in gitignored `server/data/benchmark/<version>/`; the 200 ms smoke run used `--version v1.0-smoke` so the default pilot folder stays free for the 3500 ms sign-off (resume refuses a different budget in the same folder).
- **2026-11-22:** Bots #8/#9. CAMPYA's "isolated" totems are the ones that border no contested region (closed single-tribe pockets); they are pruned only while some contested region exists, so endgame filling still works. Guo's n_bars thresholds (14 and 50 of 92 free squares on 10x10) are applied as fire ratios so they scale to 6x6 and 12x12; the book move is played only when the Opening phase coincides with our first battle turn.
- **2026-12-16:** Analysis decisions. `--version v1.0` resolves to the folder `v1.0-tribal-wars-full` through `VERSION_ALIASES` in `analysis/common.py` (used only when the exact folder is missing). Games on one scenario are not independent, so CIs resample or cluster by scenario. Phase-transition fits exclude terminal positions (the loser has no move, which leaks the result); β weights are interpreted only while VIF < 10, because the Voronoi Queen and King margins converge once the armies separate. The turn range covers fire coverage up to 0.90 (turns 1–45 here, 1–90 in standard Amazons). `is_partitioned` fires when any pocket is cut off (median 24 turns left), so `03_percolation.py` also measures real army separation. p_c = coverage at which 50% of games have had the event (a logistic midpoint is biased because ~13% of games never separate). Fire coverage is exactly 0.02 × turn, so the two cannot be separated statistically.
