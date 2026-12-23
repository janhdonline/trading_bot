# plan.md: Agent-Native Modular Quant OS (v2.5 — Final Production Blueprint)

> **SINGLE SOURCE OF TRUTH FOR CODING AGENTS**
> Read this entire specification before writing a single line of code. Execute strictly in **Gated Sprints (Sprint A → Sprint B → Sprint C)** without inventing unverified results, without pausing for external API keys, and without violating any Hard Invariant or 2026 Technical Gotcha.

---

## 0. Mission, Reality Check & Hard Invariants

**Mission:** Build a lightweight, modular, agent-native **Crypto Quant & AI Decision Framework** that syncs with demo exchanges, live charts, free RSS news feeds, and plug-and-play analysis modules—delivering clear, high-conviction **Trade Decision Dossiers** in an All-in-One Dashboard (`http://127.0.0.1:8000`).

**Honest Claims:** No trading system guarantees profit or high win rates in crypto. This OS is a **decision-clarity and drawdown-protection engine** built on extreme selectivity (`WAIT` by default), strict capital risk limits (`0.5%–1.0%` per trade), `R:R >= 1:2` structure checks, deterministic fact-checking, and honest Shadow Tracking.

### 5 Hard Invariants (NEVER violate under any future upgrade)
1. **Paper / Demo Mode Only:** Never enable live real-money trading, never accept exchange keys with withdrawal permissions, and never place real orders automatically.
2. **Co-Pilot Default (Human-in-the-Loop):** Default execution is 1-click Approve/Reject in the Dashboard or Telegram. AI is strictly an **Analyst & Risk Veto Advisor**—it can NEVER override `core/risk_engine.py`.
3. **Zero Secret Leakage:** Never send `.env`, API keys, tokens, or passwords to any LLM, log file, git commit, or UI `GET` response. Mask keys in UI (`sk-••••last4`) and encrypt UI-saved secrets with Fernet (`SETTINGS_MASTER_KEY`).
4. **Honest Verification:** Never fabricate test outputs, backtest numbers, or browser-verification claims. Every layer gate requires real command output saved to `reports/gates/L<n>.txt`.
5. **Core Protection:** Third-party GitHub repos and plugins must live strictly inside `plugins/<name>/` behind the **Plugin Circuit Breaker**—never directly inside `core/`.

---

## 1. Host Environment & Gated Sprint Protocol

- **Target Host:** Arch Linux x86_64 (`~7.57 GiB RAM`), `fish` shell.
  - **Shell Rule:** NEVER instruct the user to run bash `source .env`. All helper scripts MUST start with `#!/usr/bin/env bash` and load `.env` safely via `set -a; source .env; set +a` inside the bash script itself.
- **RAM-Conscious Architecture:** Keep the default stack lightweight (`< 1.5 GiB RAM`). Heavy headless Chromium (`Playwright`) MUST be **OFF by default (Optional Plugin/Test Tool)**. Use fast HTTP/RSS APIs by default.
- **Gated Sprint Execution (Prevents Rate-Limits, Context Drift & Loops):**
  - Execute **one sprint at a time** and **STOP** at the end of each sprint for human review + Git checkpoint:
    - **Sprint A:** Layer 1 (Core OS & Brain) + Layer 2 (Sync Connectors & Starter Plugins)
    - **Sprint B:** Layer 3 (Encrypted LLM Client, Anti-Sycophancy AI Council & Knowledge Base)
    - **Sprint C:** Layer 4 (All-in-One Dashboard + E2E Verification) + Layer 5 (QuantStats Lab, Ops Kit & Docs)
  - **Non-Blocking Keys:** Do NOT ask onboarding questions or block on missing external LLM/Exchange API keys. Verify adapters using comprehensive mocked tests and leave live AI in `UNCONFIGURED_SAFE_HOLD` until configured via the Dashboard UI.
  - **Failure Circuit Breaker:** Pause immediately if a hard safety/risk/contract gate fails after **3 fix attempts**. For non-safety issues, log a documented exception in `reports/exceptions.md` and continue.
- **Context & Git Hygiene:** Redirect verbose build/test logs to `logs/<step>.log 2>&1` and inspect only `tail -n 20`. Commit after each verified layer (`<type>(l<n>): <summary>`). Tag `v2.5.0` at Layer 5.

---

## 2. Verified 2026 Tech Stack & Mandatory Gotchas (STRICT)

Agents MUST strictly follow these pinned libraries and API patterns to avoid known 2026 breaking changes:

