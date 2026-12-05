---
feature: routing-diagnostics-and-chapter-model
target_version: 0.87.0
document_type: review
status: completed
last_updated: 2026-12-05
---

# Pre-Implementation Architectural Review — Model Routing Diagnostics & Chapter Model Override

## Architectural Traps & Mitigations

### 1. `save_turn.py` Always Persists `routing_json` (Visibility False-Positive Trap)
- **Trap:** `stream_phase4_and_persist_turn()` (`backend/app/routers/campaign_routes/turn_exec/phase4_stream.py`) always persists `routing=ctx.route_exec.decision`, which defaults to `TurnRoutingDecision(source="primary", actor_model=...)` even when Situational Model Routing is completely disabled. Checking naive `Boolean(inspectedTurn?.routing)` in `ContextHealthModal.tsx` would expose an empty `Routing` tab to every user in the app.
- **Mitigation:**
  - On the backend (`phase1_to_3.py`), leave `classifier_mode=None` and `classification_scores=[]` when `routing_config.enabled` is `False` (unless a manual override/warning occurred).
  - On the frontend (`routingHelpers.ts`), gate tab visibility and the `TurnProseModelPill` `View Routing` shortcut via `hasMeaningfulRoutingData(routing)` — returning `true` only when `isNonPrimaryRoutingDecision(routing)`, `fallback_triggered`, `Boolean(warning)`, `(classification_scores?.length ?? 0) > 0`, or `classifier_mode` is set (`"phase1_piggyback" | "standalone" | "skipped"`).

### 2. Historical Turn Drift, Incomplete Classifier Output & `.zcc` Privacy Leak Trap
- **Trap:**
  - Joining `{ rule_id, confidence, reason }` against live `routingConfig.rules` falsifies historical turn diagnostics whenever rules are edited or deleted, and local 12B constrained decoders sometimes omit low-relevance `rule_id`s or hallucinate invalid IDs.
  - Conversely, persisting `classification_scores` inside `turn_nodes.routing_json` means `.zcc` campaign exports (`backend/app/services/zcc/campaign_export.py`) would carry custom rule names, thresholds, and classifier rationales unless explicitly scrubbed.
- **Mitigation:**
  - `build_classification_snapshots(rules, scores)` (`model_router.py`) snapshots `rule_name`, `threshold`, and `strict` at evaluation time across all enabled LLM-scorable rules in configured order, defaulting omitted rules to `confidence=0.0, passed=False, reason=""` and dropping unknown `rule_id`s.
  - Scrub `classification_scores=[]`, `classifier_mode=None`, `classifier_model=None`, `classifier_latency_ms=None`, and `sticky_preemption_blocked_rule_name=None` in `campaign_export.py` (and perform defense-in-depth scrubbing in `campaign_ingest_structure.py` while validating legacy archives cleanly).

### 3. Reactive Hard-Block Fallback Erasing Diagnostics & Missing `profiles_match` Guard
- **Trap:**
  - In `phase1_to_3.py` (line 657), `phase4_stream.py` (line 407), and `chapter_routes.py` (line 361), reactive fallback replaces `route_exec = fb_exec`, discarding `classification_scores`, `classifier_mode`, `classifier_model`, `classifier_latency_ms`, and `sticky_preemption_blocked_rule_name` from the initial pass—erasing diagnostics on the exact turns users most need to inspect.
  - `chapter_routes.py` (line 360) also lacks `not profiles_match(fb_exec.actor_profile, route_exec.actor_profile)` (unlike `phase4_stream.py`), so if a user's Chapter Model Override matches their fallback rule's Actor model, a blocked chapter retries the exact same model.
- **Mitigation:**
  - Add `prior_decision: TurnRoutingDecision | None = None` to `resolve_fallback_rule()` (`model_router.py`) so all reactive fallback call sites preserve the initial turn's classification diagnostics.
  - Guard chapter fallback with `not profiles_match(fb_exec.actor_profile, route_exec.actor_profile)`.

