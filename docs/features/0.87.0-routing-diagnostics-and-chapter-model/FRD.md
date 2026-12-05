---
feature: routing-diagnostics-and-chapter-model
target_version: 0.87.0
document_type: frd
status: completed
last_updated: 2026-12-05
---

# Feature Requirements Document — Model Routing Diagnostics & Chapter Model Override

## 1. Overview & Motivation

Situational Model Routing (`v0.59.0`) and Chapter Novelization (`v0.55.0`) currently suffer from two usability gaps:

1. **Routing Calibration Blind Spot in Live Play:** `ContextHealthModal` (`frontend/src/components/chat/ContextHealthModal.tsx`) only renders a situational routing banner when a non-primary rule wins, reactive fallback fires, or a warning occurs. When the classifier runs and **Primary** wins (or when a non-strict rule is blocked by an active Strict sticky cooldown), players get zero per-rule confidence scores or classifier metadata in-session—forcing them to copy-paste turns into the Settings dry-run sandbox (`Test Rules Sandbox`) to understand why a rule did or did not trigger. Moreover, `TurnRoutingDecision` discards the per-rule `scores` list immediately after `finalize_classification_or_sticky`, making historical turn inspection impossible.
2. **Chapter Novelization Model Mismatch:** Local RP-tuned prose models that excel at turn-by-turn roleplay often struggle with long-horizon transcript synthesis, POV translation, and multi-thousand-word chapter structure. Adding a 4th top-level card to `ModelDeck` would complicate onboarding for most users, while modeling chapter selection as a content routing rule inside `ModelRoutingPanel` would break when routing is disabled, leak into turn classification/overrides/cooldowns, and collide with `resolve_chapter_profile()` sampling overrides (`chapter_max_tokens`, `chapter_context_size`, `chapter_temperature`).

This feature resolves both cleanly:
- **Part 1 — Context Health `Routing` Tab & Per-Turn Classification Snapshots:** Persist a compact per-turn classification snapshot inside `turn_nodes.routing_json`, scrub it on `.zcc` export, expose a dedicated 5th **`Routing`** tab in `ContextHealthModal`, slim the Telemetry routing banner to a link, and add a **`View Routing`** shortcut inside `TurnProseModelPill`.
- **Part 2 — Optional Chapter Novelization Model Override:** Add an optional **`Chapter Model Override`** (`chapter_actor_profile`, defaulting to *"Inherit Primary Prose Model"*) directly inside the existing Chapter Novelization settings (Admin `Advanced Settings → Chapter Novelization Defaults` and User `Preferences → Behavior → Chapter Novelization`), acting as the chapter baseline whenever Situational Model Routing is disabled or no situational content rule matches.

### Hard Scope & Explicit Non-Goals
- **No 4th `ModelDeck` card:** Keep `ModelDeck` strictly Actor, Clerk, and Vectors/Embeddings.
- **No footer/pseudo-rule inside `ModelRoutingPanel`:** Chapter Model Override is configured solely in Chapter Novelization settings and per-chapter selectors.
- **No separate Chapter Clerk model override:** Chapter title/summary synthesis continues using `eff.clerk` unless an `actor_and_clerk` situational routing rule matches the chapter.
- **No per-campaign chapter model override:** Chapter model override lives at Admin system defaults + User model preferences, matching `chapter_max_tokens`, `chapter_context_size`, and `chapter_temperature`.

---

## 2. Part 1 — Context Health `Routing` Tab & Per-Turn Classification Snapshots

### 2.1 Backend Schema & Snapshot Persistence (`TurnRoutingDecision`)
Store classification diagnostics directly inside the existing `turn_nodes.routing_json` JSON payload (no SQLite DDL migration needed for Part 1).

1. **Leaf Schemas (`backend/app/schemas/routing.py` & `frontend/src/types/routing.ts`):**
   - Add `RoutingClassifierMode = Literal["phase1_piggyback", "standalone", "skipped"]`.
   - Add `RuleClassificationSnapshot(BaseModel)`:
     - `rule_id: str` (`min_length=1`, `max_length=64`)
     - `rule_name: str` (`default=""`, `max_length=80`)
     - `confidence: float` (`ge=0.0`, `le=1.0`)
     - `threshold: float` (`ge=0.0`, `le=1.0`)
     - `strict: bool = False`
     - `passed: bool = False` (`confidence >= threshold`)
     - `reason: str = ""` (cleaned single-line, `max_length=200`)
   - Extend `TurnRoutingDecision` with backward-compatible defaults:
     - `classification_scores: list[RuleClassificationSnapshot] = Field(default_factory=list)`
     - `classifier_mode: RoutingClassifierMode | None = None`
     - `classifier_model: str | None = None`
     - `classifier_latency_ms: int | None = Field(default=None, ge=0)`
     - `sticky_preemption_blocked_rule_name: str | None = None` (populated when a non-strict rule passed its threshold during classification, yet an active Strict sticky cooldown prevented preemption).

