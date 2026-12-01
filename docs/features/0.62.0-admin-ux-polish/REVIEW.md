---
feature: admin-ux-polish
target_version: 0.62.0
document_type: review
status: completed
last_updated: 2026-12-01
---

# Pre-Implementation Architectural Review — Admin Providers & Models UX Polish

## Architectural Traps & Mitigations

### 1. Backend `409 Conflict` & Optimistic Locking on Provider Quick Toggle
- **Trap:** In `backend/app/routers/providers.py:266-275`, `PUT /api/providers/{provider_id}` returns `409 Conflict` with `ProviderDeleteConflict` (`detail` + `referenced_by: ProviderReference[]`) whenever an admin disables (`is_enabled: false`) a system provider currently referenced by Actor, Clerk, Embedding, or a routing rule. It also enforces optimistic locking via `expected_version`. If `ProviderCard`'s new quick switch fires blindly without handling `409` or tracking in-flight state, clicking the toggle on an active provider appears to silently snap back or fails with no explanation on a collapsed card.
- **Mitigation:**
  - Pass `expected_version: provider.version` and `is_enabled: !provider.is_enabled` from `ProviderCard` through `store.update(...)`, disabling the switch while the request is in flight.
  - Extract `describeReference(ref)` from `ProviderEditor.tsx` into a shared helper (e.g., `providerFormHelpers.ts`) so both `ProviderCard` and `ProviderEditor` format blocking references consistently without duplicating logic.
  - On error in `ProviderCard`, render a compact, dismissible inline error row directly below `.provider-card-header` (without forcing the full editor open) displaying the conflict message and `referenced_by` items (or prompting reload if `changed elsewhere`). Clear the inline error when the provider updates/succeeds or the user dismisses it.

### 2. SSRF Policy Trap on Pre-Filled Ollama URL in Profile BYOP
- **Trap:** `backend/app/routers/providers.py:203-204` sets `allow_private = (payload.scope == "system")` and rejects loopback/private IPs (`http://localhost:11434`) with `422 blocked_by_policy` for `scope == "user"`. Pre-filling `http://localhost:11434` unconditionally in `ProviderEditor` would steer personal BYOP users into an immediate validation error. Conversely, pre-filling `http://localhost:11434` in Admin creates a second subtle trap in `selectProviderType`: `"http://localhost:11434"` is in `PRESET_URLS`, so `ProviderEditor.tsx:265` (`PRESET_URLS.has(url)`) already recognizes it as replaceable when switching to `openai_compat` or `openrouter`—we must keep that clean swap intact so switching from Admin `ollama` (`http://localhost:11434`) to `openai_compat` clears the URL to `""` instead of leaving `localhost:11434` in the OpenAI-Compatible field.
- **Mitigation:**
  - Extract a pure helper `getDefaultUrlForType(type, scope)` that returns `"http://localhost:11434"` for `type === "ollama" && scope === "system"`, `""` for `type === "ollama" && scope === "user"`, and `DEFAULT_URL_BY_TYPE[type]` for all other types.
  - Initialize `url` in `ProviderEditor` from `existing?.base_url ?? getDefaultUrlForType(initialType, scope)` and use `getDefaultUrlForType(nextType, scope)` inside `selectProviderType`.
  - Keep `http://localhost:11434` visible in the input (rather than submitting a hidden fallback on an empty string) so Docker-hosted admins immediately see and can adjust it to `http://host.docker.internal:11434` before testing or saving.

### 3. End-to-End Rename Blast Radius & Legacy Draft Compatibility
- **Trap:** Changing default provider names (`"Browser WebGPU"` → `"WebGPU"`, `"Local Ollama (Browser)"` → `"Ollama (Browser Relay)"`, `"OpenAI API"` → `"OpenAI-Compatible"`) touches multiple layers:
  - Backend: `backend/app/db/provider_store.py:180-188` (`create`), `backend/app/providers/seeder.py:250,318` (auto-provisioned WebGPU), `backend/app/providers/openai_compat.py:70` (`OpenAICompatProvider.display_name`).
  - Frontend: `ProviderEditor.tsx` (`DEFAULT_NAME_BY_TYPE`, `PRESET_NAMES`, placeholder text), `frontend/src/local/remoteProviderDriver.ts:238` (`OpenAiCompatAdapter.label`), `frontend/src/components/HomeScreen.tsx:610-620`, `frontend/src/components/auth/AdminModelsTab.tsx:404`.
  - Tests: `backend/tests/test_browser_providers.py`, `backend/tests/test_openai_compat_provider.py`, `frontend/src/components/__tests__/webgpuCapabilityUi.test.tsx`.
  - Note: `OpenAICompatProvider.display_name` is purely a UI/default display label (protocol routing uses `provider_type = "openai_compat"`), confirmed by inspecting `backend/app/providers/openai_compat.py:66-76`.
