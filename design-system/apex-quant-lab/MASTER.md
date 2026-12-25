# ApexQuantLab Design System — MASTER (`UI/UX Pro Max`)

Derived from `nextlevelbuilder/ui-ux-pro-max-skill` (`Financial Dashboard #6` + `Fintech/Crypto #14` + `Developer Mono / Financial Trust` typography + `pro-rules.md`).

## 1. Visual Identity & Style
- **Architecture:** `Dark Mode (OLED) + Data-Dense Swiss Financial Terminal`
- **Anti-Patterns Prohibited:** No emojis as UI icons; no AI purple/pink gradients; no color-only status encoding; no `< 44px` mobile touch targets; no horizontal overflow on `375px` / `390px`.

## 2. Semantic Color Tokens (WCAG AA `>= 4.5:1` Dark Verified)
- `--bg`: `#020617` (OLED Obsidian Canvas)
- `--surface`: `#0E1223` (Primary Panel Surface)
- `--surface-2`: `#1A1E2F` (Interactive Card / Control Surface)
- `--border`: `#232D45` | `--border-strong`: `#334155` (Crisp Structural Dividers)
- `--text`: `#F8FAFC` (`15.8:1` contrast on `--surface`)
- `--text-secondary`: `#CBD5E1` (`11.2:1`)
- `--muted`: `#94A3B8` (`5.9:1` on `--surface`, passes WCAG AA normal text)
- `--gold`: `#F59E0B` (Authority / `S+ ULTRA` Grade / Warning)
- `--blue`: `#3B82F6` (Trust Primary Action / Selection / Focus Ring)
- `--green`: `#22C55E` (Bullish / Pass / Profit)
- `--red`: `#EF4444` (Bearish / Fail / Risk / Kill-Switch)

## 3. Typography
- **UI Sans:** `IBM Plex Sans` (`400`, `500`, `600`, `700`) — institutional trust & scannability.
- **Numeric / Terminal Mono:** `JetBrains Mono` (`400`, `500`, `600`, `700`) with `font-variant-numeric: tabular-nums` on every price, percentage, PnL, R:R, and score.

## 4. Iconography & Touch Ergonomics
- **Icons:** Unified `18px–20px` outline SVG icons (`stroke-width="1.75"`, `stroke-linecap="round"`, `aria-hidden="true"` beside labels).
- **Spacing Rhythm:** `4 / 8 / 12 / 16 / 24px` strict scale.
- **Touch Targets:** Minimum `44×44px` for mobile bottom nav, action buttons, and segmented controls with `120ms` pressed feedback and `@media (prefers-reduced-motion: reduce)` support.
