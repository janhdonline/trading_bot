# User Guide — Agent-Native Modular Quant OS (v2.5)

## Quick Start (Local / Docker)
1. Copy `.env.example` to `.env` (or let `./scripts/verify_upgrade.sh` / startup generate `SETTINGS_MASTER_KEY` and `DASHBOARD_PASSWORD`).
2. Start the dashboard:
   ```bash
   uvicorn dashboard.api.app:app --host 127.0.0.1 --port 8000
   ```
   Or via Docker:
   ```bash
   ./scripts/deploy_vps.sh
   ```
3. Open `http://127.0.0.1:8000` (username: `admin`, password: `DASHBOARD_PASSWORD` from `.env`).

## 5 Hard Invariants
1. **Paper / Demo Mode Only** — never real-money trading.
2. **Co-Pilot Default** — 1-click Approve/Reject; AI never overrides `core/risk_engine.py`.
3. **Zero Secret Leakage** — UI keys are Fernet-encrypted in `shared_state/llm_config_enc.json` and masked (`sk-••••last4`).
4. **Honest Verification** — all gates saved to `reports/gates/L<n>.txt`.
5. **Core Protection** — plugins live in `plugins/<name>/` behind `core/circuit_breaker.py`.

## Configuring AI & Exchanges
Go to **Integrations & API Center** in the Dashboard to select a provider preset (`OpenRouter`, `OpenAI`, `DeepSeek`, `Groq`, or `Custom`), test connectivity, and hot-reload without restarting.
