---
feature: admin-ux-polish
target_version: 0.62.0
document_type: frd
status: completed
last_updated: 2026-12-01
---

# Feature Requirements Document — Admin Providers & Models UX Polish

## 1. Overview & Motivation

The Admin **Providers** and **Models** tabs have accumulated multi-sentence prose banners, flat uncategorized provider-type buttons, extra friction during first-time Ollama setup, and an ordering mismatch in **Models** where **Situational Model Routing** sits at the very bottom beneath four lower-frequency settings blocks.

This feature streamlines both tabs to make routine administration faster and cleaner without sacrificing safety warnings, hardware diagnostics, or Admin/Profile parity:
- Declutter top-level orientation banners and replace conceptual inline prose with accessible `InfoTooltip` triggers.
- Organize the **Add Provider** flow into clear runtime categories with end-to-end aligned provider names, one-click Admin Ollama defaults, smart accent color suggestion, and list-level quick enable/disable switches.
- Reorder the **Models** tab around the natural decision flow (Roles → Situational Routing → User Policies → collapsed Advanced Settings).

### Scope & Parity
- **Primary surfaces:**
  - Admin **Providers** tab (`ProvidersManager`, `ProviderEditor`, `ProviderCard`, `ProviderBadges`).
  - Admin **Models** tab (`AdminModelsTab`, `AdminModal`).
- **Profile parity:** `ProfilePreferencesTab` (`variant="profile"`) shares `ProvidersManager`, `ProviderEditor`, and `ProviderCard`, so it automatically inherits the categorized picker, new default names, unused-color auto-suggestion, `Check mine` footer placement, and quick enable/disable switch on personal providers—while preserving Profile's read-only `"System providers"` explanation note and read-only system cards.
- **Explicit non-goals (out of scope):**
  - Migrating or renaming existing saved provider rows in SQLite (existing databases keep user/admin-saved names untouched; only newly created or first-boot seeded providers adopt the updated default names).
  - Refactoring other Admin tabs (`Users`, `Prompts & Presets`, `Server Configuration`, `Communication`) or `ProfileBehaviorCards`.
  - Adding hover-only `title` attributes on Admin tab buttons as a replacement for visible UI cues.

---

## 2. Requirements — Providers Tab

### 2.1 Header, Orientation & Empty States
1. **Remove Admin intro paragraph:** Drop the verbose `.providers-intro` banner from `ProvidersManager` when `variant === "admin"`. Keep Profile's read-only `"System providers are managed by the administrator..."` note when `variant === "profile"`.
2. **Accessible heading tooltip:** Add an `InfoTooltip` beside the `"System providers"` section heading in Admin (explaining that providers supply LLM inference and are assigned to roles in the Models tab) rather than a hover-only tab-label tooltip.
3. **Workflow cue in empty state:** When Admin has 0 system providers (`system.length === 0 && !store.loading`), render a clear workflow prompt (e.g., *"No system providers are configured yet. Add one here, then assign it to roles in the Models tab."*).

### 2.2 Action Button Placement
1. **`+ Add provider`:** Keep `+ Add provider` right-aligned inside each editable section header (`System providers` in Admin; `Your personal providers` in Profile when `canAddPersonal` is true), styled as primary emphasis (`btn-amber`).
2. **`Check all` / `Check mine`:** Move the bulk probe button from the top toolbar into a clean footer row below the provider list, rendered **only** when there is at least one checkable provider (`system.length > 0` in Admin; `personal.length > 0` in Profile).

### 2.3 Categorized Provider Picker & End-to-End Default Naming
1. **Two-group categorization in `ProviderEditor`:** Replace the flat 7-button grid with two clearly labeled category groups:
   - **Server & Cloud** (labeled **Remote & Cloud** when `scope === "user"` in Profile BYOP, where host/private URLs are disallowed):
     1. `Ollama` (`type: "ollama"`)
     2. `OpenAI-Compatible` (`type: "openai_compat"`)
     3. `OpenRouter` (`type: "openrouter"`)
     4. `NanoGPT` (`type: "nanogpt"`)
     5. `AI Horde` (`type: "aihorde"`)
   - **Browser**:
     1. `WebGPU` (`type: "webgpu"`)
     2. `Ollama (Browser Relay)` (`type: "browser_ollama"`)
2. **End-to-end default names for newly created / seeded providers:**
   - `webgpu` → `"WebGPU"` (previously `"Browser WebGPU"`)
   - `browser_ollama` → `"Ollama (Browser Relay)"` (previously `"Local Ollama (Browser)"`)
   - `openai_compat` → `"OpenAI-Compatible"` (previously `"OpenAI API"`)
   - Keep legacy names inside `ProviderEditor`'s `PRESET_NAMES` set so switching provider types on older drafts still swaps cleanly.
   - Update `HomeScreen` user-facing provider references where appropriate so terminology matches across onboarding and settings.

### 2.4 One-Click Ollama Defaults (Admin Only)
1. **Admin (`scope === "system"`, create mode):** When `providerType === "ollama"` (initial default on open, or when re-selecting `ollama` via `selectProviderType`), visibly pre-fill the Server URL input with `"http://localhost:11434"` while leaving Name blank (so backend `unique_default_name` assigns `"Ollama"`, `"Ollama 2"`, etc.). Clicking **`Add provider`** or **`Test connection`** succeeds immediately with zero typing.
2. **Profile (`scope === "user"`, create mode):** Keep Ollama's Server URL blank (`""`) because personal providers enforce SSRF restrictions (`allow_private = False`) that reject loopback/private addresses.