| Domain | Mandatory Rule / Pin | What to AVOID |
| :--- | :--- | :--- |
| **Python & Packaging** | Python 3.11+, `pydantic>=2.7`, `fastapi`, `uvicorn`, `httpx`, `cryptography` (Fernet), `ccxt>=4.4`, `ruff`, `pytest`, `pytest-asyncio` | Unpinned legacy Pydantic v1 syntax |
| **Technical Analysis** | **`pandas-ta-classic`** (`plugins/ta_indicators/`) | Abandoned/closed-source `pandas-ta` |
| **Performance Analytics** | **`quantstats>=0.0.83`** (`plugins/quantstats_report/`) | Older `quantstats` (broken with pandas 2.x) |
| **Bybit V5 Demo** | **`exchange.enable_demo_trading(True)`** (`api-demo.bybit.com`) with `accountType='UNIFIED'` | `set_sandbox_mode(True)` (routes to Testnet & throws `retCode: 10003`) |
| **Binance Fallback** | Separate config for `demo-api.binance.com` or `testnet.binance.vision`; track `X-MBX-USED-WEIGHT` header | Ignoring weight headers (causes HTTP `429`/`418` IP bans) |
| **News & Social Feeds** | **Default Free:** Direct crypto RSS (`crypto_rss.py` — CoinDesk, Cointelegraph, Decrypt). **Optional:** `cryptopanic.py` (Paid API), `reddit_rss.py` (Best-effort + long exponential backoff for `403`/`429`) | Relying on CryptoPanic free tier (discontinued in 2026) |
| **Frontend Charting** | **TradingView Lightweight Charts v5** (ESM/UMD v5): Use Unified Series API (`chart.addSeries(LightweightCharts.CandlestickSeries, opts)`) and `createSeriesMarkers()` plugin | Legacy v4 syntax (`chart.addCandlestickSeries()`, `series.setMarkers()`) |
| **SQLite WAL + Docker** | Bind-mount the **entire directory** (`./shared_state:/app/shared_state`). Enforce on every connection: `PRAGMA journal_mode=WAL;`, `PRAGMA synchronous=NORMAL;`, `PRAGMA busy_timeout=5000;`, `PRAGMA foreign_keys=ON;` | Mounting only `./shared_state/quant.db` (breaks `.db-wal`/`.db-shm` locking) |
| **Prompt-Injection Firewall** | Wrap all external news/social text in `<untrusted_market_data>...</untrusted_market_data>`, **strip/escape any closing tags** (`</untrusted_market_data>`) from raw text, deduplicate, and enforce strict Pydantic JSON output from LLMs | Passing raw social text directly into system/user prompts |

---

## 3. Concise Agent-Native System Brain (`.system_brain/` & `AGENTS.md`)

Keep `.system_brain/` files **short, bulleted, and fact-dense** (target `< 80` lines each) so future agents load full context without token bloat:

1. **`.system_brain/INVARIANTS.md`:** The 5 Hard Invariants + "5-Second Decision Rule" UX standard.
2. **`.system_brain/MODULE_MAP.md`:** 1-line responsibility, inputs, outputs, and file boundary per folder/plugin.
3. **`.system_brain/GOTCHAS.md`:** Exact checklist of Section 2 library/API rules (`enable_demo_trading`, `pandas-ta-classic`, Lightweight Charts v5, SQLite folder mount, `fish` shell).
4. **Per-Module `manifest.yaml`:** Every plugin and connector folder MUST contain a `manifest.yaml`:
   ```yaml
   module_id: ta_indicators
   type: plugin # plugin | exchange | social | llm
   why_it_exists: Computes EMA, ADX, RSI, ATR, VWAP via pandas-ta-classic
   inputs: [MarketSnapshot]
   outputs: [PluginSignal]
   conditions: ["timeout_sec <= 3", "no_network_calls"]
   test_cmd: "pytest tests/plugins/test_ta_indicators.py -q"
   ```
5. **`AGENTS.md` (Mandatory 5-Step Safe Upgrade Loop):**
   - **Step 1:** Read `.system_brain/*` and the target module's `manifest.yaml`.
   - **Step 2:** State in 3 lines what changes, which module is touched, and which invariants apply.
   - **Step 3:** Edit only the target plugin/adapter (keep files `< 300` lines, strictly typed, clean).
   - **Step 4:** Run `./scripts/verify_upgrade.sh` (ruff + Pydantic contract tests + risk-guard tests + target unit tests).
   - **Step 5:** Update `MODULE_MAP.md` (and `GOTCHAS.md` if a new bug was discovered) before committing.