2. **Snapshot Assembly (`backend/app/engine/model_router.py` & `backend/app/routers/campaign_routes/turn_exec/phase1_to_3.py` & `phase4_stream.py`):**
   - Snapshotting `rule_name`, `threshold`, and `strict` at turn execution time ensures historical turns remain accurate even if rules are later edited, reordered, or deleted.
   - Add helper `build_classification_snapshots(rules: Sequence[ModelRoutingRule], scores: Sequence[RuleClassificationScore]) -> list[RuleClassificationSnapshot]`:
     - Iterate over enabled LLM-scorable `rules` in configured priority order (`get_llm_scorable_rules(rules)`).
     - Look up each rule's score in `scores` by `rule_id`.
     - If an enabled scorable rule was omitted by a local decoder, synthesize a zero-score entry (`confidence=0.0, passed=False, reason=""`) so all active scorable rules remain inspectable; ignore any hallucinated `rule_id`s not present in `rules`.
   - Update `finalize_classification_or_sticky(...)`, `build_primary_execution(...)`, and `build_rule_execution(...)` to accept optional `classifier_mode`, `classifier_model`, `classifier_latency_ms`, `classification_scores`, and record `sticky_preemption_blocked_rule_name` when `sticky[0].strict_no_primary_fallback` blocks a passing non-strict `winning_rule`.
   - Update `resolve_fallback_rule(..., prior_decision: TurnRoutingDecision | None = None)` so reactive hard-block fallback (`phase1_to_3.py` Phase 3 retry, `phase4_stream.py` Phase 4 retry, and `chapter_routes.py` Chapter retry) **preserves** `classification_scores`, `classifier_mode`, `classifier_model`, `classifier_latency_ms`, and `sticky_preemption_blocked_rule_name` from `prior_decision`.
   - In `phase1_to_3.py`:
     - **Standalone classifier (`_resolve_classifier_or_fallback`):** pass `classifier_mode="standalone"`, `classifier_model=classifier_prof.model`, `classifier_latency_ms=lat_ms`.
     - **Phase 1 piggyback (`_execute_phase1_pre_turn`):** measure elapsed wall time (`time.monotonic()`) around `_run_phase1_with_fallback` whenever `ctx.phase1_routing_rules` is non-empty, and pass `classifier_mode="phase1_piggyback"`, `classifier_model=phase1_clerk_profile.model`, `classifier_latency_ms=p1_elapsed_ms` (if offline heuristic fallback returns `routing_scores=[]`, `build_classification_snapshots` still populates `0.0` snapshots cleanly).
     - **Fast-trigger / per-turn override / campaign-pinned / no-scorable-rules turns (when routing enabled):** set `classifier_mode="skipped"`.
     - **Global routing disabled (`not routing_config.enabled` and no override warning):** leave `classifier_mode=None` and `classification_scores=[]` so non-routing turns remain indistinguishable from legacy primary turns.

3. **`.zcc` Export & Import Privacy (`backend/app/services/zcc/campaign_export.py` & `campaign_ingest_structure.py`):**
   - In `campaign_export.py`, alongside existing scrubbing (`rule_id=None`, `warning=None`, `sticky_cooldown_remaining=0`), explicitly scrub:
     - `classification_scores=[]`
     - `classifier_mode=None`
     - `classifier_model=None`
     - `classifier_latency_ms=None`
     - `sticky_preemption_blocked_rule_name=None`
   - In `campaign_ingest_structure.py`, keep `TurnRoutingDecision.model_validate_json` compatible with both pre-feature and post-feature archives, resetting `sticky_cooldown_remaining=0` and scrubbing any stale `classification_scores`/`classifier_*`/`sticky_preemption_blocked_rule_name` fields as defense-in-depth on untrusted imports.

