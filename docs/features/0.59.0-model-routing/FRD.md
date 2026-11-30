---
feature: model-routing
target_version: 0.59.0
document_type: frd
status: completed
last_updated: 2026-11-30
---

# Feature Requirements Document — Situational Model Routing

## 1. Overview & Motivation

In long-running roleplay campaigns, players frequently want most turns handled by a primary flagship or preferred prose model while occasionally encountering scenes (mature/intimate beats, gritty violence/horror, morally dark dilemmas, or high-stakes tactical/climactic turns) where:

1. **Asymmetric Model Alignment Causes Friction:** Different LLM providers and models apply distinct safety/alignment guards depending on content type. Users currently spend significant Zone 1 system-prompt budget on brittle "jailbreak" or framing boilerplate, degrading instruction-following and prose quality during ordinary turns.
2. **Manual Switching Disrupts Immersion:** Switching Actor/Clerk models today requires leaving the campaign view for **Profile → Models** (and is unavailable unless `allow_user_model_overrides` / BYOP is enabled). Most players miss or avoid manual switching mid-scene.
3. **Zone 3 Verbatim Carryover Traps Naive Routing:** CyberCantina retains the last `working_memory_turns` (default `12`) verbatim in Zone 3. If a single turn is routed to a secondary model and produces sensitive prose, the immediately following turn still carries that prose in Zone 3, risking secondary refusals if routing snaps back immediately.

**Situational Model Routing** introduces an ordered, rule-driven router that automatically classifies incoming turns (using the existing Phase 1 Clerk call with zero extra round-trips by default, or an optional dedicated Classifier model) and routes matching turns—plus configurable sticky follow-ups and chapter novelizations—to designated secondary `ModelProfile`s.

### Scope & v1 Boundaries
- **General-Purpose Rule Engine + 4 Starter Templates:** Supports arbitrary user-authored situational rules and ships **4 curated opt-in starter templates** (*Mature / Intimate*, *Gritty Violence & Horror*, *Dark Themes / Moral Dilemmas*, *High-Stakes Climax / Strategy*) that users can add and customize in one click.
- **Included Surfaces (v1):**
  - Campaign gameplay turns across **Standard**, **Solo**, and **Narrator** (`describe`, `advance`, `complication`, `custom`) modes.
  - **Chapter Generation** (`POST /api/campaigns/{campaign_id}/chapters/estimate` and `POST /api/campaigns/{campaign_id}/chapters/{chapter_id}/generate/stream`).
- **Explicitly Out of Scope (v1):**
  - Neuromancer **GM Talk** (`gm_routes.py` / `gm_talk.py`).
  - Character & World **Creation Wizards** (`backend/app/wizards/`).
  - **In-App Game Mechanics Codex (`mechanicsCatalog.ts`):** Intentionally excluded because situational model routing is provider/model infrastructure rather than an in-world gameplay mechanic.

---

## 2. Core Data Model: Config (`backend/app/config.py`) & Leaf Schemas (`backend/app/schemas/routing.py`)

Because `backend/tach.toml` restricts `app.config` to `depends_on = ["app.providers"]` while `app.schemas` has `depends_on = ["app.config"]`, pure configuration models live in `backend/app/config.py` (alongside `ModelProfile`, `EmbeddingProfile`, and `MemoryTierConfig`) and are re-exported from `backend/app/schemas/routing.py`. `backend/app/schemas/routing.py` remains a strict leaf schema module with zero upward imports from `db`, `engine`, or `routers`.

### 2.1 Enums & Literals
- `RoutingScope = Literal["actor_only", "actor_and_clerk"]` (defined in `backend/app/config.py`, re-exported in `app.schemas.routing`)
- `NarrativeModeTrigger = Literal["describe", "advance", "complication", "custom"]` (defined in `backend/app/config.py`, re-exported in `app.schemas.routing`)
- `MAX_ROUTING_RULES: Final[int] = 16` (defined in `backend/app/config.py`, re-exported in `app.schemas.routing`)
- `RoutingMatchSource = Literal["primary", "fast_trigger", "classifier_phase1", "classifier_standalone", "sticky_cooldown", "reactive_fallback", "campaign_pinned", "turn_override", "chapter_inherited"]` (`backend/app/schemas/routing.py`)
- `CampaignRoutingMode = Literal["auto", "off", "pinned"]` (`backend/app/schemas/routing.py`)

