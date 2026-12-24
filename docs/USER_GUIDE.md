# User Guide — Agent-Native Modular Quant OS (v3.1.0)

## Quick Start (1 Command — Works on Bash & Fish)
```bash
./scripts/start.sh
```
`scripts/start.sh` automatically generates `.env` with a strong Fernet `SETTINGS_MASTER_KEY` and `DASHBOARD_PASSWORD` (if missing), enables background sync (`QUANT_ENABLE_BG_SYNC=1`), and starts the Dashboard on `http://127.0.0.1:8000`.

Or deploy via Docker (bound ONLY to `127.0.0.1:8000`):
```bash
./scripts/deploy_vps.sh
```
Sign in with username **`admin`** and your `DASHBOARD_PASSWORD` from `.env`.

## Dashboard Tabs & Daily Workflow
1. **Decision Hub:**
   - Pick pair (`BTC/USDT`, `ETH/USDT`, `SOL/USDT`) and set your **Demo Account Equity ($)**.
   - Click **Deep Analyze Now (6-Layer Gate)** to evaluate MTF (`4h/1h/15m`), Market Structure, L2 Orderbook & CVD, Derivatives, Macro Regime, and Statistical Regime Quality.
   - Review the **Entry / Stop Loss / TP1** chart overlays, calculated **Safe Position Size**, **Why It Works vs. Key Risks**, and **AI Council Bull/Bear Debate**.
   - Use **Execute Demo Trade (Co-Pilot)** or **Reject & Shadow Track** to log setups for `+1h / +6h / +24h` evaluation.
   - Emergency **Kill-Switch (`SOFT` / `HARD`)** persists across restarts in SQLite WAL and requires typing exact `RESUME` to clear.
2. **News & Macro Pulse:** Live FOMC / US CPI `±2h` veto countdown, firewall status, and `BULL`/`BEAR`/`RUMOR`/`NEUTRAL` tagged free crypto RSS headlines.
3. **Plugin Store:** Live latency (`ms`), dynamic **Weight Sliders** (`0.00–1.00`) synced to `ConfluenceGate`, and 1-click ON/OFF switches.
4. **Integrations & API Center:** Zero-code Fernet-encrypted configuration for AI Providers (`OpenRouter`, `OpenAI`, `DeepSeek`, `Groq`, `Custom` + Tier-1/Bull/Bear/Judge models + `Fetch Models`), Demo Exchanges (`Bybit V5 Demo`, `Binance Demo`), and Telegram Co-Pilot alerts.
5. **Walk-Forward Lab & QuantStats:** Run zero-lookahead Walk-Forward Backtests (`0.06%/side` fees + `0.03%` slippage), inspect simulated IS/OOS trades, score pending outcomes, and track empirical **Brier Score** and **Loss Autopsies**.

## 5 Hard Invariants
1. **Paper / Demo Mode Only** — never real-money trading.
2. **Co-Pilot Default** — 1-click Approve/Reject; AI never overrides `core/risk_engine.py`.
3. **Zero Secret Leakage** — UI keys are Fernet-encrypted and masked (`sk-••••last4`).
4. **Honest Verification** — all gates saved to `reports/gates/`.
5. **Core Protection** — plugins live in `plugins/<name>/` behind `core/circuit_breaker.py`.