---

## 4. Exact Modular Repository Layout

```text
├── plan.md / AGENTS.md / AGENT_STATE.json / TASK_BOARD.md
├── pyproject.toml / requirements.txt / Dockerfile / docker-compose.yml
├── .env / .env.example / .gitignore / .gitattributes
├── .system_brain/
│   ├── INVARIANTS.md
│   ├── MODULE_MAP.md
│   └── GOTCHAS.md
├── config/
│   ├── modules.yaml                # ON/OFF switches, weights, and timeouts for all plugins/feeds
│   ├── risk_limits.json            # Hard risk parameters (protected by sha256)
│   ├── risk_limits.sha256          # Integrity hash verified at startup by risk_engine.py
│   └── events_calendar.json        # FOMC / US CPI dates (HIGH impact macro gate)
├── core/                           # PROTECTED: pure schemas, interfaces, risk guard, registry
│   ├── __init__.py
│   ├── schemas.py                  # MarketSnapshot, PluginSignal, FactSheet, TradeDossier, RiskVerdict
│   ├── interfaces.py               # BasePlugin, BaseExchange, BaseSocialFeed, BaseLLM
│   ├── risk_engine.py              # Hardcoded sizing (0.5%-1%), heat cap (2.5%), kill-switch
│   ├── circuit_breaker.py          # Async Plugin Circuit Breaker (3s timeout, failure isolation)
│   ├── registry.py                 # Auto-loads enabled modules from config/modules.yaml
│   └── db.py                       # SQLite WAL connection helper + schema migrations
├── connectors/                     # Platform & External Sync Adapters
│   ├── exchanges/
│   │   ├── bybit_demo.py           # CCXT Bybit V5 Demo (enable_demo_trading(True))
│   │   └── binance_spot.py         # CCXT Binance demo/testnet fallback + weight tracker
│   ├── social/
│   │   ├── firewall.py             # Tag-stripping <untrusted_market_data> Firewall & dedup
│   │   ├── crypto_rss.py           # Default free crypto news RSS feed parser
│   │   ├── cryptopanic.py          # OPTIONAL/PAID CryptoPanic adapter
│   │   ├── reddit_rss.py           # OPTIONAL best-effort Reddit .rss (long backoff)
│   │   └── telegram_sync.py        # Outbound alerts + Co-Pilot Approve/Reject notifications
│   └── llm/
│       └── universal_llm.py        # Fernet decrypt, hot-reload, Tier-1/Tier-2, backoff, safe-hold
├── plugins/                        # Plug-and-Play Analysis Modules
│   ├── _template_plugin/           # Copy-ready template (manifest.yaml + adapter.py + test)
│   ├── ta_indicators/              # pandas-ta-classic (EMA 20/50/200, ADX, RSI, ATR, VWAP)
│   ├── market_structure/           # Swing S/R, BOS, Room-to-Run (R:R >= 1:2 check)
│   ├── derivatives_radar/          # Funding rate (> +0.05% veto), OI delta, squeeze detector
│   ├── macro_regime/               # BTC regime (TREND/RANGE/CHOP/HIGH-VOL) + FOMC/CPI ±2h gate
│   └── quantstats_report/          # quantstats>=0.0.83 drawdown & performance analytics
├── intelligence/                   # Deep Knowledge & Decision Engine
│   ├── fact_builder.py             # Runs plugins via Circuit Breaker -> 1 compact FactSheet
│   ├── ai_council.py               # 1-2 round debate: Bull vs Bear vs Risk Judge (Pydantic JSON)
│   └── knowledge_base.py           # SQLite WAL: Similar-Case match, Loss Autopsy, Shadow Tracker
├── dashboard/                      # All-in-One Decision Dashboard
│   ├── api/                        # FastAPI, Basic Auth, IP lockout, SSE /api/stream, Settings API
│   └── ui/                         # Single-file dark-mode SPA + Lightweight Charts v5
├── shared_state/                   # Bind-mounted folder: quant.db (WAL) + encrypted settings
├── scripts/                        # verify_upgrade.sh, backup.sh, deploy_vps.sh, vps_watchdog.sh
├── tests/                          # core/, plugins/, connectors/, intelligence/, e2e/
├── docs/                           # USER_GUIDE.md, ARCHITECTURE.md, VERSIONS.md
├── reports/                        # gates/, ui/, decisions.md, exceptions.md
└── logs/                           # AGENT_ACTION_AUDIT.log & service logs
```

---

