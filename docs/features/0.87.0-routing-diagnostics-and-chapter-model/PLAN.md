---
feature: routing-diagnostics-and-chapter-model
target_version: 0.87.0
document_type: plan
status: completed
last_updated: 2026-12-05
---

# Implementation Plan — Model Routing Diagnostics & Chapter Model Override

## Step 1: Worktree & Feature Package
- [x] Create isolated worktree `.worktrees/routing-diagnostics-and-chapter-model` on branch `feat/routing-diagnostics-and-chapter-model`
- [x] Author `FRD.md` (`docs/features/TBD-routing-diagnostics-and-chapter-model/FRD.md`)
- [x] Author `REVIEW.md` (`docs/features/TBD-routing-diagnostics-and-chapter-model/REVIEW.md`)
- [x] Author `PLAN.md` (`docs/features/TBD-routing-diagnostics-and-chapter-model/PLAN.md`)
- [x] Obtain explicit user approval before writing production code

## Step 2: Backend Config, Leaf Schemas, Migration, Modular Extractions & Settings Governance
- [x] `backend/app/config.py`: add optional `chapter_actor_profile: ModelProfile | None = None` to `AppSettings` (keeping `app.config` free of `app.schemas` imports for `tach check`)
- [x] `backend/app/schemas/routing.py`:
  - Add `RoutingClassifierMode = Literal["phase1_piggyback", "standalone", "skipped"]`
  - Add `RuleClassificationSnapshot` (`rule_id`, `rule_name`, `confidence`, `threshold`, `strict`, `passed`, `reason`)
  - Extend `TurnRoutingDecision` with `classification_scores`, `classifier_mode`, `classifier_model`, `classifier_latency_ms`, and `sticky_preemption_blocked_rule_name`
  - Add `"chapter_default"` to `RoutingMatchSource`
- [x] `backend/app/schemas/chapter.py`: extend `ChapterRoutingMode` to `Literal["auto", "chapter_default", "primary", "rule"]`
- [x] `backend/app/schemas/auth.py`:
  - Extend `EffectiveWarning.role` with `"chapter_actor"`
  - Add `chapter_actor_profile: ModelProfile | None = None` to `UserModelSettingsPayload`
  - Add `effective_chapter_actor_profile`, `user_chapter_actor_profile`, `default_chapter_actor_profile` to `ProfileModelSettingsResponse`
- [x] SQLite schema, migration & repository extraction (respecting `auth_users.py` 999 LOC cap):
  - `backend/app/db/schema.sql`: add `chapter_actor_profile_json TEXT NULL` to `user_model_settings`
  - Create `backend/app/db/migrations/versions/m0002_chapter_actor_profile.py` (`MigrationSpec` with idempotent `PRAGMA table_info` check; do not duplicate in frozen `legacy_columns.py`)
  - Extract user model settings persistence (`get_user_model_settings`, `save_user_model_settings`, `delete_user_model_settings`) into `backend/app/db/repos/user_model_settings.py` (composed into `AuthUsersMixin`), adding `chapter_actor_profile_json` read/write support
- [x] Settings validation, provider lifecycle, authz & resolution (respecting `dependencies.py` 904 LOC cap & `tach.toml` boundaries):
  - `backend/app/providers/settings_service.py`: validate `updated.chapter_actor_profile.provider_id` via `_require_system_provider` and explicitly copy `chapter_actor_profile`, `chapter_max_tokens`, `chapter_context_size`, and `chapter_temperature` in `apply_settings()`
  - `backend/app/providers/references.py`: include `app_settings.chapter_actor_profile` and `user_model_settings.chapter_actor_profile_json` in `find_references`, `_user_override_rows`, and `clear_user_overrides`
  - `backend/app/providers/seeder.py`: promote and clear `chapter_actor_profile` in `promote_single_user_overrides_to_system`
  - Extract `_finalize_routing_profile`, `_finalize_routing_config`, and `resolve_chapter_actor_override` into `backend/app/providers/effective_routing.py` (keeping `dependencies.py <= 904` LOC and free of `app.engine.*` imports)
  - `backend/app/routers/settings.py`: redact `chapter_actor_profile` in `_redacted_for_user` / `get_profile_models()`, add `preserve_none_context` + explicit `provider_id` handling in `_sanitize_user_profile`, enforce `allow_user_model_overrides` / `allow_user_providers` 403 guard + single-user clearing in `update_profile_models()`, and include `chapter_actor_profile` in `has_override`
  - `backend/app/dependencies.py`: add `chapter_actor_profile` to `EffectiveModels`, call `effective_routing.py` helpers for graceful fallback + `EffectiveWarning(role="chapter_actor", ...)`, and keep `resolve_chapter_profile(eff, *, actor_override=None, probed_context_size=None)` pure (`eff.chapter_context_size` → `probed_context_size` → `base.context_size` → `eff.actor.context_size`)