### 4. Existing `settings_service.py` Silent-Drop Trap & Provider Lifecycle Gaps
- **Trap:**
  - `apply_settings()` (`backend/app/providers/settings_service.py`, lines 97–121) currently omits copying `chapter_max_tokens`, `chapter_context_size`, and `chapter_temperature` onto the live `settings` singleton—meaning admin Chapter Novelization updates silently fail to persist! Adding `chapter_actor_profile` would hit the exact same bug and bypass `_require_system_provider`.
  - `backend/app/providers/references.py` (`find_references`, `_user_override_rows`, `clear_user_overrides`) and `backend/app/providers/seeder.py` (`promote_single_user_overrides_to_system`) only track `actor_profile` and `clerk_profile` (+ `model_routing` in `seeder.py`). Deleting a provider referenced by `chapter_actor_profile` would leave dangling IDs, and single-user promotion would leave stale `user_model_settings.chapter_actor_profile_json` rows behind.
- **Mitigation:**
  - Validate `updated.chapter_actor_profile.provider_id` via `_require_system_provider` and explicitly copy `chapter_actor_profile`, `chapter_max_tokens`, `chapter_context_size`, and `chapter_temperature` inside `apply_settings()`.
  - Wire `chapter_actor_profile` / `chapter_actor_profile_json` into `references.py`, `seeder.py`, and `providerFormHelpers.ts` (`describeProviderReference`).

### 5. `_sanitize_user_profile` Context Corruption, Clear Semantics & Single-User Split-Brain
- **Trap:**
  - `_sanitize_user_profile()` (`backend/app/routers/settings.py`, lines 222–233) unconditionally replaces `context_size=None` with `DEFAULT_CLERK_CONTEXT_SIZE` (`8192`) for any non-`"actor"` role (or `12288`), and replaces empty `provider_id` with `default.provider_id`. That would silently clamp a cloud Chapter Model's `context_size` to `8192`!
  - In `singleUserMode`, `ProfilePreferencesTab.tsx` hides `Providers` and `Models` while keeping `Behavior` visible, whereas `update_profile_models()` clears model/routing overrides so `AppSettings` stays authoritative.
- **Mitigation:**
  - Add `preserve_none_context: bool = False` (and require explicit `provider_id` when sanitizing `chapter_actor_profile`) in `_sanitize_user_profile()`, preserving `context_size=None` while still stripping `base_url`/`api_key` and enforcing `resolve_endpoint`.
  - Clear `payload.chapter_actor_profile = None` in `update_profile_models()` under `is_single_user_passwordless_mode()`, hide `ChapterModelOverrideControl` with an Admin-Settings hint under `singleUserMode` in `ProfileBehaviorCards.tsx`, and keep full-row upsert semantics so `null` cleanly deletes the override.
  - Validate incomplete `provider_id` / `model` in both `canAutoSaveProfileModels()` and `AdminModelsTab.tsx` submit gating.

### 6. `tach check` Layering Constraint & Hardcoded `12288` Chapter Context Ceiling
- **Trap:**
  - `chapter_novelizer.py` defaults `context_size=None` to `12288`, needlessly chunking large-context cloud chapter models.
  - However, `backend/tach.toml` restricts `app.dependencies` to `["app.auth", "app.config", "app.db", "app.providers", "app.schemas", "app.security"]`—importing `resolve_actor_context_ceiling` from `app.engine.*` inside `dependencies.py` will **fail `tach check`**!
- **Mitigation:**
  - Keep `resolve_chapter_profile(eff, *, actor_override=None, probed_context_size=None)` in `backend/app/dependencies.py` strictly pure (`eff.chapter_context_size` → `probed_context_size` → `base.context_size` → `eff.actor.context_size`).
  - Resolve `probed_ctx, _ = resolve_actor_context_ceiling(route_exec.actor_profile, provider_store=repo.providers)` inside `backend/app/routers/campaign_routes/chapter_routes.py` (which belongs to `app.routers`, already allowed to import `app.engine.phase2_context`) when `eff.chapter_context_size is None`, and pass `probed_context_size=probed_ctx`.

