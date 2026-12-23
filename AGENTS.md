# AGENTS.md — Mandatory 5-Step Safe Upgrade Loop

Every agent or contributor modifying this repository MUST follow these 5 steps:

1. **Step 1 (Read Context):** Read `.system_brain/INVARIANTS.md`, `.system_brain/MODULE_MAP.md`, `.system_brain/GOTCHAS.md`, and the target module's `manifest.yaml`.
2. **Step 2 (Scope Declaration):** State in 3 lines what changes, which module is touched, and which invariants apply.
3. **Step 3 (Bounded Edit):** Edit only the target plugin/adapter (keep files `< 300` lines, strictly typed, clean). Never place third-party plugins inside `core/`.
4. **Step 4 (Verify):** Run `./scripts/verify_upgrade.sh` (ruff + Pydantic contract tests + risk-guard tests + target unit tests).
5. **Step 5 (Sync Brain):** Update `.system_brain/MODULE_MAP.md` (and `GOTCHAS.md` if a new bug was discovered) before committing.