## 5. Deterministic Risk Engine & 4-Layer Intelligence Spec

Default verdict is ALWAYS **`WAIT — NO CLEAR EDGE`**.

### 5.1 Deterministic Risk Engine (`core/risk_engine.py`)
- Verifies `config/risk_limits.json` against `config/risk_limits.sha256` on startup (fails closed if tampered).
- **Position Sizing:** Strictly `0.5%` to `1.0%` of demo equity risked per trade based on `abs(entry - stop_loss)`.
- **Portfolio Heat Cap:** Rejects any new trade if total open risk exceeds `2.5%` of equity.
- **Hard Vetoes (Cannot be overridden by AI):**
  - `R:R < 2.0` -> `VETO_LOW_RR`
  - Orderbook spread `> 0.12%` -> `VETO_HIGH_SPREAD`
  - Funding rate `> +0.05%` (for longs) -> `VETO_CROWDED_FUNDING`
  - Active `MACRO_EVENT` (±2h of FOMC/CPI) -> `VETO_MACRO_WINDOW`
  - Kill-Switch state `SOFT` or `HARD` -> `VETO_KILL_SWITCH` (requires explicit typed `RESUME` to clear).

### 5.2 4-Layer Intelligence Pipeline
1. **Market Regime Gate (`plugins/macro_regime/`):** Classifies market into `TREND_UP`, `RANGE`, `CHOP_HIGH_VOL`, or `MACRO_EVENT`.
2. **Compact Fact-Builder (`intelligence/fact_builder.py`):** Runs all enabled plugins concurrently through `CircuitBreaker` (`3.0s` timeout per plugin). Produces one compact numeric `FactSheet` covering:
   - Multi-timeframe trend (`4h / 1h / 15m`)
   - Key S/R & **Room-to-Run (`R:R >= 1:2`)**
   - Liquidity & spread (`<= 0.12%`)
   - Derivatives squeeze radar (Funding & OI delta)
   - Sanitized News/Social Pulse (via `firewall.py`)
   - Historical Similar-Case hit-rate from `quant.db`
3. **Anti-Sycophancy Two-Tier AI Council (`intelligence/ai_council.py`):**
   - **Tier 1 (Fast Scanner):** Periodically scans pairs (`BTC/USDT, ETH/USDT, SOL/USDT`, configurable) using deterministic rules or a fast model.
   - **Tier 2 (Deep Council — max 1–2 rounds):** Triggered only on A+ candidates or when user clicks **`Deep Analyze Now`**.
     - *Market Analyst (Bull)* & *Bear Prosecutor* receive the **exact same compact `FactSheet`**.
     - Both MUST output strict JSON containing: `arguments` (3 data-backed bullets) and **`change_of_mind_condition`** (1 concrete falsifiable fact that would flip their stance).
     - Supports configuring **different models/providers** for Bull vs Bear to eliminate sycophantic convergence.
     - *Chief Risk Judge* synthesizes both sides + `FactSheet` into a Pydantic-validated `TradeDossier`: verdict (`A+ BUY ZONE` | `WAIT` | `TRAP — AVOID`), `confidence` (`0–100`), logical invalidation stop, and plain-English summary.
4. **Empirical Knowledge Base & Shadow Tracker (`intelligence/knowledge_base.py`):**
   - Stores both **Approved (Demo)** trades and **Rejected** signals in SQLite WAL (`quant.db`).
   - Evaluates outcomes at `+1h`, `+6h`, and `+24h`.
   - Generates structured, rule-based **Loss Autopsy** lessons on losing trades and matches new setups against past similar regimes.

---

## 6. All-in-One Decision Dashboard (`http://127.0.0.1:8000`)

