---
name: Agent Eval Hub — Gemini Dual-Theme Design System
base: VoltAgent/awesome-design-md (design-md/gemini/DESIGN.md)
analyzedBy: getdesign.md
license: "getdesign.md License — https://getdesign.md/license"
---

# Agent Eval Hub · DESIGN.md (Gemini Edition)

## 1. Visual Theme & Atmosphere
Adapted from **Gemini's product-shell design language** for an enterprise AI Agent evaluation workbench (**Agent Eval Hub**), extended with a harmonized **Gemini Dark** mode derived directly from the light palette's warm-neutral tone ladder and sky-blue atmospheric glow.

- **Light Mode (Gemini Warm Off-White)**: A calm `#FAF9F9` warm off-white workspace paired with pure white (`#FFFFFF`) left rail and elevated cards, `#F2F0F0` warm chip fills, and a soft radial sky-blue halo (`#C2E2FD`) behind the primary overview hero.
- **Dark Mode (Gemini Warm Obsidian)**: Mirrors the exact tonal hierarchy in warm charcoal — `#131314` obsidian canvas, `#1E1F20` lifted rail and cards, `#282A2C` warm chip fills, and a subtle `rgba(157, 210, 255, 0.14)` sky-blue halo.
- **Signature Restraint**: Sky Blue (`#9DD2FF`) with crisp dark ink (`#000000`) is reserved strictly for primary pill CTAs; Google Blue (`#0B57D0` light / `#A8C7FA` dark) carries links, active focus rings, and primary telemetry strokes.

## 2. Color Palette & Roles

| Role | Light Mode (Gemini) | Dark Mode (Gemini Derived) | Functional Usage |
| :--- | :--- | :--- | :--- |
| Canvas (`--bg-canvas`) | `#FAF9F9` | `#131314` | Main scrollable workspace background |
| Rail & Card (`--bg-sidebar`, `--bg-card`) | `#FFFFFF` | `#1E1F20` | Left navigation rail, KPI cards, tables, modals |
| Chip / Subtle (`--bg-subtle`) | `#F2F0F0` | `#282A2C` | Active rail pill, chips, table headers, inset wells |
| Hover Surface (`--bg-hover`) | `#EDF5FE` | `#262B33` | Subtle sky-tinted hover state on rows & buttons |
| Primary Ink (`--ink-primary`) | `#1F1F1F` | `#E3E3E3` | Headings, primary metrics, body copy |
| Secondary Ink (`--ink-secondary`) | `#444746` | `#C4C7C5` | Subtitles, secondary labels, table metadata |
| Muted Ink (`--ink-muted`) | `#727676` | `#8E918F` | Eyebrows, timestamps, icons, quiet captions |
| Primary CTA Fill (`--accent-ink`) | `#9DD2FF` | `#9DD2FF` | Single primary action pill per screen (`+ 发起评测`) |
| On Primary CTA (`--accent-ink-fg`) | `#000000` | `#041E49` | High-contrast dark label on sky-blue CTA |
| Link & Telemetry Blue (`--slate-indigo`) | `#0B57D0` | `#A8C7FA` | Text links, dial arc, primary chart series |
| Atmospheric Glow (`--hero-glow`) | `#C2E2FD` | `rgba(157, 210, 255, 0.16)` | Radial halo behind hero card (never behind left rail) |
| Pass / Hard Gate OK (`--jade`) | `#146C2E` | `#6DD58C` | Hard gate passed, positive deltas |
| Fail / Alert (`--rose`) | `#B3261E` | `#F2B8B5` | Hard gate violations, error states |
| Hairline Soft (`--border-soft`) | `rgba(31, 31, 31, 0.08)` | `rgba(227, 227, 227, 0.09)` | Subtle structural dividers |

## 3. Typography Rules
- **UI Font Stack**: `"Plus Jakarta Sans", "Inter", "Noto Sans SC", "PingFang SC", -apple-system, sans-serif` (clean geometric humanist sans matching Google Sans Flex's light-to-medium rhythm).
- **Monospace / Telemetry**: `"SF Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace` with mandatory `font-variant-numeric: tabular-nums`.
- **Weight Discipline**: Light-to-medium display headings (`400–500`), medium buttons (`500–600`), crisp regular body (`400`).

## 4. Radii & Component Geometry
- **Full Pills (`9999px`)**: All buttons (`.btn-primary`, `.btn-ghost`), navigation items (`.nav-btn`), segmented controls (`.seg`, `.seg-btn`), status chips (`.chip`), and verdict buttons.
- **Cards (`.card`)**: `24px` radius, tonal separation + whisper-soft ambient shadow.
- **Hero & Modals (`.hero-card`, `.modal-box`)**: `28px` radius.
- **Inputs & Nested Wells (`.input`, `.agent-trigger`, `.suite-pick-card`)**: `16px` radius (respecting `outer_radius ≈ inner_radius + padding`).

## 5. Do's & Don'ts (Hard Guardrails)
- **DO** enforce `tabular-nums` on every percentage, P50/P95 latency, step count, and token counter.
- **DO** keep at most **one** sky-blue (`#9DD2FF`) primary pill CTA visible per viewport.
- **DO** use tonal fills (`#F2F0F0` / `#282A2C`) for inner data blocks instead of stacking bordered cards inside bordered cards.
- **DON'T** put the sky-blue atmospheric glow behind the left sidebar rail — keep the rail crisp and solid.
- **DON'T** use pure white text on `#9DD2FF` sky-blue buttons (fails contrast); always pair `#9DD2FF` with `#000000` (light) or `#041E49` (dark).
