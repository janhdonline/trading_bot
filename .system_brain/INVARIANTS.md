# System Brain: Hard Invariants & UX Standard

## 5 Hard Invariants (NEVER Violate)
1. **Paper / Demo Mode Only:** Never enable live real-money trading, never accept exchange keys with withdrawal permissions, and never place real orders automatically.
2. **Co-Pilot Default (Human-in-the-Loop):** Default execution is 1-click Approve/Reject in Dashboard or Telegram. AI is strictly an Analyst & Risk Veto Advisor—it can NEVER override `core/risk_engine.py`.
3. **Zero Secret Leakage:** Never send `.env`, API keys, tokens, or passwords to any LLM, log file, git commit, or UI `GET` response. Mask keys (`sk-••••last4`) and encrypt UI-saved secrets with Fernet (`SETTINGS_MASTER_KEY`).
4. **Honest Verification:** Never fabricate test outputs, backtest numbers, or browser-verification claims. Save real gate output to `reports/gates/L<n>.txt`.
5. **Core Protection:** Third-party repos/plugins must live strictly inside `plugins/<name>/` behind `core/circuit_breaker.py`—never directly inside `core/`.

## 5-Second Decision Rule (UX)
- Default verdict is ALWAYS `WAIT — NO CLEAR EDGE`.
- Surface verdict (`A+ BUY ZONE` / `WAIT` / `TRAP — AVOID`), 5 score bars, invalidation stop, and safe position size within 5 seconds of glance.