### 2.2 Configuration Schemas (`backend/app/config.py`)
- **`ModelRoutingRule`**:
  - `id: str` — stable rule ID (e.g., `rule_<hex8>` or sanitized template slug).
  - `name: str` (`min_length=1, max_length=60`) — human-readable label shown in pills, telemetry, and pickers.
  - `enabled: bool = True`
  - `condition: str` (`max_length=600`) — natural-language rule description evaluated by the classifier.
  - `confidence_threshold: float = Field(default=0.7, ge=0.1, le=1.0)` — minimum classifier certainty required for this rule to match.
  - `fast_trigger_keywords: list[str]` (max 20 entries, max 64 chars each) — optional case-insensitive literal word-boundary phrases for deterministic pre-LLM matching (**never** arbitrary user regexes, guaranteeing linear ReDoS-safe evaluation).
  - `fast_trigger_narrative_modes: list[NarrativeModeTrigger]` — optional deterministic match when `req.narrative_mode` is in this list.
  - `actor_profile: ModelProfile` — target provider, model, sampling parameters, and `context_size` for Phase 4 (and Chapter novelization).
  - `scope: RoutingScope = "actor_only"` — `"actor_only"` swaps Phase 4 Actor only; `"actor_and_clerk"` swaps Phase 4 Actor **and** Phases 3 & 5 Clerk (and Phase 1 when using a pre-Phase-1 standalone classifier).
  - `clerk_profile: ModelProfile | None = None` — optional dedicated Clerk profile when `scope == "actor_and_clerk"`; when `None`, mirrors `actor_profile`'s provider/model/context_size with Clerk sampling defaults (`temperature=0.2, max_tokens=768`).
  - `cooldown_turns: int = Field(default=2, ge=0, le=12)` — number of subsequent non-matching turns to stay on this route before returning to Primary (`0` = stateless).
  - `prompt_addendum: str = Field(default="", max_length=600)` — optional concise directive injected into **Zone 4** (ephemeral turn context) when this rule is active so prose tone remains cohesive without mutating Zone 1's KV-cache prefix.
  - `strict_no_primary_fallback: bool = False` — when `True`, never silently fall back to the Primary model if this rule's target Actor or Clerk provider is unavailable or offline; abort cleanly with an actionable error instead.
- **`ModelRoutingConfig`**:
  - `enabled: bool = False`
  - `classifier_profile: ModelProfile | None = None` — when `None`, Standard/Solo turns piggyback on the Phase 1 Clerk (`eff_clerk`); when configured, runs a lightweight standalone classification call before Phase 1 across all turn modes.
  - `fallback_rule_id: str | None = None` — target rule used for reactive hard-block safety fallback (including when the classifier itself hits an explicit `content_filter` block).
  - `rules: list[ModelRoutingRule] = Field(default_factory=list, max_length=MAX_ROUTING_RULES)` — ordered priority list (index `0` = highest priority).

### 2.3 Classifier Output, Turn Decision & Dry-Run DTOs (`backend/app/schemas/routing.py`)
- **`RuleClassificationScore`**:
  - `rule_id: str`
  - `confidence: float = Field(ge=0.0, le=1.0)`
  - `reason: str = Field(default="", max_length=200)`
  - Explicit `ConfigDict(json_schema_extra={"required": ["rule_id", "confidence", "reason"]})`.
- **`RoutingClassificationLLMOutput`**:
  - `scores: list[RuleClassificationScore] = Field(default_factory=list)`
  - Explicit `ConfigDict(json_schema_extra={"required": ["scores"]})` so constrained local JSON decoders (Ollama/llama.cpp) always emit `scores`.