### 2.2 Context Health `Routing` Tab & Turn Card Shortcut
1. **Tab Visibility (`hasMeaningfulRoutingData` in `frontend/src/components/chat/routingHelpers.ts`):**
   - Because `save_turn.py` persists `TurnRoutingDecision(source="primary")` even when Situational Model Routing is disabled, naive `Boolean(turn.routing)` checks would falsely expose the `Routing` tab to non-routing users.
   - Define `hasMeaningfulRoutingData(routing?: TurnRoutingDecision | null): boolean`: returns `true` iff `routing` is present and any of:
     - `isNonPrimaryRoutingDecision(routing)`
     - `routing.fallback_triggered`
     - `Boolean(routing.warning)`
     - `(routing.classification_scores?.length ?? 0) > 0`
     - `routing.classifier_mode === "phase1_piggyback" || routing.classifier_mode === "standalone" || routing.classifier_mode === "skipped"`
   - In `ContextHealthModal.tsx`, show the 5th **`Routing`** tab (`ContextHealthTab = "telemetry" | "scene_recall" | "episodic_memory" | "lore_index" | "routing"`) whenever `Boolean(routingConfig?.enabled) || hasMeaningfulRoutingData(inspectedTurn?.routing)`.
   - If `activeTab === "routing"` is selected while switching to an unrouted turn when `routingConfig?.enabled` is falsy and `hasMeaningfulRoutingData` is false, fall back to `"telemetry"`.

2. **`Routing` Tab Content (`frontend/src/components/chat/ContextHealthRoutingTab.tsx`):**
   - **Decision Summary Card:** Selected route (`rule_name || rule_id || "Primary"`), match source badge (`formatRoutingSourceLabel`), scope (`Actor only` / `Actor + Clerk`), target Actor model + provider color/name, sticky cooldown remaining, fallback triggered + `fallback_reason`, `warning` callout, and `sticky_preemption_blocked_rule_name` callout if Strict cooldown blocked a non-strict candidate.
   - **Classifier Execution Metadata Row:** Mode (`Phase 1 Piggyback`, `Standalone Classifier`, or `Skipped`), classifier model name, and latency (`ms`).
   - **Per-Rule Score Breakdown:** Reuses the `.routing-score-*` progress bar & threshold comparison layout from `ModelRoutingPanel.tsx` for each `RuleClassificationSnapshot`:
     - Rule name + optional `Strict` badge + `Winner` badge (when matching `routing.rule_id` and source is classifier-driven).
     - Confidence `%` vs. `min {threshold}%` with pass/fail styling and bar fill.
     - Classifier `reason` string.
   - **Helpful Empty States:** Distinct messages for (a) Turn #0 / no routing decision recorded yet, (b) classifier skipped (`fast_trigger`, `turn_override`, `campaign_pinned`, `sticky_cooldown` without LLM pass, or 0 LLM-scorable rules), and (c) older routed turns recorded before per-rule score snapshots existed.

3. **Telemetry Tab Slimming & `TurnProseModelPill` Shortcut:**
   - Replace the multi-line `.context-health-routing-card` in the `Telemetry` tab with a compact one-line summary banner showing the route label + model and a **`View Routing →`** button that switches `activeTab` to `"routing"`.
   - Pass `routingConfig` into `ContextHealthModal` from `ChatStage.tsx`.
   - Extend `onOpenContextHealthForTurn` / `onInspectFullTelemetry` with an optional `initialTab?: ContextHealthTab` parameter across `TurnProseModelPill.tsx`, `TurnFooterBar.tsx`, `TurnCard.tsx`, `ChatTurnFeed.tsx`, and `ChatStage.tsx` (note: `ChatTurnFeed.tsx` already passes `tab?: ContextHealthTab` in `onOpenContextHealthTurn`).
   - Inside `TurnProseModelPill.tsx`'s popover footer, when `routingConfig?.enabled || hasMeaningfulRoutingData(effectiveRouting)`, render a **`View Routing`** button alongside **`Inspect all 4 phases`** that closes the popover and opens `ContextHealthModal` directly on the `"routing"` tab.

---

## 3. Part 2 — Optional Chapter Novelization Model Override

### 3.1 Configuration, Schema & Migration
1. **`AppSettings` (`backend/app/config.py`):**
   - Add `chapter_actor_profile: ModelProfile | None = Field(default=None, description="Optional dedicated Actor/Prose model profile used as the Chapter Novelization baseline when no situational routing rule matches.")`.
