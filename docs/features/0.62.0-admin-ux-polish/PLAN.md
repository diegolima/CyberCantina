---
feature: admin-ux-polish
target_version: 0.62.0
document_type: plan
status: completed
last_updated: 2026-12-01
---

# Implementation Plan — Admin Providers & Models UX Polish

## Phase 0: Worktree & Feature Package (Current Gate)
- [x] Create isolated worktree `.worktrees/admin-ux-polish` on branch `feat/admin-ux-polish`
- [x] Author `FRD.md` (`docs/features/0.62.0-admin-ux-polish/FRD.md`)
- [x] Author `REVIEW.md` (`docs/features/0.62.0-admin-ux-polish/REVIEW.md`)
- [x] Author `PLAN.md` (`docs/features/0.62.0-admin-ux-polish/PLAN.md`)
- [x] Obtain explicit user approval before writing production code

---

## Phase 1: Pure Helpers & End-to-End Default Naming Sync
- [x] Create `frontend/src/components/providers/providerFormHelpers.ts` with pure, unit-testable helpers:
  - `PROVIDER_TYPE_GROUPS`: categorized metadata for `Server & Cloud` (with `Remote & Cloud` label override when `scope === "user"`) and `Browser`, with updated labels (`Ollama`, `OpenAI-Compatible`, `OpenRouter`, `NanoGPT`, `AI Horde`, `WebGPU`, `Ollama (Browser Relay)`).
  - `getDefaultUrlForType(type, scope)`: returns `"http://localhost:11434"` only when `type === "ollama" && scope === "system"`, `""` for `type === "ollama" && scope === "user"`, and preset URLs otherwise.
  - `pickSuggestedProviderColor(existingProviders)`: returns the first unused accent color in `["cyan", "purple", "indigo", "bronze"]`, falling back to `"neutral"`.
  - `describeProviderReference(ref)`: shared reference formatter for both `ProviderEditor` and `ProviderCard`.
- [x] Update default provider display names:
  - Backend: `backend/app/db/provider_store.py` (`create`), `backend/app/providers/seeder.py` (`"WebGPU"`), `backend/app/providers/openai_compat.py` (`OpenAICompatProvider.display_name = "OpenAI-Compatible"`).
  - Frontend: `frontend/src/components/providers/ProviderEditor.tsx` (`DEFAULT_NAME_BY_TYPE`, `PRESET_NAMES` retaining both legacy and new names, placeholder strings), `frontend/src/local/remoteProviderDriver.ts` (`OpenAiCompatAdapter.label = "OpenAI-Compatible"`), and `frontend/src/components/HomeScreen.tsx` copy references (`WebGPU`, `Ollama (Browser Relay)`).
- [x] Update existing backend/frontend tests asserting old default names (`backend/tests/test_browser_providers.py`, `backend/tests/test_openai_compat_provider.py`, `frontend/src/components/__tests__/browserCredentialStoreUi.test.tsx`).

## Phase 2: Providers Tab UX (`ProvidersManager`, `ProviderEditor`, `ProviderCard`, CSS)
- [x] Update `frontend/src/components/providers/ProvidersManager.tsx`:
  - Remove `.providers-intro` in `variant === "admin"`; keep Profile's read-only explanation note in `variant === "profile"`.
  - Add `<InfoTooltip placement="bottom" align="left" ... />` beside the `"System providers"` heading in Admin.
  - Update the Admin empty state to include the workflow cue pointing to the **Models** tab.
  - Style `+ Add provider` as `btn btn-sm btn-amber` inside each editable section header.
  - Move `Check all` / `Check mine` to a bottom `.providers-footer-actions` bar, rendered only when `(isAdminArea ? system.length : personal.length) > 0`.
- [x] Update `frontend/src/components/providers/ProviderEditor.tsx`:
  - Render categorized provider-type groups (`Server & Cloud` / `Remote & Cloud` and `Browser`) in `provider-type-groups`.
  - Wire `url` initialization & `selectProviderType` through `getDefaultUrlForType(type, scope)` (pre-filling `http://localhost:11434` visibly for Admin Ollama only).
  - Wire `color` initialization in `mode === "create"` through `pickSuggestedProviderColor(store.providers)`.
  - Remove the `"Enabled (selectable for models)"` checkbox from both create and edit modes (always create with `is_enabled: true`).
  - Move conceptual hints (URL examples, default URL explanations, `Store in Browser only` explanation) into `InfoTooltip` while keeping `(required)`, `(optional)`, `(loopback only: localhost or 127.0.0.1)`, security warnings, WebGPU hardware diagnostics, and copyable `OLLAMA_ORIGINS` setup commands inline.