- **Mitigation:**
  - Update all default-name emitters in lockstep while keeping **both** legacy names (`"OpenAI API"`, `"Local Ollama (Browser)"`, `"Browser WebGPU"`) and new names in `ProviderEditor.tsx`'s `PRESET_NAMES` set so editing/switching older providers still auto-updates preset names cleanly.
  - Do not run any SQL data migration against existing `providers.name` rows.

### 4. Shared `ProvidersManager` Parity (Admin vs. Profile)
- **Trap:** `ProvidersManager` is mounted by both `AdminModal.tsx` (`variant="admin"`) and `ProfilePreferencesTab.tsx` (`variant="profile"`). Moving `+ Add provider` above `"System providers"` or stripping `.providers-intro` unconditionally would break Profile (where System providers are read-only and users have a separate `"Your personal providers"` section below). Similarly, rendering `"Check mine"` when `personal.length === 0` or omitting `variant === "profile"` guards would expose dead actions.
- **Mitigation:**
  - Keep `+ Add provider` inside each editable section header (`System providers` for Admin; `Your personal providers` for Profile when `allowUserProviders` is true).
  - Keep the Profile `.providers-intro` / read-only note when `!isAdminArea`, and show the footer probe button (`Check all` / `Check mine`) only when the editable list is non-empty (`isAdminArea ? system.length > 0 : personal.length > 0`).

### 5. `InfoTooltip` Placement, Clipping & Button-Nesting Safety
- **Trap:**
  - `InfoTooltip` (`frontend/src/components/shared/InfoTooltip.tsx` + `.ui-info-tooltip__bubble` in `02-primitives.css:630-671`) uses `position: absolute` with `max-width: min(280px, 78vw)` inside scrollable `.modal-body` containers. Default `placement="top"` / `align="center"` on elements near the top edge (e.g., `"System providers"` header) or right edge (`grid-2` / `admin-chapter-settings-grid` right columns) can clip against the scroll container.
  - Putting `<InfoTooltip>` (which renders a `<button>`) *inside* a clickable `<button>` header (e.g., the `Advanced Settings` collapse toggle) produces invalid nested `<button>` HTML and breaks click bubbling.
- **Mitigation:**
  - Pass explicit `placement="bottom"` and `align="left"` / `align="right"` props matched to each field's horizontal and vertical position.
  - For the `Advanced Settings` collapsible header, if an `InfoTooltip` is placed in the header row, render it as a sibling outside the collapse `<button>` (consistent with `frontend/AGENTS.md` §6).
  - Keep plain-text explanations concise inside `InfoTooltip`; keep rich/interactive/warning content (`WebGPU` diagnostic grid, `OLLAMA_ORIGINS` copy commands, `Browser Only` purge warning, `Server Only` paused-keys note, HTTPS mixed-content alert, host-changed token warning) inline.

### 6. HTML5 Form Validation & Collapsed `Advanced Settings`
- **Trap:** `AdminModelsTab` wraps the entire Models tab in a `<form onSubmit={handleSaveSettings}>`. If `Chapter Novelization Defaults` inputs (`min`/`max`/`step`) are hidden via `display: none` while collapsed and a value is somehow out of range, browsers abort form submission silently with *"An invalid form control is not focusable"*.
- **Mitigation:**
  - Conditionally unmount the `Advanced Settings` body when collapsed (`{advancedOpen && (...)}`) rather than hiding it with CSS, and keep `onChange` clamping in place so values stay valid.

### 7. CSS Audit, Tokens & Node-Only Vitest Constraints
- **Trap:**
  - `npm --prefix frontend run css:audit` rejects unused CSS classes, undefined CSS variables, and `!important` declarations.
  - Vitest runs in Node (`jsdom` is absent); `useEffect` does not execute under `ReactDOMServer.renderToStaticMarkup`.
- **Mitigation:**
  - Add new classes only in `09-providers-and-models.css` and `11-prompts-and-admin.css` using tokens from `00-tokens.css` (zero `!important`).
  - Place pure logic (`pickSuggestedProviderColor`, `getDefaultUrlForType`, `PROVIDER_TYPE_GROUPS`, `describeReference`, `formatAdvancedSettingsSummary`) in pure TypeScript helpers so Vitest can test every branch directly alongside `renderToStaticMarkup` component assertions.