## Step 3: Turn Routing Classification Snapshots & `.zcc` Privacy Scrubbing
- [x] `backend/app/engine/model_router.py`:
  - Add `build_classification_snapshots(rules, scores)` (ordered across enabled LLM-scorable rules, defaulting omitted rules to `0.0` and ignoring unknown IDs)
  - Thread `classification_scores`, `classifier_mode`, `classifier_model`, `classifier_latency_ms`, and `sticky_preemption_blocked_rule_name` through `build_primary_execution`, `build_rule_execution`, and `finalize_classification_or_sticky`
  - Update `resolve_fallback_rule(..., prior_decision=None)` to preserve classification diagnostics across reactive fallbacks
- [x] `backend/app/routers/campaign_routes/turn_exec/phase1_to_3.py` & `phase4_stream.py`:
  - Capture classifier mode, model, wall-clock latency (`time.monotonic()` around `_run_phase1_with_fallback` when Phase 1 routing rules are active), and snapshots for both standalone and Phase 1 piggyback paths, plus `"skipped"` when fast-trigger/override/pinned resolved while routing is enabled
  - Keep `classifier_mode=None` and `classification_scores=[]` when routing is disabled
  - Pass `prior_decision=ctx.route_exec.decision` to `resolve_fallback_rule` in Phase 3 (`phase1_to_3.py`) and Phase 4 (`phase4_stream.py`)
- [x] `backend/app/services/zcc/campaign_export.py` & `campaign_ingest_structure.py`: scrub `classification_scores`, `classifier_mode`, `classifier_model`, `classifier_latency_ms`, and `sticky_preemption_blocked_rule_name` on export (and as defense-in-depth on import)

## Step 4: Chapter Model Override Precedence & Routing Resolution
- [x] Create `backend/app/engine/chapter_routing.py` (register in `backend/tach.toml` and re-export from `model_router.py` so `model_router.py` stays well under 800 LOC):
  - Move `resolve_chapter_routing_sync` and `build_chapter_routing_digest` here, add `build_chapter_default_execution(...)` (`source="chapter_default"`)
  - Honor `"primary"` > `"chapter_default"` > `"rule"` > `"auto"` precedence (content rules always outrank `chapter_default_actor`; fallback to `chapter_default_actor` when no rule matches or routing is disabled)
- [x] `backend/app/routers/campaign_routes/chapter_routes.py`:
  - Extract async helper `_resolve_chapter_stream_route(...)` to keep `stream_campaign_chapter_generation` (`<= 335` LOC) and `event_stream` (`<= 281` LOC) within baseline budgets
  - Pass `chapter_default_actor=eff.chapter_actor_profile` into `resolve_chapter_routing_sync` in both `estimate_campaign_chapter` and `_resolve_chapter_stream_route`
  - In `_resolve_chapter_stream_route` when `needs_llm_classify` runs and no content rule wins, substitute `eff.chapter_actor_profile` (`source="chapter_default"`) while preserving `classification_scores`, classifier metadata, and warnings
  - Surface any `chapter_actor` availability warning from `eff.warnings` non-blockingly when fallback runs
  - Add `not profiles_match(fb_exec.actor_profile, route_exec.actor_profile)` guard and `prior_decision=route_exec.decision` on reactive chapter fallback
  - Compute `probed_ctx, _ = resolve_actor_context_ceiling(route_exec.actor_profile, provider_store=repo.providers)` when `eff.chapter_context_size is None` and pass `probed_context_size=probed_ctx` into `resolve_chapter_profile(...)`, and ensure `prose_model_name` records the effective post-routing/post-fallback `chapter_profile.model`

