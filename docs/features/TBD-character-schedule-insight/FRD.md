---
feature: character-schedule-insight
target_version: TBD
document_type: frd
status: draft
last_updated: 2026-12-07
---

# Feature Requirements Document (FRD)
## Character Schedule Insight (Two-Tier Cognition & Prose Awareness)

**Status:** Draft (`TBD`, updated after pre-implementation adversarial audit)  
**Builds On:** [Off-Screen Movement & Routines Epic](../../epics/offscreen-movement-and-routines.md) (`v0.64.0`–`v0.68.0`), [Off-Screen Schedule Refinement](../0.86.0-offscreen-schedule-refinement/FRD.md) (`v0.86.0`), & [Character & Party Appointments](../0.91.0-character-appointments/FRD.md) (`v0.91.0`)

---

## 1. Problem Statement

Today, CyberCantina characters only see schedule cues inside a narrow **30-minute urgency window** (`UPCOMING_ROUTINE_WINDOW_MINUTES = 30` in `backend/app/engine/movement/routing.py`) via `_format_routine_schedule_cue_line` (`backend/app/engine/parties/cognition_prompts.py`) and `<schedule_pressure>` (`backend/app/engine/parties/zone4_prompts.py`).

Outside that 30-minute window—or whenever a character is already at their current routine stop (`is_at_target_room=True`), traveling along a manual Route (`route_stops`), or paused inside the player's party (`paused_in_player_party`)—the LLM receives **zero information** about their schedule or plans. This creates two concrete simulation-vs-narrative breaks:
1. **Hallucinated plans:** When asked *"What are you up to later?"*, *"Where can I find you tomorrow morning?"*, or *"What do you normally do on Fridays?"*, characters invent schedules that contradict `MovementPlan`.
2. **Double-booking with Appointments (`v0.91.0`):** An NPC asked at 14:00 to *"meet at the Docks at 20:00"* has no idea they already have a 20:00 appointment or routine shift, leading them to agree to conflicting plans.

Conversely, naively dumping full `MovementPlan` timetables into both Phase 3 Cognition and shared Zone 4 Prose on every turn would introduce prompt bloat, "schedule brain" timetable recitation in unrelated dramatic scenes, urgency conflation, cross-NPC metagaming, and secret-location leaks.

---

## 2. Goals & Non-Goals

