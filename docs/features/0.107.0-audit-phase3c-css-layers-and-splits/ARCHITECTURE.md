---
feature: audit-phase3c-css-layers-and-splits
target_version: 0.107.0
epic: engineering-hardening-and-guardrails
github_issue: 22
document_type: architecture
status: completed
last_updated: 2026-12-09
---

# Architecture Reference
## Phase 3C: CSS Cascade Layers & Oversized Partial Splits (`F7`)

---

## 1. Atomic 5-Layer Cascade & Audit Enforcement

```mermaid
flowchart LR
    Decl["styles.css: @layer tokens, base, primitives, features, responsive"] --> T["layer(tokens): 00-tokens"]
    T --> B["layer(base): 01-base-and-shell"]
    B --> P["layer(primitives): 02-primitives"]
    P --> F["layer(features): 03 .. 14d (40 domain partials <= 900 LOC)"]
    F --> R["layer(responsive): 15a, 15b (strictly last)"]

    Audit["frontend/scripts/audit-css.mjs"] -->|"validateStylesheetManifest + var/keyframe/class audit"| Decl
    Budget["scripts/check_code_budgets.py"] -->|"enforces css_file_loc <= 900"| F
    Budget -->|"enforces css_file_loc <= 900"| R
```

---

## 2. Partial Decomposition Map (`>900` LOC Eliminated)

- **Chat (`04*`):**
  - `04a-chat-stage-and-turns.css` + `04e-arrival-and-pass-time.css`
  - `04b-choices-cognition-and-dice.css` + `04f-agent-pills-and-telemetry.css`
  - `04c-whispers-and-context-health.css` + `04g-turn-routing-popover.css`
  - `04d-prose-diagnostics.css` (unchanged)
- **Composer & GM Talk (`05*`):**
  - `05a-composer-and-wand.css` + `05d-mentions-and-slash.css`
  - `05b-gm-talk-drawer.css` (decompressed; explicit `.btn.gm-try-at-btn` / `.btn.gm-clear-btn--confirm` hover states)
  - `05c-gm-proposals-and-routing.css` (absorbs `.gm-mention-popover*`)
- **Modals & Guards (`07*`):**
  - `07a-modals-forms-and-auth.css` (unchanged)
  - `07b-guards-seed-and-add-character.css` + `07c-save-world-from-campaign.css`
- **Providers & Model Config (`09*`):**
  - `09a-providers-deck.css` + `09e-model-deck-and-pickers.css`
  - `09b-situational-routing.css` (unchanged)
  - `09c-model-config-wizard.css` + `09f-model-wizard-reuse-and-pull.css`
  - `09d-prose-samplers.css` (unchanged)
- **Prompts & Admin (`11*`):**
  - `11a-prompt-presets.css` + `11c-admin-comms-banner.css`
  - `11b-admin-messages.css` (unchanged)
- **Parties, Map & Routines (`13*`):**
  - `13a-parties-and-map-search.css` + `13e-map-canvas-controls.css`
  - `13b-spatial-consistency.css` + `13f-clock-routines.css`
  - `13c-map-location-picker.css` + `13d-appointments.css` (unchanged)
- **Story, Graph & Chapters (`14*`):**
  - `14a-story-and-branch-graph.css` + `14c-bookmarks-and-major-events.css`
  - `14b-campaign-chapters.css` + `14d-chapter-markdown-and-editor.css`
- **Responsive (`15*`):**
  - `15a-responsive-shell-and-mobile.css` + `15b-responsive-phone-and-a11y.css`