- **Security:** FastAPI + HTTP Basic Auth (`DASHBOARD_PASSWORD` from `.env`) + 5-attempt/min IP lockout + CSP headers + `X-Requested-With: quant-ui` CSRF check on all `POST`/`PUT`/`DELETE` routes.
- **Realtime:** Server-Sent Events (`GET /api/stream`, 2s heartbeat) pushing live status, prices, and dossiers.
- **UI:** Single-file responsive dark-mode SPA with **5 clean tabs**:
  1. **Decision Hub (Home):**
     - Left: Interactive **TradingView Lightweight Charts v5** (candles + Entry Zone, SL, TP1/TP2, S/R overlays).
     - Right: **Trade Decision Dossier** — bold verdict badge (`A+ BUY ZONE` / `WAIT` / `TRAP — AVOID`), 5 transparent score bars (`Structure`, `R:R & Liquidity`, `Derivatives`, `Social Pulse`, `History Match`), **"Why It Works"** vs **"Key Risks"**, and calculated Safe Position Size.
     - Controls: `Deep Analyze Now`, `Execute Demo Trade (Co-Pilot)`, `Reject & Shadow Track`, and persistent `SOFT / HARD` Kill-Switch with typed `RESUME`.
  2. **News & Macro Pulse:** Free crypto RSS feed, optional Reddit/CryptoPanic status, bull/bear/rumor tags, and upcoming FOMC/CPI countdown.
  3. **Plugin Store:** Live cards loaded from `manifest.yaml` & `config/modules.yaml` showing status, last latency, weight slider, and 1-click ON/OFF toggle.
  4. **Integrations & API Center (Zero-Code Config):**
     - **AI Providers:** Presets (`OpenRouter`, `OpenAI`, `DeepSeek`, `Groq`, `Custom`), Base URL, masked API Key, Tier-1 / Tier-2 Bull / Tier-2 Bear / Judge model selectors, `Fetch Models`, `Test Connection` (latency + plain-English error), `Save & Hot-Reload` (Fernet-encrypted to `shared_state/llm_config_enc.json`). Honest `User-Agent: ApexQuantLab/2.5`.
     - **Exchange Sync:** Bybit V5 Demo (`enable_demo_trading`) & Binance Demo/Testnet encrypted keys + `Test Sync`.
     - **Telegram Sync:** Bot Token & Chat ID (encrypted) + `Send Test Alert`.
  5. **Knowledge Journal & QuantStats Lab:** Demo trade history, Shadow Signal precision tracker, Loss Autopsy lessons, and `quantstats>=0.0.83` drawdown/win-rate/R:R analytics.

---

## 7. Gated Sprint Roadmap (L1 → L5)

Every layer MUST end with: real gate output saved to `reports/gates/L<n>.txt`, updated `TASK_BOARD.md` + `AGENT_STATE.json` + `logs/AGENT_ACTION_AUDIT.log`, `./scripts/verify_upgrade.sh` passing, and a clean Git commit.

### Sprint A — Layer 1 & Layer 2 (Core OS + Sync + Starter Plugins)
- **Layer 1 (Core OS & Agent Brain):**
  - Create exact Section 4 repo layout, `.system_brain/*`, `AGENTS.md`, `.gitignore`, `.gitattributes`, `docs/VERSIONS.md`, `.env` (auto-generating Fernet `SETTINGS_MASTER_KEY` and strong `DASHBOARD_PASSWORD` if missing), `.env.example`, `config/modules.yaml`, locked `config/risk_limits.json` + `.sha256`, `config/events_calendar.json`, `core/*` (schemas, interfaces, risk engine, circuit breaker, registry, SQLite WAL `db.py`), and `./scripts/verify_upgrade.sh`.
  - **Gate (`reports/gates/L1.txt`):** `./scripts/verify_upgrade.sh` passes ruff + all core schema, risk sizing, heat cap, sha256 tamper, kill-switch, and circuit-breaker tests.
  - **Commit:** `chore(l1): core os, system brain, and risk engine`
- **Layer 2 (Sync Connectors, Firewall & Starter Plugins):**
  - Build `connectors/exchanges/` (`bybit_demo.py` using `enable_demo_trading(True)`, `binance_spot.py` with weight tracking), `connectors/social/` (`firewall.py` with tag-stripping, `crypto_rss.py` default, optional `cryptopanic.py` & `reddit_rss.py`, `telegram_sync.py`), and `plugins/` (`_template_plugin/`, `ta_indicators/` using `pandas-ta-classic`, `market_structure/`, `derivatives_radar/`, `macro_regime/`)—each with `manifest.yaml` and unit tests.
  - **Gate (`reports/gates/L2.txt`):** Mocked + safe public-endpoint tests pass for CCXT sync, prompt-injection firewall (including closing-tag escape test), and all 4 starter plugins (including isolated crash/timeout test via Circuit Breaker).
  - **Commit:** `feat(l2): exchange/social sync, firewall, and starter plugins`
- **CHECKPOINT:** Stop and report Sprint A summary to user before starting Sprint B.