- **`TurnRoutingDecision`**:
  - `source: RoutingMatchSource = "primary"`
  - `rule_id: str | None = None`
  - `rule_name: str | None = None`
  - `scope: RoutingScope = "actor_only"`
  - `confidence: float | None = Field(default=None, ge=0.0, le=1.0)`
  - `reason: str = ""`
  - `sticky_cooldown_remaining: int = Field(default=0, ge=0)`
  - `fallback_triggered: bool = False`
  - `fallback_reason: str | None = None`
  - `warning: str | None = None`
  - `actor_model: str = ""`
  - `actor_provider_name: str | None = None`
  - `actor_provider_color: ProviderColor | None = None`
  - `clerk_swapped: bool = False`
- **`RoutingTestRequest` & `RoutingTestResponse`**:
  - Request: `user_message: str`, `recent_turns_excerpt: str = ""`, `narrative_mode: Literal["standard", "describe", "advance", "complication", "custom"] = "standard"`, `draft_config: ModelRoutingConfig | None = None` (if omitted, tests the caller's effective saved routing config).
  - Response: `winning_rule_id: str | None`, `winning_rule_name: str | None`, `source: RoutingMatchSource`, `scores: list[RuleClassificationScore]`, `latency_ms: int`, `classifier_model: str`, `warning: str | None = None`.

### 2.4 Curated Starter Templates (`STARTER_ROUTING_TEMPLATES`)
Define 4 opt-in starter templates in `backend/app/schemas/routing.py` (never auto-enabled; users add any template in one click and assign their chosen target provider/model):
1. **`mature_intimate` ("Mature / Intimate")**: Romantic, sensual, or explicit adult intimacy and consensual physical affection.
2. **`gritty_violence_horror` ("Gritty Violence & Horror")**: Graphic combat injuries, visceral horror, torture/gore tension, or brutal survival scenes.
3. **`dark_themes_moral_dilemmas` ("Dark Themes / Moral Dilemmas")**: Psychological darkness, coercion, criminal underworld dealings, trauma, or morally grey antagonism.
4. **`high_stakes_climax` ("High-Stakes Climax / Strategy")**: Climactic boss confrontations, multi-party tactical standoffs, intricate political intrigue, or pivotal narrative turning points (suited to routing *up* to a stronger reasoning/prose model).

---

## 3. Persistence, Settings Hierarchy & Security Boundaries

### 3.1 System Admin Defaults & User Overrides
- **System Config (`backend/app/config.py`)**: Add `model_routing: ModelRoutingConfig = Field(default_factory=ModelRoutingConfig)` to `AppSettings`.
- **Admin Validation & Persistence (`backend/app/providers/settings_service.py`)**:
  - In `apply_settings()`, validate `updated.model_routing.classifier_profile` (when set) and every rule's `actor_profile` and optional `clerk_profile` via `_require_system_provider(store, profile.provider_id, role)`.
  - Explicitly assign `settings.model_routing = updated.model_routing` inside `apply_settings()` so admin saves persist routing changes atomically alongside `actor_profile` / `clerk_profile`.
- **Redaction, Guardrails & SSRF Hygiene (`backend/app/routers/settings.py`)**:
  - Update `_redacted_for_user(source)` so `base_url` is cleared on `public.model_routing.classifier_profile` and every rule's `actor_profile` / `clerk_profile`.
  - Update `update_profile_models` (`PUT /api/profile/models`) so the `403` `allow_user_model_overrides` / `allow_user_providers` check triggers when `payload.model_routing is not None` (matching `actor_profile` / `clerk_profile`).
  - Add `_sanitize_user_routing_config(config, user)` applying `_sanitize_user_profile` (overwriting legacy `base_url`/`api_key` and enforcing `resolve_endpoint` visibility) to `classifier_profile` and every rule's `actor_profile` / `clerk_profile` in **both** `PUT /api/profile/models` and `POST /api/routing/test` (`draft_config` for non-admin callers, and validating provider visibility for admins too), closing direct-URL SSRF.
  - Update `get_profile_models` (`GET /api/profile/models`) to include `or user_override.model_routing is not None` in `has_override` and apply `_public_profile` redaction via `_public_routing_config()` across `effective_model_routing`, `user_model_routing`, and `default_model_routing`.
- **Database User Settings (`backend/app/db/schema.sql`, `schema_init.py`, `auth_users.py`)**:
  - Add `model_routing_json TEXT NULL` to `user_model_settings` (with idempotent `ALTER TABLE user_model_settings ADD COLUMN model_routing_json TEXT NULL` migration in `schema_init.py`).
  - Expose `model_routing: ModelRoutingConfig | None = None` on `UserModelSettingsPayload`, plus `effective_model_routing`, `user_model_routing`, and `default_model_routing` on `ProfileModelSettingsResponse` (`backend/app/schemas/auth.py`).
- **Endpoint Resolution (`backend/app/dependencies.py`)**:
  - Extend `EffectiveModels` with `model_routing: ModelRoutingConfig`.
  - Extend `EffectiveWarning.role` (`backend/app/schemas/auth.py`) to `Literal["actor", "clerk", "routing_classifier", "routing_actor", "routing_clerk"]` (with optional `detail: str | None = None` / rule context) so unavailable providers in user routing overrides surface explicit warnings rather than silently failing or leaking cross-tenant providers.
  - Respect `settings.allow_user_model_overrides` / `settings.allow_user_providers` and `resolve_endpoint(..., user_id=..., role=...)` on every nested `ModelProfile` inside `model_routing`.

### 3.2 Campaign-Level Controls (`CampaignWorldSettings`)
- Add to `CampaignWorldSettings` (`backend/app/schemas/turn.py` and `frontend/src/types/turn.ts`):
  - `routing_mode: CampaignRoutingMode = "auto"` (`"auto"` | `"off"` | `"pinned"`)
  - `pinned_routing_rule_id: str | None = None`
- Extend `CampaignWorldSettingsPatchRequest` (`backend/app/routers/campaign_routes/schemas_and_gate.py`) with `routing_mode: CampaignRoutingMode | None = None` and `pinned_routing_rule_id: str | None = None`, and merge them in `update_campaign_world_settings` (`backend/app/routers/campaign_routes/crud_and_state.py`), explicitly clearing `pinned_routing_rule_id = None` whenever `routing_mode` transitions to `"auto"` or `"off"`.

### 3.3 Branch-Safe Turn Persistence & `.zcc` Portability
- **`turn_nodes` Table (`backend/app/db/schema.sql`, `schema_init.py`, `turns.py`)**:
  - Add `routing_json TEXT NULL` to `turn_nodes` and `routing: TurnRoutingDecision | None = None` to `TurnNodeRecord`.
  - Storing sticky state (`rule_id`, `sticky_cooldown_remaining`) on each `turn_node` guarantees swipes, timeline branches, and checkouts naturally restore the exact routing state of `parent_turn` without cross-branch bleed.
- **`.zcc` Import/Export (`backend/app/services/zcc_campaign_io.py`)**:
  - Update the explicit `INSERT INTO turn_nodes (...)` column list (`zcc_campaign_io.py`) to include `routing_json`.
  - On export, preserve non-sensitive routing summary metadata (`source`, `rule_name`, `actor_model`, `scope`, `fallback_triggered`) while stripping any private provider references.
  - On import, reset `sticky_cooldown_remaining = 0` so an imported turn's `rule_id` from another user's installation never triggers unexpected sticky carryover or strict-routing errors on the next turn.

---

## 4. Classifier Execution, Priority, Stickiness & Pipeline Integration

### 4.1 Resolution Order (Resolved Before Phase 2)
Routing **must** resolve before Phase 2 context assembly so `resolve_actor_context_ceiling()` and 4-Zone token trimming (`zone2_budget_share_pct`, `recall_budget_prose_tokens`) size prompts for the actual routed Actor's context window.

Given `parent_turn`, `req: TurnSubmitRequest`, `campaign.world_settings`, and `eff_models.model_routing`:

1. **Explicit Per-Turn Override (`TurnSubmitRequest`):**
   - `route_override_rule_id == "primary"` → force Primary (`source="turn_override"`), `sticky_cooldown_remaining=0`.
   - `route_override_rule_id == "<rule_id>"` → force matching enabled rule (`source="turn_override"`), `sticky_cooldown_remaining=rule.cooldown_turns`.
2. **Campaign-Level Mode (`campaign.world_settings`):**
   - `routing_mode == "off"` → force Primary (`source="primary"`).
   - `routing_mode == "pinned"` → use `pinned_routing_rule_id` if present and enabled (`source="campaign_pinned"`, `sticky_cooldown_remaining=0`); otherwise warn and fall back to `"auto"` or Primary per strictness.
3. **Router Disabled / No Enabled Rules:**
   - Use Primary (`source="primary"`).
4. **Deterministic Fast-Triggers (Priority Order):**
   - Scan enabled rules in list order:
     - Check `req.narrative_mode in rule.fast_trigger_narrative_modes`.
     - Check `rule.fast_trigger_keywords` using case-insensitive word-boundary literal matching (`re.escape` bounded keywords, no user-supplied regexes).
   - First matching rule wins (`source="fast_trigger"`, `confidence=1.0`, `sticky_cooldown_remaining=rule.cooldown_turns`).
5. **LLM Classifier (When No Fast-Trigger Matched and LLM Rules Exist):**
   - Classifier input includes: current `effective_user_message`, active location name + active `parent_turn.world_snapshot.scene_flags`, and a compact bounded excerpt of the last 2–3 turns on `branch_turns`.
   - **Mode A — Piggyback on Phase 1 (`classifier_profile is None`, Standard/Solo turns):**
     - Leave base `PreTurnLLMOutput` (`backend/app/schemas/turn.py`) unchanged for non-routed turns so `PreTurnLLMOutput.model_json_schema()` stays untouched.
     - Define a subclass `PreTurnWithRoutingLLMOutput(PreTurnLLMOutput)` adding `routing_scores: list[RuleClassificationScore] = Field(default_factory=list)` (and including `"routing_scores"` in `required`).
     - **Zero-overhead guarantee:** When `model_routing.enabled` is `False` or no enabled rules need LLM scoring, `run_phase1_pre_analysis` passes `PreTurnLLMOutput` and omits routing instructions—zero extra tokens and zero extra calls.
     - Add `recent_turns_excerpt: str = ""` and `scene_flags: Sequence[str] = ()` to `run_phase1_pre_analysis` (`backend/app/engine/phase1_pre.py`), populated in `turn_streaming.py` from `branch_turns` and `parent_turn.world_snapshot.scene_flags`. When active, `run_phase1_pre_analysis` passes `PreTurnWithRoutingLLMOutput` to `complete_structured` and returns `routing_scores` in the same single call (`source="classifier_phase1"`).
   - **Mode B — Dedicated Classifier Profile (`classifier_profile is not None`) or Narrator Mode:**
     - Runs a dedicated lightweight structured call (`RoutingClassificationLLMOutput` with `required=["scores"]`) **before Phase 1** (or before Phase 2 in Narrator mode) using `classifier_profile` (or `eff_clerk` in Narrator mode when `classifier_profile is None`) (`source="classifier_standalone"`).
     - Recorded in `TurnTelemetry` under the closed 4-phase schema using `phase="phase1_pre"` with sub-call label `"Routing Classifier"` (preserving `TelemetryPhaseKey` / `ALL_TELEMETRY_PHASES` and `"Inspect all 4 phases"` UI).
   - **Priority Tie-Breaking:**
     - Evaluate enabled rules in priority order (`0 .. N-1`). The **first** rule whose score satisfies `score.confidence >= rule.confidence_threshold` wins.
6. **Sticky Cooldown Carryover (When Classifier Does Not Match Any Rule):**
   - Inspect `parent_turn.routing`:
     - Carryover is **cleared immediately** if any of the following hold:
       - `req.release_sticky_route` is `True`
       - `parent_turn.routing` is `None` or `parent_turn.routing.sticky_cooldown_remaining <= 0`
       - The active location changed on this turn (`active_location.id != parent_turn.world_snapshot.active_location_id`)
       - The referenced `rule_id` no longer exists or is disabled
     - Otherwise, continue using that rule with `source="sticky_cooldown"` and `sticky_cooldown_remaining = parent_turn.routing.sticky_cooldown_remaining - 1`.
   - **Higher-priority preemption:** If a higher-priority rule matches on step 4 or 5 while a lower-priority rule had remaining cooldown, the higher-priority rule immediately takes over with its own `cooldown_turns`.

### 4.2 Pipeline Scope & Prompt Addendum
- **`scope == "actor_only"`:** Replaces `eff_actor` for Phase 2 context sizing and Phase 4 streaming prose. If `eff_models.clerk_mirrors_actor` is `True`, settings UI displays a helpful tip recommending `actor_and_clerk` so Phases 3 & 5 do not remain on a strict Primary model.
- **`scope == "actor_and_clerk"`:** Replaces `eff_actor` AND replaces `eff_clerk` for Phase 3 (`run_phase3_multi_cognition`), Phase 5 (`run_phase5_post_turn_clerk`), and `retry_turn_phase5` (using `rule.clerk_profile` if set, otherwise `rule.actor_profile` with Clerk sampling defaults `temperature=0.2, max_tokens=768`). When using a dedicated pre-Phase-1 standalone classifier and `scope == "actor_and_clerk"`, Phase 1 itself also uses the routed Clerk.
- **`retry_turn_phase5` Deleted/Disabled Rule Handling:** When `retry_turn_phase5` runs on a turn with `routing.clerk_swapped == True`, resolve `target_turn.routing.rule_id` against current `eff.model_routing`. If the rule was deleted or disabled, log a sanitized warning and fall back to `eff.clerk`.
- **`prompt_addendum`:** When non-empty on the winning rule, injected into **Zone 4** (`zone4_ephemeral.py`) for the active turn only—keeping Zone 1 static and preserving Primary KV-cache prefixes.

### 4.3 Reactive Hard-Block Fallback & Failure Policy
- **Typed Exceptions & `LLMClient` Support:**
  - Define `ContentFilterBlockedError(RuntimeError)` in `backend/app/engine/llm_client.py` and `StrictRoutingUnavailableError(RuntimeError)` in `backend/app/engine/model_router.py`.
  - Update `LLMClient.stream_chat` and `LLMClient.complete_structured` (across OpenAI-compat, native Ollama, and browser relay drivers) to immediately raise `ContentFilterBlockedError`—breaking out of the 4-attempt retry loop and reading response bodies before raising—on explicit provider safety HTTP blocks (`400`/`403` moderation/policy rejections) or zero-token `finish_reason == "content_filter"` completions.
  - Explicitly re-raise `ContentFilterBlockedError` and `StrictRoutingUnavailableError` **before** any `if settings.allow_offline_fallback:` catch-all in `phase1_pre.py`, `phase4_prose.py`, and `chapter_routes.py` so offline simulation never silently masks a safety block or strict routing abort.
  - **Does NOT** match soft in-text prose refusals via phrase regexes (avoids false positives on in-character dialogue); soft refusals are handled by one-click **Retry with…** in chat.
- **Bounded Automatic Retry (Max 1 Retry):**
  - If `model_routing.fallback_rule_id` points to an enabled rule:
    - **Classifier hard block:** If Phase 1 or standalone classifier raises `ContentFilterBlockedError`, immediately route to `fallback_rule_id` (`source="reactive_fallback"`, `fallback_triggered=True`).
    - **Phase 4 Actor hard block:** Before any non-empty prose delta has been emitted to the SSE stream, retry Phase 4 **once** on `fallback_rule_id` (re-computing Phase 2 `assemble_four_zone_messages` if the fallback model has a smaller context ceiling), emit an updated `routing_decision` SSE event, and swap Phase 5 Clerk if the fallback rule uses `actor_and_clerk`. Phase 4 reactive fallback **never re-runs Phase 3** (since `cognition_complete` has already been emitted prior to `stream_chat`).
- **Unavailable / Timeout Policy:**
  - Classifier non-safety error/timeout → fail-open to Primary with `TurnRoutingDecision.warning` populated.
  - Matched rule's target provider unavailable (`ProviderUnavailableError`, relay offline, connection failure) — applying identically to **both** `rule.actor_profile` AND (when `scope == "actor_and_clerk"`) `rule.clerk_profile`:
    - `strict_no_primary_fallback == False` (default) → fail-open to Primary with a visible warning.
    - `strict_no_primary_fallback == True` → raise `StrictRoutingUnavailableError` naming the rule and safe unavailability reason, surfaced explicitly in `_sse_generator()` (`event: error` with safe detail) and `submit_campaign_turn_sync` (`HTTP 503`), never sending matched content to Primary.

---

## 5. Chapter Generation Integration

Extend `ChapterEstimateRequest`, `ChapterEstimateResponse`, and `ChapterGenerateRequest` (`backend/app/schemas/chapter.py`) with:
- Request fields: `routing_mode: Literal["auto", "primary", "rule"] = "auto"`, `routing_rule_id: str | None = None`.
- Response / SSE metadata: `routing_decision: TurnRoutingDecision | None = None` and (on `ChapterEstimateResponse`) `classification_deferred: bool = False`.

### Resolution & Execution Rules:
1. **`POST /api/campaigns/{campaign_id}/chapters/estimate` (Strictly Synchronous & Zero-LLM-Call):**
   - Resolves `"primary"`, `"rule"`, or `"auto"` via **turn-history inheritance** (highest-priority enabled rule matched on any turn in `turn_slice`) + deterministic fast-triggers only.
   - If `routing_mode == "auto"` and no turn in `turn_slice` matched a rule while LLM routing rules are enabled, sets `classification_deferred = True` without calling an LLM—keeping modal edits instant and relay-independent.
2. **`POST /api/campaigns/{campaign_id}/chapters/{chapter_id}/generate/stream`:**
   - Resolves routing (including any unrouted-span single-pass LLM classifier check) **inside `event_stream()`** *after* binding `relay_user_context` and `relay_tab_context` so browser-backed providers (`browser_ollama`, `webgpu`) work cleanly.
   - Applies `resolve_chapter_profile` (`chapter_max_tokens`, `chapter_context_size`, `chapter_temperature`) on top of the selected Actor profile.
   - When the routed rule has `scope == "actor_and_clerk"`, also swaps `clerk_profile` passed to `stream_chapter_novelization` for `ChapterMetadataLLMOutput`.
   - Supports pre-stream reactive hard-block fallback (`ContentFilterBlockedError` → max 1 retry on `fallback_rule_id` before any `token` SSE event is emitted), re-raises `ContentFilterBlockedError` / `StrictRoutingUnavailableError` before `if settings.allow_offline_fallback:`, and persists the **effective post-fallback** `prose_model_name` on chapter completion.

---

## 6. API Endpoints & SSE Events

- **`POST /api/routing/test`** (`backend/app/routers/settings.py`):
  - `async def` authenticated endpoint allowing Admins (testing system drafts) or authorized Users (testing their own effective/draft config, subject to `allow_user_model_overrides` / `allow_user_providers`) to run `RoutingTestRequest` and receive `RoutingTestResponse`.
  - Runs `_sanitize_user_routing_config` on `draft_config` (preventing direct-URL SSRF) and validates provider visibility via `resolve_endpoint`.
  - Binds `relay_user_context` and `relay_tab_context` (with `frontend/src/api/client.ts` `buildAuthHeaders` already sending `X-Cantina-Tab-Id`) and maps `RelayUnavailableError` / `RelayRemoteError` cleanly so browser-backed classifiers/rules can be tested live.
- **`TurnSubmitRequest` (`backend/app/schemas/turn.py`):**
  - Add `route_override_rule_id: str | None = None` (`"primary"` or a rule ID) and `release_sticky_route: bool = False`.
- **SSE Events (`/api/campaigns/{campaign_id}/turns/stream`):**
  - Emit `routing_decision` event (payload: `TurnRoutingDecision`) once routing resolves before Phase 2, and re-emit if reactive hard-block fallback switches routes prior to prose streaming.

---

## 7. Frontend UX & Controls

### 7.1 Settings UI (`AdminModelsTab.tsx`, `ProfilePreferencesTab.tsx`, `profilePreferences.ts`)
Add a reusable **Situational Model Routing** panel (`ModelRoutingPanel.tsx` + `RoutingRuleEditorModal.tsx`), wired through `frontend/src/utils/profilePreferences.ts` (`ProfileModelDraft`, `buildUserModelSettingsPayload`, dirty-check signature) and `frontend/src/types/auth.ts` (`EffectiveWarning.role` + warning labels in `ProfilePreferencesTab.tsx`):
- Master enable toggle, optional **Dedicated Classifier** model/provider picker (`"Use Phase 1 Clerk (0 extra calls)"` default vs. custom profile), and **Reactive Hard-Block Fallback Rule** selector.
- **Ordered Rule List:** Move Up / Move Down priority controls, enable toggle, rule summary (model pill, scope badge, threshold, cooldown).
- **Add Starter Template** dropdown/buttons (the 4 curated templates) + **+ Custom Rule** button.
- **Rule Editor:** Name, natural-language Condition prompt, Confidence Threshold slider (`0.1–1.0`, default `0.7`), `TagChipsInput` for optional fast-trigger keywords, optional Narrative Mode triggers, target Actor provider/model/sampling/context picker, Scope (`Actor only` vs `Actor + Clerk`) with optional Clerk profile + smart tip when `clerk_mirrors_actor` is active, Cooldown turns (`0–12`, default `2`), optional Zone 4 Prompt Addendum, and `Strict (never fall back to Primary)` toggle.
- **Live "Test Rules" Sandbox:** Textarea for sample player message + optional recent-turn context + narrative mode selector → **Run Test** button calling `POST /api/routing/test` → displays per-rule confidence bars, threshold pass/fail, winning rule, match source, and latency in ms.

### 7.2 In-Chat & Chapter Controls (`App.tsx`, `ChatStage.tsx`, `useCampaignTurnActions.ts`)
`App.tsx` passes `effectiveModelRouting` from loaded profile model settings down into `ChatStage.tsx` and story/chapter modals, while `useCampaignTurnActions.ts` tracks `routing_decision` SSE updates on `LiveStreamState` and forwards `route_override_rule_id` / `release_sticky_route`:
- **`TurnProseModelPill.tsx`:** Show subtle routed tag/indicator when `turn.routing` is non-primary (or fallback warning icon if a fail-open warning occurred), and add a **Routing** section in its popover (rule name, source, confidence %, brief reason, sticky turns left, Clerk swapped badge, fallback/warning note).
- **`ContextHealthModal.tsx`:** Display routing decision details and any `"Routing Classifier"` sub-call telemetry under Phase 1.
- **`ChatComposer.tsx`:**
  - Dismissible sticky status pill above the composer when `activeLeaf.routing?.sticky_cooldown_remaining > 0`: `Routed: <Rule Name> · N turns left · [Return to Primary]` (clicking sets `release_sticky_route` / `route_override_rule_id="primary"` for the next turn).
  - Compact **Route** selector in the composer toolbar (`Auto` / `Off` / `Pin: <Rule>` persisted on campaign `world_settings`, plus a one-shot next-turn override option).
- **`TurnCard.tsx`:** Preserve existing `onSwipeRegenerate: (turn: TurnNodeRecord) => void` signature unchanged for backwards compatibility across existing tests, and add an optional `onRetryWithRoute?: (turn: TurnNodeRecord, ruleId: string) => void` prop powering a **Retry with…** submenu (Primary or any enabled routing rule).
- **`ChapterCreateModal.tsx` & `StoryChaptersTab.tsx`:** Show inherited/detected route preview badge on estimate (noting deferred auto-detection when `classification_deferred` is `True` on unrouted spans) and a compact route override selector (`Auto (Inherit/Detect)` / `Primary` / specific rule).