### 7. Ratcheted Code-Size Budget Collisions (0–1 LOC Headroom Across 7 Target Files)
- **Trap:** `scripts/code_budget_baseline.json` caps 7 target files/functions with **0–1 LOC headroom**:
  - `auth_users.py` (`999 / 999`), `dependencies.py` (`904 / 904`), `chapter_routes.py::stream_campaign_chapter_generation` (`335 / 335`) & `event_stream` (`281 / 281`), `ContextHealthModal.tsx` (`1049 / 1049`), `ProfileBehaviorCards.tsx` (`894 / 894`), `ProfilePreferencesTab.tsx` (`992 / 992`), `StoryModal.tsx` (`799 / 800`), plus `model_router.py` (`736 / 800`, 64 LOC left). Adding code directly into these files will immediately fail `scripts/check_code_budgets.py --check`.
- **Mitigation (Pre-Planned Modular Extractions):**
  - `backend/app/engine/chapter_routing.py` (registered in `backend/tach.toml`, re-exported from `model_router.py`): houses `build_chapter_default_execution`, `resolve_chapter_routing_sync`, and `build_chapter_routing_digest` so `model_router.py` stays well under 800 LOC.
  - `backend/app/routers/campaign_routes/chapter_routes.py`: extract async helper `_resolve_chapter_stream_route(...)` out of `stream_campaign_chapter_generation` / `event_stream` so neither function grows past its baseline.
  - `backend/app/db/repos/user_model_settings.py`: extract `get_user_model_settings`, `save_user_model_settings`, and `delete_user_model_settings` out of `auth_users.py` (composed into `AuthUsersMixin`).
  - `backend/app/providers/effective_routing.py` (inside `app.providers`, permitted by `app.dependencies` in `tach.toml`): extract `_finalize_routing_profile` / `_finalize_routing_config` / `resolve_chapter_actor_override` so `dependencies.py` shrinks well below 904 LOC.
  - `frontend/src/components/chat/ContextHealthRoutingTab.tsx`: keeps `ContextHealthModal.tsx` below 1049 LOC.
  - `frontend/src/components/auth/ChapterModelOverrideControl.tsx`: shared between `AdminModelsTab.tsx` and `ProfileBehaviorCards.tsx`, avoiding duplication and keeping `ProfileBehaviorCards.tsx <= 894` LOC.
  - Move `formatModelWarningRoleLabel` into `frontend/src/utils/profilePreferences.ts` so `ProfilePreferencesTab.tsx` shrinks below 992 LOC.
  - Pass a single `chapterModelDefaults?: { chapterActorProfile: ModelProfile | null; primaryActorModel: string | null }` prop through `StoryModal.tsx` (trimming 2 redundant comment/blank lines so `StoryModal.tsx <= 800` LOC).

### 8. Chapter Selector Redundancy, Badge Mislabeling & Frontend Verification Gates
- **Trap:** `ChapterCreateModal.tsx` line 282 checks `isNonPrimaryRoutingDecision(estimate.routing_decision)` which returns `false` when `source === "turn_override"` and `rule_id === null`—causing `routing_mode="chapter_default"` to be mislabeled as `"Route: Primary Model"`. Also, showing both `"Auto (Chapter Model)"` and `"Chapter Model"` when routing is disabled is redundant.
- **Mitigation:**
  - Extract pure helpers `parseChapterRouteSelection(value)` and `formatChapterRouteBadgeLabel(...)` in `frontend/src/components/story/chapterHelpers.ts`, shared across `ChapterCreateModal.tsx` and `StoryChaptersTab.tsx` / `ChapterSubpanels.tsx`.
  - Keep `frontend/src/types/{routing,chapter,auth}.ts` leaf-layered (`npm --prefix frontend run arch:check`), place CSS in `04c-whispers-telemetry-and-routing.css`, `14-story-and-bookmarks.css`, and `15-responsive.css` with zero `!important` (`css:audit`, ensuring `.context-health-tabs` wraps/scrolls cleanly at `620px`), and verify clean-room `npx tsc --typeRoots ./node_modules/@types --noEmit` + Node-only Vitest (`ReactDOMServer.renderToStaticMarkup`).