2. **Database Schema & Append-Only Migration:**
   - Update `backend/app/db/schema.sql` (`user_model_settings` table) to include `chapter_actor_profile_json TEXT NULL`.
   - Add `backend/app/db/migrations/versions/m0002_chapter_actor_profile.py` (`version="0002_chapter_actor_profile"`) that checks `PRAGMA table_info(user_model_settings)` and executes `ALTER TABLE user_model_settings ADD COLUMN chapter_actor_profile_json TEXT NULL` if missing (do **not** duplicate in frozen `legacy_columns.py`).
   - Extract user-model-settings SQLite persistence (`get_user_model_settings`, `save_user_model_settings`, `delete_user_model_settings`) into `backend/app/db/repos/user_model_settings.py` (composed into `AuthUsersMixin` / `CantinaRepository`) and persist/hydrate `chapter_actor_profile_json`.
3. **API & Leaf Schemas:**
   - `backend/app/schemas/auth.py`:
     - Extend `EffectiveWarning.role` to `Literal["actor", "clerk", "chapter_actor", "routing_classifier", "routing_actor", "routing_clerk"]`.
     - Add `chapter_actor_profile: ModelProfile | None = None` to `UserModelSettingsPayload`.
     - Add `effective_chapter_actor_profile`, `user_chapter_actor_profile`, and `default_chapter_actor_profile` to `ProfileModelSettingsResponse`.
   - `backend/app/schemas/routing.py` & `frontend/src/types/routing.ts`:
     - Add `"chapter_default"` to `RoutingMatchSource` (label: `"Chapter Model"`).
   - `backend/app/schemas/chapter.py` & `frontend/src/types/chapter.ts`:
     - Extend `ChapterRoutingMode` to `Literal["auto", "chapter_default", "primary", "rule"]`.

### 3.2 Settings Persistence, Validation, Authz, Provider Lifecycle & Endpoint Resolution
1. **Admin Save Persistence (`backend/app/providers/settings_service.py`):**
   - Validate `updated.chapter_actor_profile.provider_id` via `_require_system_provider(store, ..., "Chapter Novelization")` whenever `updated.chapter_actor_profile is not None`.
   - Explicitly assign `settings.chapter_actor_profile = updated.chapter_actor_profile` in `apply_settings()`, and also explicitly assign `settings.chapter_max_tokens = updated.chapter_max_tokens`, `settings.chapter_context_size = updated.chapter_context_size`, and `settings.chapter_temperature = updated.chapter_temperature` (fixing an existing gap where admin chapter defaults were omitted from `apply_settings()`).
2. **Provider Lifecycle (`backend/app/providers/references.py`, `seeder.py`, `frontend/src/components/providers/providerFormHelpers.ts`):**
   - Update `references.py` (`find_references`, `_user_override_rows`, `clear_user_overrides`) to include `app_settings.chapter_actor_profile` (`role="chapter_actor"`) and `chapter_actor_profile_json` in `user_model_settings` so deleting a referenced provider warns/clears cleanly without leaving dangling references.
   - Update `seeder.py` (`promote_single_user_overrides_to_system`) to also promote and clear `chapter_actor_profile` alongside `actor_profile` / `clerk_profile` / `model_routing`.
   - Update `describeProviderReference` in `providerFormHelpers.ts` to map `"chapter_actor"` to `"Chapter Novelization"`.
3. **User Profile Endpoints (`backend/app/routers/settings.py`):**
   - Redact `chapter_actor_profile.base_url` in `_redacted_for_user()` and via `_public_profile()` in `get_profile_models()`.
   - Update `_sanitize_user_profile(..., preserve_none_context: bool = False, require_provider: bool = False)`: when sanitizing `chapter_actor_profile`, pass `preserve_none_context=True` so `context_size=None` ("Inherit / Auto") is **not** overwritten with `DEFAULT_CLERK_CONTEXT_SIZE` (`8192`) or `12288`, while still stripping legacy `base_url`/`api_key` SSRF fields and enforcing `resolve_endpoint(..., role="chapter_actor")`.
   - In `update_profile_models()`:
     - Enforce the `403` `allow_user_model_overrides` / `allow_user_providers` guard when `payload.chapter_actor_profile is not None`.
     - In `is_single_user_passwordless_mode()`, force `payload.chapter_actor_profile = None` (matching `actor_profile`, `clerk_profile`, and `model_routing`).
     - Passing `chapter_actor_profile: null` clears the user's override (`chapter_actor_profile_json = NULL`), reverting to `default_chapter_actor_profile` (or Primary Actor if none).
   - Include `or (not single_user and user_override.chapter_actor_profile is not None)` in `has_override` in `get_profile_models()`.