## Step 5: Frontend Context Health `Routing` Tab & Turn Card Shortcut
- [x] `frontend/src/types/routing.ts`, `chapter.ts`, `auth.ts`: mirror `RuleClassificationSnapshot`, `RoutingClassifierMode`, extended `TurnRoutingDecision`, `"chapter_default"` `RoutingMatchSource`, `"chapter_default"` `ChapterRoutingMode`, `"chapter_actor"` `EffectiveWarning.role`, and `chapter_actor_profile` fields
- [x] `frontend/src/components/chat/routingHelpers.ts`: add `hasMeaningfulRoutingData()`, classifier mode labels, and `"chapter_default"` formatting in `formatRoutingSourceLabel()`
- [x] Create `frontend/src/components/chat/ContextHealthRoutingTab.tsx` (decision summary, classifier metadata, per-rule score bars with thresholds/reasons, sticky preemption callout, and empty states)
- [x] `frontend/src/components/chat/ContextHealthModal.tsx` (net shrink below 1049 LOC):
  - Add `"routing"` tab to `ContextHealthTab`, gated by `Boolean(routingConfig?.enabled) || hasMeaningfulRoutingData(inspectedTurn?.routing)` (falling back to `"telemetry"` if switching to an unrouted turn while routing is off)
  - Slim Telemetry routing banner to a compact summary with a `View Routing →` tab-switch button
- [x] `frontend/src/components/chat/TurnProseModelPill.tsx`, `TurnFooterBar.tsx`, `TurnCard.tsx`, `ChatTurnFeed.tsx`, `ChatStage.tsx`:
  - Pass `routingConfig` into `ContextHealthModal` and `TurnProseModelPill`
  - Support optional `initialTab?: ContextHealthTab` on `onOpenContextHealthForTurn` / `onInspectFullTelemetry`
  - Render **`View Routing`** shortcut inside `TurnProseModelPill` popover when `routingConfig?.enabled || hasMeaningfulRoutingData(effectiveRouting)`
- [x] `frontend/src/styles/04c-whispers-telemetry-and-routing.css` & `15-responsive.css`: style the `Routing` tab, score bars, and responsive 5-tab bar at `620px` (no `!important`)

## Step 6: Frontend Chapter Model Override Settings & Per-Chapter Controls
- [x] `frontend/src/utils/profilePreferences.ts`:
  - Wire `chapterActorProfile` into `ProfileModelDraft`, defaults, payload builder, dirty-check signature, and `canAutoSaveProfileModels()` (rejecting incomplete `provider_id`/`model` when custom chapter model is toggled on)
  - Add `formatModelWarningRoleLabel` helper (moving switch block out of `ProfilePreferencesTab.tsx`)
- [x] Create `frontend/src/components/auth/ChapterModelOverrideControl.tsx` (shared toggle + `ModelPicker` + optional reset slot)
- [x] `frontend/src/components/auth/AdminModelsTab.tsx`: mount `ChapterModelOverrideControl` (`systemOnly={true}`) inside `Advanced Settings → Chapter Novelization Defaults`, update `formatAdvancedSettingsSummary()`, and gate Save button on valid chapter model selection
- [x] `frontend/src/components/auth/ProfileBehaviorCards.tsx` & `ProfilePreferencesTab.tsx` (keeping both `<=` baseline LOC):
  - Mount `ChapterModelOverrideControl` (`systemOnly={false}`, respecting `isLocked`, hidden with Admin-Settings hint under `singleUserMode`) + `FieldResetButton` in `Preferences → Behavior → Chapter Novelization`
  - Use `formatModelWarningRoleLabel` in `ProfilePreferencesTab.tsx`