- [x] Update `frontend/src/components/providers/ProviderCard.tsx`:
  - Add an accessible `role="switch"` (`aria-checked={provider.is_enabled}`) quick enable/disable toggle on editable card headers (`canEdit && !deleteOnly`), with in-flight disabled state.
  - Handle `store.update(provider.id, { expected_version: provider.version, is_enabled: !provider.is_enabled })`, catching `409 Conflict` (`apiErr.references` or version conflict) and displaying a dismissible inline error row beneath `.provider-card-header` using `describeProviderReference`.
- [x] Add corresponding styles in `frontend/src/styles/09-providers-and-models.css` using tokens from `00-tokens.css` (no `!important`, no orphan selectors).

## Phase 3: Models Tab UX (`AdminModal`, `AdminModelsTab`, CSS)
- [x] Update `frontend/src/components/auth/AdminModal.tsx`:
  - Pass `onOpenProvidersTab={() => handleSelectTab("providers")}` to `AdminModelsTab`.
- [x] Create pure helper `formatAdvancedSettingsSummary(appSettingsForm)` producing a compact summary string for the collapsed `Advanced Settings` header.
- [x] Update `frontend/src/components/auth/AdminModelsTab.tsx`:
  - Remove the static `.provider-note` banner at the top of the tab.
  - Render a standalone zero-provider notice when `providerStore.providers.length === 0 && !providerStore.loading` with a button calling `onOpenProvidersTab` to jump to **Providers**.
  - Reorder sections: `ModelDeck` → `ModelRoutingPanel` → `User Policies` → collapsed `Advanced Settings` → `Save System Model Settings`.
  - Implement the single collapsible `Advanced Settings` `.model-role-card` (collapsed by default, conditional body render `{advancedOpen && ...}`, compact live summary in header, clean divided subsections for **LLM Resilience & Fallback**, **Character Agent Dispatch Mode**, and **Chapter Novelization Defaults**).
  - Move conceptual descriptions in `User Policies` and `Advanced Settings` into `InfoTooltip` while keeping `Locked on (required by BYOP)` badge and dynamic `Server Only` / `Browser Only` security warnings inline.
- [x] Add corresponding styles in `frontend/src/styles/11-prompts-and-admin.css` using semantic tokens.

## Phase 4: Tests, Architecture Docs & Full Verification
- [x] Add/update Vitest suites (`frontend/src/components/__tests__/adminProvidersModelsUx.test.tsx` + `browserCredentialStoreUi.test.tsx`):
  - Pure helper tests: `pickSuggestedProviderColor` (unused selection + fallback to `"neutral"`), `getDefaultUrlForType` (Admin vs. Profile SSRF guard), `formatAdvancedSettingsSummary`.
  - `ProvidersManager` & `ProviderEditor` SSR assertions: categorized groups (`Server & Cloud` vs. `Remote & Cloud` vs. `Browser`), Admin Ollama pre-filled `http://localhost:11434`, no `"Enabled"` checkbox, footer `Check all` hidden when empty, `Check mine` hidden when personal list empty.
  - `ProviderCard` SSR assertions: `role="switch"` present for editable cards, omitted for read-only / `deleteOnly` cards.
  - `AdminModelsTab` SSR assertions: section order (`ModelDeck` → `Situational Model Routing` → `User policies` → collapsed `Advanced Settings`), live summary text, zero-provider CTA.
- [x] Run full verification suite inside `.worktrees/admin-ux-polish/`:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/pytest backend/tests`
  - `npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`

---

## Planned `../cybercantina-wiki` Updates (Deferred Until Merge)
Record only; apply and commit in `../cybercantina-wiki` (`master`) during the merge step:
1. `Providers-Models-and-Embeddings.md`:
   - Document the updated provider picker categories (**Server & Cloud** / **Remote & Cloud** vs. **Browser**) and new default names (**WebGPU**, **Ollama (Browser Relay)**, **OpenAI-Compatible**).
   - Document Admin one-click Ollama defaults, the list-level quick enable/disable switch (and role-reference lock behavior), and the bottom **Check all** / **Check mine** action.
   - Update the **Models** tab walkthrough to reflect the new layout order (**Model Cards** → **Situational Model Routing** → **User Policies** → collapsed **Advanced Settings**), `InfoTooltip` icons, and what lives inside **Advanced Settings** (LLM Resilience & Fallback, Character Agent Dispatch Mode, Chapter Novelization Defaults).
2. `Installation-and-Setup.md`, `Connecting-Cloud-Models-via-OpenRouter.md`, `Authentication-Multi-User-and-Security.md`, `Context-Sizing-and-Performance.md`, `First-Campaign-and-Interface-Tour.md`:
   - Sync mentions of `Browser WebGPU` → `WebGPU`, `Local Ollama (Browser)` → `Ollama (Browser Relay)`, `OpenAI API` → `OpenAI-Compatible`, and any references to locating Character Agent Dispatch Mode / Chapter Novelization Defaults / LLM Resilience inside **Models → Advanced Settings**.
3. `Home.md` (if provider names or Models tab section names appear in overview links/summaries): align terminology.