### Goals
1. **Full 3-Layer `MovementPlan` Coverage:** Surface grounded awareness across **active manual Routes** (`route_stops`, including patrol loops), **one-time dated Appointments** (`appointments`), and **recurring Routines** (`routine_entries`, including the character's **current** active routine slot when already at their stop), alongside **blocked** (`status == "blocked"`) and **paused** (`paused_in_player_party` / `paused_in_npc_party`) states.
2. **Two-Tier Progressive Disclosure:**
   - **Tier 1 (Always-On Passive Horizon — Phase 3 Cognition ONLY):** Ultra-compact 1–2 line background horizon (~25–45 tokens) injected only when the character or their active NPC party actually has an applicable `MovementPlan` (0 tokens when no plan exists).
   - **Tier 2 (Expanded Bounded Snapshot — Phase 3 Cognition & Zone 4 Prose):** Bounded itinerary snapshot (capped ~8–10 lines per character) triggered only when schedules/plans are relevant to the turn.
3. **Smart Hybrid Triggering (Zero Extra LLM Calls):** Piggyback `touches_schedule: bool` onto existing Phase 1 (`PreTurnLLMOutput`) with a linear deterministic heuristic fallback for offline/skipped Phase 1, auto-trigger on `party_action.kind == "invite"`, and bridge from Phase 3 Cognition to Zone 4 whenever a character's Cognition decides to reference their schedule or plans.
4. **Shared Zone 4 Scoping & Epistemic Privacy:** In shared Zone 4 Prose, inject Tier 2 strictly for **relevant characters** (invited targets, addressed/active characters when `touches_schedule=True`, or characters whose Cognition references their schedule)—never idle bystanders—with explicit instructions to honor Cognition's choice to share, summarize naturally, deflect, or lie.
5. **Strict Spoiler Safety (`non_secret_reachable_location_ids`):** Unconditionally redact destinations outside `non_secret_reachable_location_ids` (even when `unlock_lore=True`, matching existing turn-context cue masking) to time + **`private/undisclosed business`**, stripping secret room names and labels while letting the character know they are booked at that hour.
6. **Party & Companion Semantics:** Preserve Epic invariant #1 (zero `"party"` language for solo NPCs), show paused personal schedules for player-party companions (`Paused while traveling with <Player>`), and surface active Group schedules (plus paused personal schedules in Tier 2) for NPC-party members.

### Non-Goals
- Adding a per-campaign settings toggle or database migration (this is always-on core engine behavior).
- Injecting schedule insight on Narrator (`__narrator__`) or Solo (`__solo__`) turns.
- Mutating `routine_entries` or `route_stops` autonomously from dialogue (only opt-in `auto_extract_appointments` mutates appointments).
- Unmasking unrevealed secret map nodes (`is_secret=True` behind unrevealed edges) inside actor/cognition LLM prompts, even in GM Mode.

---

## 3. Functional Requirements

### FR-1: Dedicated `schedule_insight.py` Module & 3-Layer `MovementPlan` Coverage

Create **`backend/app/engine/parties/schedule_insight.py`** (`<= 450 LOC`, every Python function `<= 150 LOC`) inside `app.engine.parties` so `cognition_prompts.py` (`626 LOC`) and `zone4_prompts.py` (`436 LOC`) stay well below the `800 LOC` CI budget.

- **`tach.toml` & Intra-Package DAG Compliance:** `app.engine.parties` depends strictly on `["app.engine.movement", "app.schemas"]`. Do **not** import `app.engine.world_clock`, `app.engine.mentions`, or `app.engine.phase1_pre`. Parse timestamps using `parse_routine_world_timestamp` (`app.engine.movement`) or `parse_canonical_world_timestamp` (`app.schemas.party`) and Python stdlib `datetime`/`timedelta`. Keep intra-package imports strictly acyclic (`lifecycle.py` ← `schedule_insight.py` ← `cognition_prompts.py` & `zone4_prompts.py`), leaving `backend/app/engine/movement/` untouched.
- **Clock Fallback Threading (`cognition/runner.py`):** In `backend/app/engine/cognition/runner.py:510`, pass `world_timestamp=eff_world_time or None` (rather than raw `world_timestamp`, which drops the `world.global_rules.starting_timestamp` fallback computed at lines 378–382 for callers such as `generate_clerk_cognition`).
- **3-Layer Schedule Extraction & Edge States:**
  1. **Active Manual Route (`plan.route_stops`):**
     - If `plan.route_stops` is non-empty and not completed (`plan.status != "arrived"` and (`plan.loop` or `0 <= plan.target_index < len(plan.route_stops)`)): read remaining stops starting from `max(0, plan.target_index)` (wrapping only to note `patrol loop` when `plan.loop=True`).
     - Non-looping routes with `plan.status == "arrived"` or `plan.target_index >= len(plan.route_stops)` render **no** phantom pending route stops.
     - Works uniformly on both canonical (`YYYY-MM-DD HH:MM`) and custom non-Gregorian world clocks (`parse_routine_world_timestamp is None`).
     - Handle `plan.in_transit == True` defensively without crashing (surface active destination / transit status cleanly if ever passed a snapshot with `in_transit=True`).
  2. **One-Time Dated Appointments (`plan.appointments`):**
     - When the world clock is parseable (`now_dt is not None`):
       - **Active lingering appointment:** If `appt.arrived_at` is set and `now_dt < completion_dt` (`max(sched_dt, arrived_dt) + linger_minutes`), surface it as the currently active appointment (`Currently at appointment: ... until HH:MM`, or `private/undisclosed business` if secret).
       - **Stale/expired appointments:** Skip any unreached appointment (`appt.arrived_at is None`) whose `miss_dt = sched_dt + timedelta(minutes=appt.grace_minutes)` has already passed (`now_dt > miss_dt`), and skip completed appointments (`appt.arrived_at` set and `now_dt >= completion_dt`).
       - **Overdue unreached appointments:** If `appt.arrived_at is None` and `sched_dt < now_dt <= miss_dt`, render with `(overdue)` status tag.
       - **Upcoming appointments:** Format chronologically with relative date labels (`Today HH:MM`, `Tomorrow HH:MM`, or `YYYY-MM-DD (Weekday) HH:MM`), optional `label`, and destination name.
  3. **Recurring Daily/Weekly Routine (`plan.routine_entries`):**
     - When the world clock is parseable (`now_dt is not None`):
       - **Current Routine Slot:** Implement a pure stdlib lookup inside `schedule_insight.py` (using `parse_routine_hhmm` and `now_dt` across a 7-day lookback—never importing private helpers from `app.engine.movement.routines`) to find the most recent matching occurrence at or before `now_dt`. When the unit is currently at that entry's `location_id` (and not `in_transit`), surface it as the unit's current routine activity (e.g., `09:00 Morning Shift at Market Square`), so the character knows *why they are here right now*.
       - **Today's Remaining Stops:** Entries matching `now_dt.weekday()` whose `HH:MM` is strictly after `now_dt` (with `days_of_week=None` treated as every day).
       - **Condensed Weekly Pattern (Tier 2 only):** Group entries across non-today weekdays (or entries restricted to specific `days_of_week`) by shared weekday sets (`Daily`, `Mon–Fri`, `Sat–Sun`, or `Mon/Wed/Fri`) so multi-day patterns stay concise.
  4. **Runtime States:**
     - **Blocked (`plan.status == "blocked"`):** Surface a spoiler-safe blocked tag (masking `plan.status_reason` to `"Route currently blocked"` whenever any stop is hidden/unreachable or `"Target location '"` appears in `status_reason`).
     - **Paused in Party:** Explicitly tag `paused_in_player_party` (`Paused while traveling with <Player>`) and `paused_in_npc_party` (`Paused while traveling with group`).

---

### FR-2: Two-Tier Progressive Disclosure & Hard Content Bounds

#### FR-2.1 Strict Separation from Urgency Blocks
- Passive schedule insight MUST use dedicated XML tags—**`<schedule_awareness>`** in Phase 3 Cognition and **`<character_schedule_context>`** in Zone 4 Prose—and remain strictly separate from `<routine_schedule>`, `<schedule_pressure>`, and `<excused_departure>`.
- Passive schedule insight NEVER unlocks `travel_intent = "excuse_self"` and NEVER alters `is_unit_eligible_for_excused_departure`.

#### FR-2.2 Tier 1: Always-On Passive Horizon (Phase 3 Cognition ONLY)
- Rendered inside `render_cognition_party_context` ONLY when the character (or their co-located NPC party) has an applicable non-empty `MovementPlan` (`route_stops` active, `appointments` valid/upcoming/active, or `routine_entries` on a parseable clock). Emits **0 tokens** when no applicable plan exists.
- Ultra-compact **1–2 lines** (~25–45 tokens):
  - **Line 1 (Current / Active):** Active Route destination (`+N more stops` / `patrol loop`), OR active lingering Appointment, OR current Routine stop if at that room (e.g., `Currently: Morning Shift at Market Square (09:00)`), plus `[Paused while traveling with <Player>]` / `[Blocked]` tag when applicable.
  - **Line 2 (Next Horizon):** Next 1–2 upcoming items (earliest upcoming/overdue appointment and/or next routine stop today, or next scheduled occurrence if none remain today).
- Appends a 1-line passive framing note: background awareness only; do not bring up timetables unless relevant to the scene.

#### FR-2.3 Tier 2: Expanded Bounded Snapshot (Phase 3 Cognition & Zone 4 Prose)
- Bounded to **~8–10 lines max per character** regardless of plan size (up to 64 route stops, 24 appointments, 48 routine entries):
  - **Active Route:** Up to **4** upcoming stops from `target_index` + `(+N more stops)` overflow indicator, noting `patrol loop` if `loop=True`.
  - **Upcoming Appointments:** Up to **4** chronological valid entries + `(+N more)` overflow indicator.
  - **Today's Routine (`<Weekday>`):** Current active stop (if at stop) + up to **6** remaining stops today + `(+N more)` overflow indicator.
  - **Other Days / Typical Routine:** Condensed weekday-grouped summary capped at **4** lines + `(+N more)` if truncated.
- Includes explicit **in-genre natural-language framing**: treat exact times and destinations as internal knowledge and express them naturally in-character (e.g., *"around dusk"*, *"after midday"*, *"later at the docks"*) rather than reciting a robotic calendar readout.

---

### FR-3: Tier 2 Triggering & Cognition-to-Zone-4 Bridge

#### FR-3.1 Phase 1 `touches_schedule` Field (`pre_turn.py`, `defaults.py`, `phase1_pre/`, `mechanics.ts`)
- Add `touches_schedule: bool = Field(default=False, description="True ONLY if the user's message asks about, references, or negotiates a character's daily routine, schedule, availability, plans, appointments, meeting times, or where they will be later/tomorrow.")` to `PreTurnLLMOutput` (`backend/app/schemas/turn/pre_turn.py`).
- Append `"touches_schedule"` to `_PRE_TURN_LLM_REQUIRED_KEYS` so both `PreTurnLLMOutput` and `PreTurnWithRoutingLLMOutput` enforce it inside JSON Schema `required` for constrained local decoders (`AGENTS.md`).
- Document `- touches_schedule (bool)` concisely in `DEFAULT_CLERK_PRE_TURN_SYSTEM` (`backend/app/prompts/defaults.py`)—preserving exact prompt-governance key counts (`test_prompt_governance.py`).
- Add `touches_schedule?: boolean;` to `PreTurnAnalysis` in `frontend/src/types/mechanics.ts` for schema parity with the `phase1_complete` SSE payload.
- Add linear O(n) helper `detect_schedule_query_heuristic(user_message: str) -> bool` in `backend/app/engine/phase1_pre/heuristics.py` (no nested/overlapping regex quantifiers) matching high-signal schedule, plan, availability, appointment, shift, and future-whereabouts phrases (`"routine"`, `"schedule"`, `"what are your plans"`, `"plans later"`, `"plans tonight"`, `"plans tomorrow"`, `"free later"`, `"free tonight"`, `"are you free"`, `"busy later"`, `"where will you be"`, `"where can i find you"`, `"meet at"`, `"appointment"`, `"what time"`, `"off work"`, `"shift"`, `"on mondays"`, `"every day"`, etc.).
- Set `touches_schedule=detect_schedule_query_heuristic(user_message)` inside `_build_heuristic_llm_output` (`backend/app/engine/phase1_pre/heuristics.py:213`), which cleanly feeds both `heuristic_pre_turn_analysis` and the offline/error fallback in `_invoke_phase1_llm_or_heuristic` (`backend/app/engine/phase1_pre/analysis.py:457`).
- In `run_phase1_pre_analysis` (`backend/app/engine/phase1_pre/analysis.py:474`), `raw_output.touches_schedule` governs live LLM runs (avoiding heuristic false positives on dramatic turns), while offline/fallback runs inherit `touches_schedule` via `_build_heuristic_llm_output`.

#### FR-3.2 Automatic Cognition Triggers & Cognition -> Zone 4 Bridge
- **Phase 3 Cognition** receives Tier 2 (`<schedule_awareness tier="expanded">`) whenever:
  1. `pre_turn.touches_schedule` is `True`, **OR**
  2. `pre_turn.party_action is not None and pre_turn.party_action.kind == "invite"`.
- **Cognition -> Zone 4 Bridge (`cognition_references_schedule`):**
  - Implement deterministic linear helper `cognition_references_schedule(cog: CognitionBlock | None, plan: MovementPlan | None, location_names: Mapping[str, str] | None, *, active_location_id: str | None = None, non_secret_reachable_location_ids: set[str] | None = None) -> bool` in `schedule_insight.py` (supporting evaluation against a character's effective plan(s): active NPC-party plan + optional paused personal plan, or personal plan).
  - Returns `True` when a non-skipped `CognitionBlock`'s `plan`, `want`, or `recall` contains:
    1. High-precision schedule/commitment cues (e.g., `"schedule"`, `"routine"`, `"appointment"`, `"shift"`, `"my plans"`, `"later today"`, `"tomorrow"`, `"tonight"`, `"private business"`, `"undisclosed business"`, or a `\b\d{1,2}:\d{2}\b` clock string)—deliberately excluding broad standalone words (`"meet"`, `"busy"`, `"later"`, `"plans"`) that cause false positives in ordinary action prose (`"meet their gaze"`, `"keep them busy"`), **OR**
    2. An explicit mention of a stop `label` (`>= 4` chars) or destination name (`>= 4` chars) from `plan` that is **both** (a) reachable/non-secret (`location_id != SECRET_ROUTINE_LOCATION_SENTINEL` and in `non_secret_reachable_location_ids`) **and** (b) distinct from `active_location_id` (so being inside `Market Square` never self-triggers Tier 2).
  - Thus, even when `pre_turn.touches_schedule` was `False`, if Tier 1 prompted a character in Phase 3 Cognition to mention or weigh their upcoming plans/shift/appointment, Zone 4 automatically receives Tier 2 grounding for that character.

---

### FR-4: Zone 4 Shared Prose Scoping & Epistemic Privacy

- Skip Zone 4 schedule insight completely when `is_narrator=True`, `is_solo=True`, or `pre_turn.active_speaker_id == "__narrator__"`.
- **Excused-Departure Non-Interference:** Skip characters in `departing_solo_ids` and NPC parties in `departing_party_ids` from Zone 4 `<character_schedule_context>` when `not pre_turn.touches_schedule`, so `<excused_departure>` remains clean and uncontradicted.
- In multi-character rooms, inject `<character_schedule_context>` **ONLY** for **relevant co-present characters** (who have a non-empty applicable schedule):
  1. Invited targets (`pre_turn.party_action.kind == "invite"` and `ch.id in target_character_ids`).
  2. Addressed / active characters when `pre_turn.touches_schedule` is `True`:
     - Characters targeted by local `@Character` whispers (`addressed_character_ids`, extracted in `zone4_ephemeral.py` from `decomposed_message.whispers`), **OR**
     - Characters explicitly named in `user_message` (`is_character_mentioned_word_bounded`), **OR**
     - Fallback when no specific character was addressed in `user_message`: `pre_turn.active_speaker_id` (plus `pre_turn.speaker_order[:2]` if multiple speakers are queued).
  3. Any co-present character whose `established_cognitions.get(ch.id)` passes `cognition_references_schedule(...)` against their effective plan(s).
- **NPC-Party Deduplication:** When 2+ selected characters belong to the same co-located NPC party, render that NPC party's shared Group schedule **once** (header listing `Group '<name>' (<member names>)`) instead of repeating identical 8-line Group timetables per member, appending individual paused personal schedules only for members who have one.
- Never dump idle bystanders' timetables into shared Zone 4.
- Include an explicit **Epistemic & Agency Directive** inside `<character_schedule_context>`:
  - Schedule entries belong privately to the named character (or their NPC group); other characters do not know them unless spoken aloud.
  - Honor `<character_active_cognition>` first: if a character decided in Cognition to withhold, deflect, or lie about their plans, follow Cognition rather than reciting raw schedule entries.
  - Render times and destinations in natural in-world speech suited to the setting.

---

### FR-5: Strict Spoiler Safety (`non_secret_reachable_location_ids`)

- Every stop location across `route_stops`, `appointments`, `routine_entries`, and `delayed_target_location_id` passes through one shared helper `_is_secret_location(location_id, non_secret_reachable_location_ids)`.
- Any stop equal to `SECRET_ROUTINE_LOCATION_SENTINEL` (`"__secret__"`) or absent from `non_secret_reachable_location_ids` is **always** redacted (even when GM Mode `unlock_lore=True`, preserving existing `context_setup.py` `reachable_loc_ids` cue masking):
  - Preserve the **time / date / weekday** slot so the character knows when they are booked or unavailable.
  - Replace both location name and `label` with **`private/undisclosed business`** (e.g., `22:00 — private/undisclosed business`).
  - Redact `plan.status_reason` to `"Route currently blocked"` whenever any stop in the plan is secret/unreachable or `"Target location '"` appears in `status_reason`.

---

### FR-6: Party & Companion Semantics

1. **Solo NPC (`char_party is None`):**
   - Render personal `character_state.movement_plan` under `"Personal Schedule"` with **zero `"party"` language** (Epic invariant #1).
2. **Player-Party Companion (`char_party is not None` and `USER_PARTY_MEMBER_ID in char_party.member_ids`):**
   - Render upcoming/lingering personal `appointments` (still explicitly non-departing reminders) AND personal `routine_entries` / `route_stops` tagged **`Paused while traveling with <Player>`** so companions can accurately describe their normal routine or upcoming commitments without autonomously trying to leave the party.
3. **NPC-Party Member (`char_party is not None` and `USER_PARTY_MEMBER_ID not in char_party.member_ids`):**
   - **Tier 1:** Render active **Group** (`char_party.name`) schedule (`char_party.movement_plan`).
   - **Tier 2:** Render active **Group** schedule first, plus any paused personal `character_state.movement_plan` (`paused_in_npc_party`) in a compact secondary subsection tagged **`Paused personal schedule while traveling with group`** (respecting the overall per-character line cap).

---

### FR-7: In-App Codex & Documentation Sync

- Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (`spatial-parties` topic) to document character schedule insight (passive awareness of active Routes, Appointments, and Routines during Cognition & Prose, natural in-genre phrasing, and secret-location redaction), and regenerate `backend/app/reference/game_mechanics_catalog.json` via `npm --prefix frontend run mechanics:export`.
- Record planned sibling wiki (`../cybercantina-wiki`) updates in `PLAN.md` to be applied at merge time (`Playing-Directing-and-Mechanics.md`, `Live-Inspector-Map-and-Timeline.md`, `Architecture-Turn-Pipeline.md`, `Architecture-Context-Memory-and-State.md`).
