# ApexQuantLab v9.2.0 Final — Implementation Plan

**Goal:** Zero-Loophole, Simple-English, `$50` Micro-Account Ready, Desktop + iPhone Equal UX, Real-Execution-Safe & Edge-Validated Dashboard.

## Non-Negotiable Constraints
- No new trading indicators and no 6th agent.
- Preserve `config/risk_limits.json` SHA-256 lock (`sha256sum -c config/risk_limits.sha256`) and all 107 existing pytest tests.
- All Binance filters (`LOT_SIZE`, `PRICE_FILTER`, `MIN_NOTIONAL`) computed dynamically from exchange filters (no hardcoded magic numbers).
- Strict phase discipline: **implement 1 phase -> new pytest pass -> `node --check` -> `./scripts/verify_upgrade.sh` -> git commit**.

---

## Phase 1: `$50` Micro-Account Engine, Realistic Friction, Cash Ledger & Cloud-First Sync
- **Files:** `intelligence/paper_broker.py`, `intelligence/knowledge_base.py`, `core/db.py`, `core/firestore_sync.py`, `dashboard/api/app.py`, `tests/intelligence/test_v92_phase1_micro_ledger.py`.
- **Deliverables:**
  - Realistic fill friction: Entry at `best_ask * 1.0005` (fallback `last * 1.0008` when L2 empty), Exit at `best_bid * 0.9995`, real `0.10%` entry + `0.10%` exit (`0.20%` round-trip) Binance Spot fee, tracking both `gross_pnl_usd` and `net_pnl_usd`.
  - Spread & Fee-Drag Gate: flag/block setups when spread `> 0.15%`, round-trip fee `> 15%` of expected TP profit, or SL distance `< 0.60%`.
  - Atomic `POST /api/paper/reset` (default `$50`, presets `$50 / $100 / $500 / $10,000`): archives prior positions/orders/journal cleanly (SQLite + Firestore), resets `starting_equity_usd`, `daily_pnl = 0`, `kill_switch = ACTIVE`, `peak_equity = starting_equity_usd`.
  - Cash Reservation: `available_cash = total_cash - open_cost - armed_reserved_cost`; block over-allocation.
  - 5-second Idempotency Guard on `/api/paper/open`, `/api/orders/arm`, `/api/orders/{id}`, `/api/kill-switch`.
  - Cloud-First Firestore Restore Lock in `core/firestore_sync.py` so an un-restored empty local DB never overwrites Firestore on startup.

## Phase 2: Zero-Loophole Binance Spot Execution, Fee-Dust OCO & Crash-Safe State Machine
- **Files:** `connectors/exchanges/binance_spot_filters.py`, `connectors/exchanges/binance_live_spot.py`, `dashboard/api/app.py`, `tests/connectors/test_v92_phase2_live_oco_safeties.py`.
- **Deliverables:**
  - Write-ahead intent state machine persisted before every exchange call: `INTENT_CREATED -> ENTRY_SUBMITTED -> ENTRY_FILLED -> PROTECTING -> PROTECTED -> CLOSED`.
  - 30s & startup Orphan Position Protector: auto-attaches emergency OCO for any `ENTRY_FILLED` / `PROTECTING` intent without active OCO, or sends immediate critical Telegram alert on failure.
  - Fee-netted OCO qty computed from real `fills[]`: `net_qty = floor_to_step(executedQty - baseAssetCommission)`.
  - Pre-Entry Survival Check: `floor_to_step(est_qty * 0.999) * sl_price >= minNotional * 1.05` (blocks with `Order too small for safe Stop-Loss`).
  - Dynamic Auto Single-OCO: if half-leg `floor_to_step(net_qty / 2) * sl_price < minNotional * 1.05`, uses Single OCO (`100% net_qty`, `order_mode="SINGLE_OCO_MICRO"`), else Split-2x OCO.
  - Testnet Plumbing Isolation: `EXECUTION_MODE=BINANCE_TESTNET` fetches Testnet's own `bookTicker` (`testnet.binance.vision/api/v3/ticker/bookTicker`) and exposes a clear UI banner flag.