### 2.5 Auto-Suggested Unused Accent Color
1. In `mode === "create"`, initialize `color` to the first accent color in `PROVIDER_COLORS` excluding `"neutral"` (`cyan`, `purple`, `indigo`, `bronze`) that is not already assigned to any provider in `store.providers`.
2. Fall back to `"neutral"` (`None`) when all 4 accent colors are already used.
3. In `mode === "edit"`, always preserve `existing.color`.

### 2.6 Quick Enable/Disable Toggle & 409 Blocker Handling
1. **Remove editor checkbox:** Remove the `"Enabled (selectable for models)"` checkbox from `ProviderEditor` in **both** create and edit modes. Newly created providers always default to `is_enabled: true`.
2. **Card header switch:** Add an accessible `role="switch"` (`aria-checked={provider.is_enabled}`, explicit `aria-label`) quick toggle inside `ProviderCard`'s header actions for editable cards (`canEdit && !deleteOnly`). Do not render an editable switch on read-only system cards in Profile or on `deleteOnly` personal cards when BYOP is disabled.
3. **Backend conflict & state handling:**
   - Send `store.update(provider.id, { expected_version: provider.version, is_enabled: !provider.is_enabled })` and disable the switch while in flight.
   - If the backend rejects disabling with `409 Conflict` (for example, `referenced_by` system roles in `backend/app/routers/providers.py`, or an optimistic-lock version mismatch), keep/revert the switch state cleanly and display a dismissible inline error row beneath the card header listing the blocking role references without forcing the editor expanded.

---

## 3. Requirements — Models Tab

### 3.1 Header & Empty-Provider Guard
1. Remove the static `.provider-note` banner at the top of `AdminModelsTab`.
2. Preserve the zero-provider guard (`providerStore.providers.length === 0 && !providerStore.loading`) as a standalone notice with an action button to jump directly to the **Providers** tab (`onOpenProvidersTab`).

### 3.2 Section Order
Order the form sections in `AdminModelsTab` from top to bottom as:
1. **3-Card `ModelDeck`** (Primary Actor, Cognitive Clerk, Semantic Vectors)
2. **Situational Model Routing** (`ModelRoutingPanel`)
3. **User Policies** (`allow_user_providers`, `allow_user_model_overrides`, `provider_credential_store`)
4. **Advanced Settings** (collapsed by default)
5. **Save System Model Settings** submit row

### 3.3 Collapsed Advanced Settings Card
1. Wrap **LLM Resilience & Fallback**, **Character Agent Dispatch Mode**, and **Chapter Novelization Defaults** inside a single `.model-role-card` collapsible disclosure, **collapsed by default**.
2. Render a header toggle button (`aria-expanded`) showing the title `"Advanced Settings"` alongside a compact live summary of current values (e.g., `Sequential · Offline fallback off · Chapter 4096 tok`, updating immediately when fields change and indicating custom chapter context window overrides when set).
3. Inside the expanded body, render the three settings groups as clean divided subsections (`border-top` separators, uniform styling—eliminating the current inline-styled Dispatch Mode box and avoiding nested card borders).

---

## 4. Requirements — `InfoTooltip` vs. Inline Text Policy

Apply `InfoTooltip` consistently to declutter conceptual prose while preserving safety and setup ergonomics:
- **Move to `InfoTooltip`:**
  - `ProvidersManager`: `"System providers"` heading orientation hint.
  - `ProviderEditor`: URL example hints (`OpenAI, Groq, Together, vLLM, LM Studio, llama.cpp` and default URL hints for OpenRouter/NanoGPT/AI Horde) and conceptual explanation of `"Store in Browser only"`.
  - `AdminModelsTab`: Conceptual/technical explanations for heuristic offline fallback, BYOP private-network rules, per-user override behavior, `Provider Credential Store` scope (`Applies only to personal (user-scoped) providers...`), `Character Agent Dispatch Mode` (`asyncio.gather` vs. sequential), and `Chapter Novelization Defaults` (Actor VRAM context-window inheritance and multi-chunk splitting).
- **Keep inline (must remain immediately visible):**
  - Security and destructive warnings (`Browser Only` DB credential purge warning, `Server Only` paused-keys notice, HTTPS mixed-content alert, host-changed token safety warning, paused-browser-under-server-only banner, `deleteOnly` notice).
  - Dynamic status/lock badges (`Locked on (required by BYOP)`, zero-provider empty state).
  - Concise input validation cues (`(required)`, `(optional)`, `(loopback only: localhost or 127.0.0.1)`).
  - Interactive/structured setup aids (WebGPU hardware readiness diagnostics & download size caveat, copyable `OLLAMA_ORIGINS` commands).

---

## 5. Core Invariants
1. **No silent data loss or hidden validation traps:** Collapsing `Advanced Settings` must never leave unfocusable invalid HTML5 inputs blocking form submission.
2. **Respect SSRF & `409` role-reference guards:** Never pre-fill loopback URLs for `scope === "user"`, and always surface `409` role-reference blockers when disabling a live system provider.
3. **Layer & CSS compliance:** Adhere to `frontend/.dependency-cruiser.cjs`, `backend/tach.toml`, `frontend/AGENTS.md` design tokens, and `npm --prefix frontend run css:audit` (zero `!important`, zero orphan selectors).