4. **Graceful Resolution & Context Ceiling (`backend/app/dependencies.py` & `chapter_routes.py`):**
   - Add `chapter_actor_profile: ModelProfile | None = None` to `EffectiveModels`.
   - Resolve `chapter_actor_profile` in `resolve_effective_models()`:
     - If user override is present and allowed (`not single_user`), resolve via `resolve_endpoint(..., role="chapter_actor")`. On `ProviderUnavailableError` or missing `provider_id`, emit `EffectiveWarning(role="chapter_actor", code=...)` and fall back to the resolved system `settings.chapter_actor_profile` (or `None` if system default is unset/unavailable).
     - If system `settings.chapter_actor_profile` is configured and its provider fails `resolve_endpoint`, log a warning and return `None` (graceful fallback to Primary Actor rather than failing chapter estimation/generation).
   - Keep `resolve_chapter_profile(eff, *, actor_override=None, probed_context_size=None)` inside `backend/app/dependencies.py` **pure** (no `app.engine.*` imports, preserving `tach.toml` layering):
     - Context size precedence: `eff.chapter_context_size` → `probed_context_size` → `base.context_size` → `eff.actor.context_size`.
   - Inside `backend/app/routers/campaign_routes/chapter_routes.py` (which lives in `app.routers` and is already permitted to import `app.engine.phase2_context`), call `probed_ctx, _ = resolve_actor_context_ceiling(route_exec.actor_profile, provider_store=repo.providers)` when `eff.chapter_context_size is None` and pass `probed_context_size=probed_ctx` into `resolve_chapter_profile()`.