## Phase 3: Simple-English Zero-Jargon UI, Stale-Data Guard, Watchdog & Desktop + iPhone Equal UX
- **Files:** `dashboard/api/app.py`, `dashboard/ui/index.html`, `dashboard/ui/pro_desk_v9.js`, `agents/scanner_bot.py`, `tests/intelligence/test_v92_phase3_watchdog_ui.py`.
- **Deliverables:**
  - Simple-English-only UI with clickable/hoverable `?` tooltips (`Safety Lock: Ready`, `Balance`, `Auto-Buy at Entry Price`, plain-English veto explanations).
  - Starter Whitelist (`Core 4: BTC, ETH, SOL, BNB` default ON in Simple Mode; All 10 in Pro Mode) + BTC higher-TF bearish cash-protection message (`Market Downtrend — Staying in Cash (Spot Protection)`).
  - Stale-data guard (price `> 60s` or brief `> 20m` disables Trade/Arm + shows amber banner) & background heartbeat watchdog (alerts Telegram if WS or 15m desk cycle stale `> 5m`, rate-limited).
  - Equal Desktop (`1440px`) + iPhone (`<= 768px`, `100dvh`, safe-area bottom nav `Desk / Trades / News / Study / Settings`, `>= 44px` tap targets, 0 horizontal overflow).

## Phase 4: Visual Chart Trade Zones, Live Progress Bar, Pre-Trade Preview Modal & Reliable Emergency Stop
- **Files:** `dashboard/ui/index.html`, `dashboard/ui/pro_desk_v9.js`, `tests/intelligence/test_v92_phase4_zones_preview_estop.py`.
- **Deliverables:**
  - Chart price-axis Green Profit Zone (Entry -> TP) & Red Risk Zone (Entry -> SL) surviving zoom/pan/resize and clearing cleanly on symbol switch.
  - Active Trade Progress Bar (`SL [---●---] Entry [---●---] TP`), live Net USD PnL after fees, and 1-click `Close Now` confirmation.
  - Pre-Trade Dollar Preview Modal (Buy Amount, Remaining Free Cash, Max Loss at SL, Expected Net Profit after `~0.20%` fee, `Micro-Order: Single TP/SL` or `Split 2x OCO` badge, Confirm / 6-digit PIN).
  - Simple-Mode Header Emergency Stop button with 1-click confirm modal + explicit `Stopping...` -> `STOPPED (Confirmed)` / `Failed — Retry` states.

## Phase 5: Honest Edge-Proof Diagnostic Lab & Unspoofable Backend Live Lock
- **Files:** `intelligence/knowledge_base.py`, `agents/execution_copilot_bot.py`, `dashboard/api/app.py`, `dashboard/ui/index.html`, `dashboard/ui/pro_desk_v9.js`, `pyproject.toml`, `tests/intelligence/test_v92_phase5_edge_and_livelock.py`.
- **Deliverables:**
  - Edge Validation & Study Diagnostic Card: Closed Trades (`X / 25`), Study Days (`X / 14`), Win Rate %, Expectancy (`$/trade`), Profit Factor, Fee-Adjusted Net PnL, Max Drawdown %, one-click `Run 90D Fee-Adjusted Edge Test` (`0.25%` friction, red warning if negative expectancy), and 7-day Blocked Signal / Veto Breakdown.
  - 5-Step Launch Checklist + Unspoofable Backend HTTP `403` (`LIVE_LOCKED_SANDBOX`) on `/api/live/*` whenever `K_SERVICE`/`K_REVISION` is present OR `DASHBOARD_PASSWORD` is weak (`< 12` chars or default `apex-demo-2026`) OR `ALLOW_LIVE_EXECUTION != "1"`.

## Final Verification
- `./scripts/verify_upgrade.sh` 100% PASS + `node --check`.
- Push to GitHub + redeploy Cloud Run (`EXECUTION_MODE=PAPER`).
- Live Browser E2E on Desktop (`1440x920`) & iPhone (`375x812`): 0 console errors, 0 horizontal overflow.