- [x] `frontend/src/components/providers/providerFormHelpers.ts`: map `"chapter_actor"` to `"Chapter Novelization"` in `describeProviderReference`
- [x] `frontend/src/components/story/chapterHelpers.ts`, `ChapterCreateModal.tsx`, `ChapterSubpanels.tsx`, `StoryChaptersTab.tsx`, `StoryModal.tsx`, `CampaignModalsHost.tsx`:
  - Add pure helpers `parseChapterRouteSelection(value)` and `formatChapterRouteBadgeLabel(estimate, chapterActorProfile, primaryActorModel)` in `chapterHelpers.ts`
  - Pass `chapterModelDefaults?: { chapterActorProfile: ModelProfile | null; primaryActorModel: string | null }` from `CampaignModalsHost.tsx` to `ChapterCreateModal` and `StoryModal` (keeping `StoryModal.tsx <= 800` LOC) → `StoryChaptersTab` → `ChapterRegenPanel`
  - Render non-redundant route options (when routing off: `Chapter Model (<model>) — Default` + `Primary Prose (<model>)`; when routing on: `Auto`, `Chapter Model`, `Primary Prose`, and enabled rules) and accurate badge labels for `chapter_default` / `turn_override`

## Step 7: In-App Codex Sync & Architecture Docs
- [x] Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` for the Context Health `Routing` tab and Chapter Model Override + precedence
- [x] Regenerate architecture docs (`backend/.venv/bin/python scripts/generate_arch_docs.py`)

## Step 8: Tests & Verification Gate
- [x] Backend tests (`backend/tests/test_model_routing.py`, `backend/tests/test_chapters.py` / settings & provider lifecycle tests):
  - **AC-1:** Snapshot persistence for standalone + Phase 1 piggyback + skipped + disabled routing, omitted-rule `0.0` synthesis, unknown-ID filtering, and sticky preemption notes
  - **AC-2:** Reactive fallback snapshot preservation across Phase 3, Phase 4, and Chapters + Chapter `profiles_match` guard
  - **AC-3:** `.zcc` export scrubbing of `classification_scores`/`classifier_*`/`sticky_preemption_blocked_rule_name` and legacy/untrusted `.zcc` import compatibility
  - **AC-5:** `m0002_chapter_actor_profile` migration, `apply_settings` persistence for all chapter fields, `references.py` & `seeder.py` chapter model lifecycle, `/api/profile/models` 403/SSRF/`preserve_none_context`/clear-on-null/single-user checks
  - **AC-6:** Unavailable `chapter_actor_profile` graceful fallback + `EffectiveWarning(role="chapter_actor")`, and probed `resolve_actor_context_ceiling` when `chapter_context_size` is `None`
  - **AC-7:** Chapter routing precedence (`primary` > `chapter_default` > `rule` > `auto` content rules > `chapter_default` fallback > `primary`)
- [x] Frontend tests (`frontend/src/components/__tests__/contextHealth.test.tsx`, `modelRouting.test.tsx`, `adminProvidersModelsUx.test.tsx`, `profilePreferences.test.ts`):
  - **AC-4:** `hasMeaningfulRoutingData()`, 5-tab `ContextHealthModal` rendering with score bars & preemption notice, Telemetry slim banner, `TurnProseModelPill` `View Routing` shortcut
  - **AC-5 & AC-7:** `parseChapterRouteSelection()`, `formatChapterRouteBadgeLabel()`, `ChapterCreateModal` & `ChapterRegenPanel` non-redundant options when routing is off vs. on, `profilePreferences` draft/payload/auto-save validation, `describeProviderReference("chapter_actor")`
- [x] Run full verification gate inside `.worktrees/routing-diagnostics-and-chapter-model/`:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/pytest backend/tests`
  - `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) && npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py --check`

## Step 9: Planned `../cybercantina-wiki` Updates (Apply at Merge Time Only)
- [x] `../cybercantina-wiki/Providers-Models-and-Embeddings.md`: document optional Chapter Novelization Model Override in Admin `Advanced Settings` and User `Preferences → Behavior`, its independence from Situational Model Routing, and precedence rules.
- [x] `../cybercantina-wiki/Live-Inspector-Map-and-Timeline.md`: document the Context Health `Routing` tab (decision trace, per-rule confidence bars, sticky preemption, classifier metadata) and `TurnProseModelPill`'s `View Routing` shortcut.
- [x] `../cybercantina-wiki/Playing-Directing-and-Mechanics.md`: document the per-chapter route selector options (`Auto`, `Chapter Model`, `Primary Prose`, and routing rules) and `chapter_context_size` auto-ceiling behavior.