### Sprint B — Layer 3 (Deep Intelligence & Knowledge Base)
- **Layer 3 (Encrypted LLM, Anti-Sycophancy Council & Knowledge Base):**
  - Build `connectors/llm/universal_llm.py` (Fernet decrypt, hot-reload, Tier-1/Tier-2, 3x exponential backoff, `UNCONFIGURED_SAFE_HOLD` / `OFFLINE_SAFE_HOLD` recovery), `intelligence/fact_builder.py`, `intelligence/ai_council.py` (Bull vs Bear with mandatory `change_of_mind_condition` + Chief Risk Judge Pydantic JSON + deterministic risk veto enforcement), and `intelligence/knowledge_base.py` (SQLite WAL Similar-Case matching, Loss Autopsy, Shadow Tracker).
  - **Gate (`reports/gates/L3.txt`):** Pytest passes Fernet encryption/decryption, hot-reload, outage recovery, full Fact-Sheet → Council Dossier pipeline (mocked), risk veto override prevention, and Shadow Tracking.
  - **Commit:** `feat(l3): anti-sycophancy ai council and empirical knowledge base`
- **CHECKPOINT:** Stop and report Sprint B summary to user before starting Sprint C.

### Sprint C — Layer 4 & Layer 5 (Dashboard + QuantStats + Ops + Closeout)
- **Layer 4 (All-in-One Decision Dashboard & Browser Verification):**
  - Build `dashboard/api/` (FastAPI, Basic Auth, IP lockout, SSE `/api/stream`, all 5 tabs' endpoints + encrypted Settings APIs) and `dashboard/ui/` (single-file dark-mode SPA with **TradingView Lightweight Charts v5**). Build `Dockerfile` and `docker-compose.yml` (`quant-net`, bind-mounting `./shared_state:/app/shared_state`, publishing ONLY `127.0.0.1:8000`).
  - **Gate (`reports/gates/L4.txt`):** Start stack, verify via headless browser/Playwright (`tests/e2e/`)—test login, Lightweight Charts v5 render, mocked `Deep Analyze Now`, Plugin ON/OFF toggle, saving/testing a mocked AI provider in Settings, Kill-Switch & `RESUME`, `< 300ms` load, 0 console errors; save screenshots to `reports/ui/`.
  - **Commit:** `feat(l4): all-in-one decision dashboard with lightweight charts v5`
- **Layer 5 (QuantStats Lab, Ops Kit, Docs & Closeout):**
  - Build `plugins/quantstats_report/` (`quantstats>=0.0.83`, with `manifest.yaml`), `scripts/backup.sh` (+ automated restore test), `scripts/deploy_vps.sh` (Docker + SSH-only firewall + SSH tunnel guide), `scripts/vps_watchdog.sh`, `docs/USER_GUIDE.md`, and `docs/ARCHITECTURE.md`.
  - **Gate (`reports/gates/L5.txt`):** Backup/restore test passes, `./scripts/verify_upgrade.sh` 100% green, tag `v2.5.0`, print **"PROJECT v2.5.0 COMPLETE"** with gate summary and Dashboard URL (`http://127.0.0.1:8000`).

---

## 8. Copy-Ready Launch Prompts for Your Coding Agent

### Sprint A Prompt (Start Here)
> Read `plan.md` (v2.5) completely. Execute **ONLY Sprint A (Layer 1 + Layer 2)**. Strictly enforce Section 2 gotchas (`pandas-ta-classic`, CCXT `enable_demo_trading(True)`, SQLite WAL pragmas, tag-stripping firewall, free crypto RSS default, `#!/usr/bin/env bash` scripts). Save real gate outputs to `reports/gates/L1.txt` and `reports/gates/L2.txt`, commit both layers, and **STOP** for my review before Sprint B.

### Sprint B Prompt (After Sprint A Review)
> Sprint A is approved. Read `.system_brain/*` and `plan.md` (v2.5). Execute **ONLY Sprint B (Layer 3)**. Build `universal_llm.py`, `fact_builder.py`, `ai_council.py` (with mandatory `change_of_mind_condition` and Pydantic JSON validation), and `knowledge_base.py`. Save real gate output to `reports/gates/L3.txt`, commit Layer 3, and **STOP** for my review before Sprint C.

### Sprint C Prompt (After Sprint B Review)
> Sprint B is approved. Read `.system_brain/*` and `plan.md` (v2.5). Execute **Sprint C (Layer 4 + Layer 5)**. Use **TradingView Lightweight Charts v5** unified series API, bind-mount `./shared_state:/app/shared_state` in `docker-compose.yml`, use `quantstats>=0.0.83`, and verify the Dashboard E2E. Save real gate outputs to `reports/gates/L4.txt` and `reports/gates/L5.txt`, commit both layers, tag `v2.5.0`, and print the final completion summary.