### 3.3 Chapter Routing Precedence & Resilience
1. **Precedence (`backend/app/engine/chapter_routing.py`, re-exported via `model_router.py`, and `chapter_routes.py`):**
   - Accept optional `chapter_default_actor: ModelProfile | None = None`.
   - Build `build_chapter_default_execution(chapter_default_actor, default_actor, default_clerk, *, source="chapter_default", reason=..., warning=...)` returning `ResolvedRouteExecution` with `decision.source = source`, `decision.actor_model = chapter_default_actor.model`, provider metadata from `chapter_default_actor.resolved`, and `clerk_profile = default_clerk`.
   - Resolution order in `resolve_chapter_routing_sync`:
     1. `routing_mode == "primary"` → always `default_actor` (`source="turn_override"`, `"Manual override to Primary model for chapter."`).
     2. `routing_mode == "chapter_default"` → `chapter_default_actor` if set and resolved (`source="turn_override"`), else `default_actor` with warning.
     3. `routing_mode == "rule"` → if `routing_config.enabled` and selected rule enabled, use that rule (`source="turn_override"`); otherwise fall back to `chapter_default_actor` (if configured, `source="chapter_default"`) or `default_actor` (`source="primary"`) with a warning.
     4. `routing_mode == "auto"`:
        - If `routing_config.enabled` and any rule is enabled:
          - Check turn-history inheritance (`chapter_inherited`), then deterministic `fast_trigger`.
          - If neither matches and LLM-scorable rules exist, return `classification_deferred = True` with the chapter baseline (`chapter_default_actor` if set, else `default_actor`).
        - Inside `chapter_routes.py` `event_stream()`, when `needs_llm_classify` runs the single-pass digest classifier: if `finalize_classification_or_sticky` selects a content rule, use that rule; if it falls through to no-match (`source == "primary"`), substitute `chapter_default_actor` (`source="chapter_default"`) while preserving `clf_warning`, `classification_scores`, and classifier metadata.
        - When `routing_config.enabled` is `False` (or no rules are enabled): use `chapter_default_actor` (`source="chapter_default"`) if set, else `default_actor` (`source="primary"`).
   - **Unavailable Chapter Model Warning:** If `eff.warnings` contains a `chapter_actor` warning (user's override provider became unavailable and fell back to system default or Primary), attach a concise non-blocking notice to `ChapterEstimateResponse.routing_decision.warning` and the chapter `routing` SSE event when fallback runs.
   - **Safety Fallback & Metadata:** Reactive `chapter_content_filter` fallback (`resolve_fallback_rule(..., prior_decision=route_exec.decision)`) checks `not profiles_match(fb_exec.actor_profile, route_exec.actor_profile)` (preventing useless same-model retry) and rescues a content-filtered Chapter Model Override once before prose streams. Clerk (`route_exec.clerk_profile`, defaulting to `eff.clerk`) continues handling `ChapterMetadataLLMOutput` unless an `actor_and_clerk` rule matched.

### 3.4 Frontend Settings & Per-Chapter UI
1. **Shared Control (`frontend/src/components/auth/ChapterModelOverrideControl.tsx`):**
   - Renders checkbox `Use dedicated Chapter Novelization model` (unchecked = Inherit Primary Prose Model) + `ModelPicker` (`role="chapter-actor"`, `modelKind="chat"`, respecting `systemOnly` and `disabled`), plus optional `FieldResetButton` slot.
2. **Admin Settings (`frontend/src/components/auth/AdminModelsTab.tsx`):**
   - Inside `Advanced Settings → Chapter Novelization Defaults`, mount `ChapterModelOverrideControl` (`systemOnly={true}`), defaulting to `appSettingsForm.actor_profile` when toggled on.
   - Disable form submit when custom chapter model is enabled with missing `provider_id` or empty `model`.
   - Update `formatAdvancedSettingsSummary()` to include the chapter model name when overridden.
3. **User Preferences (`frontend/src/components/auth/ProfileBehaviorCards.tsx`, `ProfilePreferencesTab.tsx`, `frontend/src/utils/profilePreferences.ts`):**
   - Inside `Preferences → Behavior → Chapter Novelization`:
     - When `!singleUserMode`, mount `ChapterModelOverrideControl` (`systemOnly={false}`, respecting `isLocked`) + `FieldResetButton` back to `default_chapter_actor_profile`.
     - When `singleUserMode`, show a brief read-only hint pointing to `Admin → Models → Advanced Settings` (consistent with `Actor`/`Clerk`/`Routing` in single-user mode).
   - Handle `"chapter_actor"` in `formatModelWarningRoleLabel()` (`profilePreferences.ts`).
   - Update `ProfileModelDraft`, `extractDraftFromProfileSettings`, `getBehaviorDefaultsFromSettings`, `buildUserModelSettingsPayload`, `serializeProfileModelPayload`, and `canAutoSaveProfileModels()` (pausing auto-save if custom chapter model is toggled on with incomplete `provider_id`/`model`) in `profilePreferences.ts`.
   - Do **not** add any footer or pseudo-rule to `ModelRoutingPanel.tsx`.
4. **Per-Chapter Controls (`ChapterCreateModal.tsx`, `ChapterSubpanels.tsx`, `StoryChaptersTab.tsx`, `StoryModal.tsx`, `CampaignModalsHost.tsx`, `chapterHelpers.ts`):**
   - Pass `chapterModelDefaults?: { chapterActorProfile: ModelProfile | null; primaryActorModel: string | null }` from `CampaignModalsHost.tsx` to `ChapterCreateModal` and `StoryModal` → `StoryChaptersTab` → `ChapterRegenPanel`.
   - Show the route badge & selector whenever `routingConfig?.enabled || Boolean(chapterActorProfile) || estimate?.classification_deferred || isNonPrimaryRoutingDecision(estimate?.routing_decision) || estimate?.routing_decision?.source === "chapter_default"`.
   - Shared pure helpers `parseChapterRouteSelection(value)` and `formatChapterRouteBadgeLabel(estimate, chapterActorProfile, primaryActorModel)` in `chapterHelpers.ts`:
     - When routing has enabled rules and `chapterActorProfile` is set: `Auto (Rules → Chapter Model)` (`"auto"`), `Chapter Model (<model>)` (`"chapter_default"`), `Primary Prose (<model>)` (`"primary"`), and `Rule: <name> (<model>)`.
     - When routing is disabled (or has 0 enabled rules) and `chapterActorProfile` is set: avoid redundant Auto+Chapter choices — offer `Chapter Model (<model>) — Default` (`"auto"`) and `Primary Prose (<model>)` (`"primary"`).
     - Fix badge labeling so `source === "chapter_default"` and `routing_mode === "chapter_default"` (`turn_override` with `chapterActorProfile`) display `Route: <model> (Chapter Model)` / `Route: <model> (Manual Override)` instead of falling back to `"Route: Primary Model"`.

---

## 4. Acceptance Criteria (Traceable to Tests)
1. **AC-1 (Per-Turn Snapshot Persistence & Offline/Disabled Guard):** Standalone and Phase 1 piggyback routing runs persist `RuleClassificationSnapshot` entries (ordered across all active LLM-scorable rules, defaulting omitted rules to `0.0`), `classifier_mode`, `classifier_model`, `classifier_latency_ms`, and `sticky_preemption_blocked_rule_name` in `turn_nodes.routing_json`; turns executed with routing disabled leave `classifier_mode=None` and `classification_scores=[]`.
2. **AC-2 (Reactive Fallback Snapshot Preservation):** Reactive hard-block fallback in Phase 3, Phase 4, and Chapter generation preserves the original `classification_scores`, `classifier_*`, and `sticky_preemption_blocked_rule_name` fields on the fallback `TurnRoutingDecision`; Chapter fallback avoids retrying identical models (`profiles_match`).
3. **AC-3 (`.zcc` Export/Import Privacy):** Exporting a campaign scrubs `classification_scores`, `classifier_mode`, `classifier_model`, `classifier_latency_ms`, and `sticky_preemption_blocked_rule_name` alongside `rule_id`/`warning`/`sticky_cooldown_remaining`; importing handles both legacy and new archives and scrubs any untrusted snapshot/cooldown fields.
4. **AC-4 (Context Health `Routing` Tab & `View Routing` Shortcut):** `ContextHealthModal` exposes the 5th `Routing` tab iff `routingConfig?.enabled || hasMeaningfulRoutingData(inspectedTurn?.routing)`; renders decision trace, classifier metadata, sticky preemption callouts, per-rule score bars, and distinct empty states; `Telemetry` shows a slim summary with a `View Routing` button; `TurnProseModelPill` offers `View Routing` opening `ContextHealthModal` directly on `"routing"`.
5. **AC-5 (Chapter Model Persistence, Authz & Provider Lifecycle):** `m0002_chapter_actor_profile` adds `chapter_actor_profile_json` idempotently; `apply_settings()` validates `chapter_actor_profile` as a system provider and persists `chapter_actor_profile`, `chapter_max_tokens`, `chapter_context_size`, and `chapter_temperature`; `PUT /api/profile/models` enforces `403` when overrides are disabled, strips legacy `base_url`, preserves `context_size=None`, clears overrides on `null` or single-user mode; `references.py` & `seeder.py` track/clear/promote `chapter_actor_profile`.
6. **AC-6 (Chapter Model Graceful Fallback & Context Ceiling):** Unavailable `chapter_actor_profile` providers emit `EffectiveWarning(role="chapter_actor")` and fall back cleanly (user → system → Primary) without breaking chapter estimation/generation; when `chapter_context_size` is `None`, `chapter_routes.py` resolves `resolve_actor_context_ceiling` so cloud/large-context chapter models do not clamp to `12288`.
7. **AC-7 (Chapter Routing Precedence & UI Controls):** In `Auto` mode, inherited/fast-triggered/classified situational routing rules take precedence over `chapter_actor_profile`; when no rule matches or routing is disabled, `chapter_actor_profile` (`source="chapter_default"`) runs; `ChapterCreateModal` and `ChapterRegenPanel` display accurate badges and non-redundant selector options; `AdminModelsTab` and `ProfileBehaviorCards` block incomplete chapter model selections before save/auto-save.

---

## 5. Planned Wiki & In-App Codex Updates
- **In-App Codex (`frontend/src/components/world/mechanics/mechanicsCatalog.ts`):** Update the Chapters & Model Routing sections to mention the Context Health `Routing` tab (`View Routing` shortcut) and optional Chapter Novelization Model Override + precedence, verified with `npm --prefix frontend run mechanics:check`.
- **Sibling Wiki (`../cybercantina-wiki`, deferred to merge step per AGENTS.md):**
  - `Providers-Models-and-Embeddings.md`
  - `Live-Inspector-Map-and-Timeline.md`
  - `Playing-Directing-and-Mechanics.md`
