---
feature: narrator-prose-guidance
target_version: 0.72.0
document_type: frd
status: completed
last_updated: 2026-12-03
---

# Feature Requirements Document (FRD)
## Ephemeral `@narrator:` Prose Guidance

**Status:** Completed (`0.72.0`)  
**Scope:** Backend (`engine/mentions.py`, `db/turn_verbatim.py`, `schemas/turn.py`, `engine/context/{assembler.py,zone4_ephemeral.py}`, `routers/campaign_routes/turn_streaming.py`, `reference/game_mechanics_catalog.json`), Frontend (`types/{mechanics.ts,turn.ts}`, `utils/mentions.ts`, `hooks/useCampaignTurnActions.ts`, `components/{CharacterMentionPicker.tsx,ChatStage.tsx}`, `components/chat/{ChatComposer.tsx,ProseGuidancePill.tsx,TurnCard.tsx,LiveStreamingTurnCard.tsx,SlashHelpTray.tsx}`, `components/world/mechanics/mechanicsCatalog.ts`, `styles/{04-chat-and-turns.css,05-composer-and-slash.css,15-responsive.css}`)

---

## 1. Problem Statement

During live CyberCantina campaigns, players frequently want to steer the **prose LLM (Phase 4)** on a specific turn—for example:
- Removing verbal ticks or repetitive mannerisms (*"Stop repeating her tapping fingers; keep dialogue crisp"*),
- Fixing scene-level continuity or formatting details (*"Remember the lights are out—describe the room in darkness"*), or
- Guiding tone/pacing (*"Keep this reply brief and tense; focus on body language"*).

Today, players have two imperfect workarounds:
1. **Inline OOC notes in `user_message`** (`(OOC: stop repeating...)`): These persist verbatim into `turn_nodes.user_message`, pollute Zone 3 working memory for subsequent turns, get compressed into Zone 2 episodic chunks, get indexed into `turn_verbatim` vector memory, leak into Phase 1/3/5 prompts, and show up in Chapter Novelization and GM Talk turn recaps.
2. **`/narrate [directive]`**: Switches the entire turn to a Narrator-only turn (`actor_id = "__narrator__"`), which skips NPC cognition, skips d20 mechanics, and cannot accompany normal in-character dialogue or `@Character:` whispers.

We need a lightweight, first-class `@narrator:` line directive that steers the Phase 4 prose LLM on a single turn **without persisting into any future LLM context, memory store, or character cognition**.

---

## 2. Goals & Non-Goals

### Goals
1. **Reserved `@narrator:` Line Syntax:** Support line-starting `@narrator: <guidance>` (case-insensitive) combinable with normal actions/dialogue, `@Character:` whispers, staged `/choice`, solo turns, and slash commands (`/search`, `/party`, `/wait`, `/event`, `/narrate`, `/look`).
2. **Strict Phase 4 Isolation (Context-Ephemeral):** Strip `@narrator:` lines from `user_message` before Phase 1 and before DB persistence, injecting them **only** into the Phase 4 prompt via an ephemeral Zone 4 XML block (`<prose_guidance>`). Never expose `@narrator:` text to Phase 1, Phase 2 RAG, Phase 3 character cognition, Phase 5 clerks/CARE/summaries, Zone 2, Zone 3, `turn_verbatim` vectors, GM Talk, or Chapter Novelizer.
3. **KV-Cache Preservation:** Place `<prose_guidance>` inside Zone 4 (`build_zone4_ephemeral_tail_frame`) so Zone 1–3 prompt prefixes remain 100% cache-stable (and emit `""` with zero extra whitespace when absent).
4. **Context-Ephemeral, UI-Remembered Lifecycle:** Store the stripped guidance in non-context turn metadata (`PreTurnAnalysis.prose_guidance`) so TurnCard can render a subtle, expandable OOC pill (`@narrator guidance`), **Edit** can rehydrate `@narrator: ...` lines into the composer, and **Swipe / Retry with Route** preserves the turn's guidance.
5. **Discoverable Composer UX:** Pin `@narrator` at the top of the `@` mention picker (`CharacterMentionPicker`, whisper mode and post-slash `"narrator_only"` mode, including empty/solo rooms), show a removable amber chip while drafting (`ChatComposer`), block standalone `@narrator:` submissions with a clear inline hint, preserve `@narrator:` lines across Magic Wand enrichment, and document it in `/help` and the in-app Game Mechanics Codex (synced with `game_mechanics_catalog.json`).

### Non-Goals
- Multi-turn sticky/pinned prose guidance (settled: strictly single-turn ephemeral; clears automatically after submit).
- Injecting `@narrator:` into Phase 3 character cognition or Phase 1 classifier.
- Adding aliases (`@ooc:`, `@director:`) or dedicated TurnCard quick-steer buttons/popovers (users add/adjust `@narrator:` via the existing Edit flow or before sending).
- SQLite schema migration (`ALTER TABLE`): `PreTurnAnalysis` is already serialized inside `turn_nodes.pre_turn_json`.

---

## 3. Settled Design Decisions (From `/grill-me`)

1. **LLM Scope:** **Phase 4 prose LLM only.** Character cognition (Phase 3), pre-turn classification (Phase 1), RAG recall (Phase 2), and post-turn clerks/CARE/summaries (Phase 5) never see `@narrator:` text.
2. **Persistence & UI Visibility:** **Context-ephemeral, UI-remembered.** Stripped from `turn_nodes.user_message`, stored in `pre_turn.prose_guidance`, displayed as a **compact muted expandable pill** (`@narrator guidance`) beneath the user bubble on `TurnCard` / `LiveStreamingTurnCard`, and rehydrated on **Edit / Swipe / Retry**.
3. **Standalone `@narrator:` Handling:** **Require turn content alongside `@narrator:`.** A submission containing only `@narrator:` lines (with no public action/dialogue, `@Character:` whisper, staged choices, or slash command) is rejected both client-side (inline composer hint) and server-side (HTTP `422`), directing the user to add an action/dialogue or use `/narrate` for a Narrator-only turn.
4. **Post-Turn Correction Workflow:** **Use existing Edit flow.** No extra TurnCard buttons; clicking **Edit** loads `@narrator: ...` lines into the composer, and **Swipe** preserves any existing `prose_guidance`.
5. **Lifespan:** **Strictly single-turn ephemeral.** Applies only to the submitted turn and clears automatically for the next turn.
6. **Trigger & Discoverability:** **Strictly `@narrator:` (case-insensitive), no aliases, no extra toolbar button.** Pinned at the top of the `@` mention picker with an amber chip in the composer, and documented in `/help` and Game Mechanics Codex.

---

## 4. Functional Specification & Edge Cases

### 4.1 Syntax & Parsing Rules
- **Line-start matching:** Matches lines whose trimmed-start or normalized content begins with `@narrator:` (case-insensitive: `@narrator:`, `@Narrator:`, `@NARRATOR:`, with optional whitespace around `:`, i.e. `^@narrator\s*:\s*(.*)$` after smart-quote normalization).
- **Precedence over character names:** `@narrator:` always resolves to the reserved Prose Guidance target even if the campaign contains a character literally named `"Narrator"`.
- **Multi-line & merging:** Multiple `@narrator:` lines in the same message (anywhere in the message: top, middle, or bottom) are extracted in order, trimmed, and joined with `"\n"` (dropping blank/whitespace-only `@narrator:` lines).
- **Non-line-start `@narrator`:** Mentions of `@narrator` mid-sentence (e.g., `"I glare @narrator across the room"` without starting a line as `@narrator:`) are treated as ordinary public text, matching `@Character:` whisper line-start rules.
- **Combining with other features:**
  - **Public text + `@narrator:`:** Public text runs normally through Phases 1–5; `@narrator:` steers Phase 4 only.
  - **`@Character:` whispers + `@narrator:`:** Whispers are decomposed normally into `whispers`; `@narrator:` lines are extracted separately into `prose_guidance` and never treated as character whispers.
  - **Staged `/choice` + `@narrator:`:** Valid even if public text is empty, because staged choices provide turn intent (`DIRECTOR_CONTINUE_MESSAGE`).
  - **Slash commands + `@narrator:`:**
    - On the frontend (`ChatStage.tsx`), `@narrator:` lines are extracted via `extractClientNarratorGuidance` **before** slash validation (`validateSlashCommandInput`), `/party` parsing (`partyCommandState`), `/choice` warning checks, and slash command dispatch (`/search`, `/wait`, `/event`, `/narrate`, `/look`, `/party`). Line-1 slash commands with a `@narrator:` line below (e.g., `/search behind the desk\n@narrator: Be terse` or `/wait 30m\n@narrator: Focus on the rain`) preserve clean command arguments (`behind the desk`, `30m`) while forwarding `proseGuidance` into `sendTurnWithRouting`.
    - On the backend (`turn_streaming.py`), `@narrator:` lines are stripped **before** `_parse_search_slash_command`, narrator auto-detection, and `is_party_slash_command`, ensuring slash/narrator detection sees clean command text while `prose_guidance` steers Phase 4.

### 4.2 Standalone / Empty & Whitespace Normalization
- Empty or whitespace-only `@narrator:   ` lines are stripped from `user_message` and yield `prose_guidance = None` when no non-empty guidance lines remain:
  - Alongside valid public text, whispers, staged choices, or slash commands: `@narrator:   ` strips cleanly (`prose_guidance = None`) and the turn proceeds normally.
  - **Standalone `@narrator:`** (whether non-empty `@narrator: Be terse` or empty `@narrator:   `) with `effective_user_message == ""`, no `@Character:` whispers, `applied_choices` empty, `effective_party_action is None`, `not is_search_action`, and `req.narrative_mode == "standard"`:
    - **Client (`ChatStage.tsx`):** Prevent submission and display inline error via `submitSlashError`:
      `"Add an action or dialogue alongside @narrator:, or use /narrate for a Narrator-only turn."`
    - **Server (`turn_streaming.py`):** Raise `HTTPException(status_code=422, detail="Add an action or dialogue alongside @narrator:, or use /narrate for a Narrator-only turn.")`.
- Note: A turn with *only* `@Character: ...` + `@narrator: ...` (whisper + guidance, no public text) **is valid** because the whisper provides real turn content.

### 4.3 Precedence & Merging Between `user_message` and `req.prose_guidance`
- `TurnSubmitRequest` accepts optional `prose_guidance: str | None = Field(default=None, max_length=1000)` with a `@field_validator("prose_guidance", mode="before")` that strips leading/trailing whitespace and coerces empty/whitespace-only strings to `None` prior to `max_length=1000` validation.
- On submit in `turn_streaming.py`:
  1. Extract `@narrator:` lines from `req.user_message` (`extracted_guidance`, `saw_narrator_line`) and obtain clean `effective_user_message`.
  2. Merge `extracted_guidance` with `req.prose_guidance` (used by **Swipe** or **Retry with Route** where `user_message` is already clean): deduplicate identical strings, join distinct non-empty blocks with `"\n"`, and clamp the merged result to `PROSE_GUIDANCE_MAX_CHARS = 1000`.

---

## 5. Data & API Contracts

### 5.1 Backend Schemas (`backend/app/schemas/turn.py`)
- **`PreTurnLLMOutput`:** Unchanged (Phase 1 LLM never sees or outputs `prose_guidance`).
- **`PreTurnAnalysis`:**
  ```python
  prose_guidance: str | None = Field(
      default=None,
      description="Ephemeral single-turn Phase 4 prose guidance stripped from user_message (never persisted into LLM context).",
  )
  ```
- **`TurnSubmitRequest`:**
  ```python
  prose_guidance: str | None = Field(
      default=None,
      max_length=1000,
      description="Optional single-turn ephemeral guidance for Phase 4 prose generation.",
  )
  ```
  Plus `@field_validator("prose_guidance", mode="before")` stripping whitespace and normalizing blank strings to `None`.

### 5.2 Frontend Types (`frontend/src/types/mechanics.ts`, `frontend/src/types/turn.ts`)
- `PreTurnAnalysis` (`mechanics.ts`): `prose_guidance?: string | null;`
- `TurnSubmitOptions` (`turn.ts`): `prose_guidance?: string | null;`
- `CampaignTurnSendOptions` (`turn.ts`): `proseGuidance?: string | null;`
- `LiveStreamState` (`turn.ts`): `proseGuidance?: string | null;`
- `DecomposedUserMessage` (`turn.ts`):
  - Keep `prose_guidance?: string | null;` and `narrator_lines?: string[];` **optional** on the interface so existing test fixtures construct valid `DecomposedUserMessage` objects without churn, while `decomposeClientUserMessage` always populates both fields.

### 5.3 Backend Extraction & Sanitization (`backend/app/engine/mentions.py`)
- Extend `DecomposedUserMessage`:
  - `prose_guidance_lines: list[str] = Field(default_factory=list)`
  - `prose_guidance: str | None = None`
- Add pure helpers:
  - `PROSE_GUIDANCE_MAX_CHARS = 1000`
  - `extract_narrator_prose_guidance(raw_text: str) -> tuple[str, str | None, list[str]]` returning `(cleaned_text, merged_guidance_or_none, raw_guidance_lines)`.
  - `sanitize_prose_guidance_for_prompt(guidance: str | None) -> str`: strips control chars (`\x00-\x08\x0b\x0c\x0e-\x1f\x7f`), neutralizes strict XML boundary tags (`</prose_guidance>`, `<prose_guidance>`, `</scene_context>`, `<scene_context>`, `</actor_directive>`, `<actor_directive>`) case-insensitively without mangling plain comparisons (`dialogue < 3 lines`), normalizes whitespace/blank lines, and caps at `PROSE_GUIDANCE_MAX_CHARS`.
- Update `decompose_user_message` (and thus `filter_user_message_for_character` and `sanitize_history_for_episodic_summary`) to match `@narrator:` **before** `char_lookup` and strip `@narrator:` lines as defense-in-depth so `@narrator:` can **never** leak into `public_text`, `whispers`, Zone 3 filtered turns, or Zone 2 summaries even if passed an uncleaned string.
- Also add an inline `if cand_key == "narrator": continue` guard in `build_turn_verbatim_index_specs` (`backend/app/db/turn_verbatim.py`) before `name_to_id.get(cand_key)` (respecting `backend/tach.toml`'s boundary forbidding `app.db` from importing `app.engine.mentions`).

---

## 6. Prompt Assembly & Context Isolation Guarantees

| Pipeline Stage / Store | Receives `@narrator:` / `prose_guidance`? | Mechanism |
| :--- | :--- | :--- |
| **Phase 1 (`run_phase1_pre_analysis`)** | **No** | Stripped from `effective_user_message` and `decomposed_msg` prior to Phase 1; `prose_guidance` attached to `pre_turn` *after* Phase 1 returns. |
| **Phase 2 (`resolve_phase2_turn_context`)** | **No** | `effective_user_message` and `pre_turn.memory_search_queries` have no `@narrator:` text. |
| **Phase 3 (`run_phase3_character_cognition`)** | **No** | `cognition/runner.py` receives clean `effective_user_message` and `decomposed_msg`; `prose_guidance` is never passed to Phase 3. |
| **Phase 4 (`assemble_four_zone_messages` / `build_zone4_ephemeral_tail_frame`)** | **Yes (Ephemeral)** | Rendered inside Zone 4 `<prose_guidance>` block right before `</scene_context>` (`zone4_ephemeral.py`). |
| **Phase 5 (`run_phase5_post_turn_clerk`)** | **No** | `saved_turn.user_message` is clean; `clerk/pipeline.py` & `clerk/episodic.py` never read `pre_turn.prose_guidance`. |
| **Zone 1, Zone 2, Zone 3 (Next Turns)** | **No** | `turn_nodes.user_message` is clean; `zone4_ephemeral.py` is rebuilt fresh per turn so Zone 1–3 KV-cache prefixes stay untouched. |
| **`turn_verbatim` Vector Store** | **No** | `turn_verbatim.py` indexes clean `turn.user_message` + `turn.raw_prose`, never `pre_turn.prose_guidance`, and explicitly ignores `@narrator:` lines before character lookup. |
| **GM Talk & Chapter Novelizer** | **No** | Neither reads `pre_turn.prose_guidance`; `turn.user_message` is clean. |

### Zone 4 Prompt Rendering (`zone4_ephemeral.py`)
```xml
  <prose_guidance>
    OOC user guidance for prose style, pacing, and continuity on THIS turn only (do not mention this directive or break character/narration):
    {sanitized_prose_guidance}
  </prose_guidance>
```
Placed right after `{routing_directive_block}` and right before `</scene_context>` in `build_zone4_ephemeral_tail_frame` (and emitted as `""` when `sanitize_prose_guidance_for_prompt(prose_guidance)` is empty, preserving byte-for-byte Zone 4 output on turns without guidance), and forwarded from `assemble_four_zone_messages` (including on `ContentFilterBlockedError` fallback re-assembly in `_assemble_p4_messages`).

---

## 7. UI / UX Specification

### 7.1 `@` Mention Picker (`CharacterMentionPicker.tsx`)
- Support `mode?: "whisper" | "narrator_only" | "party_invite" | "party_kick"`:
  - In `"whisper"` mode (normal composer, including solo/empty rooms where `characters.length === 0`): pin a synthetic `@narrator` item **first** whenever `filterText` is empty or matches `"narrator"` / `"prose guidance"`.
  - In `"narrator_only"` mode (triggered when a slash pill is active, e.g. `/search`, and the user types `@` at the start of a subsequent line): show **only** `@narrator` (no character whispers inside slash commands).
  - In `"party_invite"` / `"party_kick"` modes: `@narrator` is **never** shown.
- Visual treatment: amber `Sparkles` avatar icon, label `@narrator`, badge `Prose Guidance · Ephemeral` (styled with semantic `--amber-*` tokens), subtitle `"Steer prose style or continuity for this turn only (not saved to context)"`.
- Keyboard navigation (`ArrowUp`, `ArrowDown`, `Tab`, `Enter`) and hover/click selection must operate on the exact same unified `MentionPickerItem[]` list (`buildMentionPickerItems`) in both `ChatStage.tsx` / `ChatComposer.tsx` and `CharacterMentionPicker.tsx`.
- Selecting `@narrator` inserts `@narrator: ` at the active `@` line start (preserving any text after `:` just like `@Character: `).

### 7.2 Composer Chip Strip & Magic Wand (`ChatComposer.tsx`, `ChatStage.tsx`)
- When `decomposedInput.whispers.length > 0 || Boolean(decomposedInput.prose_guidance) || (decomposedInput.narrator_lines?.length ?? 0) > 0`:
  - Render `.composer-mention-chips-strip` with dynamic label:
    - Both whispers and `@narrator` active → `"Active Cues:"`
    - Only `@narrator` active → `"Prose Guidance:"`
    - Only whispers active → `"Targeted Whispers:"`
  - Render an amber `.composer-mention-chip.composer-mention-chip--narrator` chip:
    - `<Sparkles size={11} />` + `@narrator` + `"Prose Guidance (this turn)"` + removable `×` button (`aria-label="Remove @narrator guidance"`, stripping `@narrator:` lines via `stripNarratorGuidanceLines` and clearing `submitSlashError` so Send immediately re-enables).
- Keep `filteredMentionCharacters` and `handleRemoveMentionChip` on `ChatComposerProps` backwards-compatible, adding optional `mentionPickerItems`, `onSelectNarrator`, and `onRemoveNarratorGuidance` so existing composer test suites remain unaffected.
- **Magic Wand (`useMagicWand` in `ChatStage.tsx`):** Pass `stripNarratorGuidanceLines(inputText)` as `value` to `useMagicWand`, re-attach any existing raw `@narrator:` lines inside `onChange` so AI prompt enrichment never corrupts `@narrator:` guidance, and disable Magic Wand when the stripped text is empty (`!strippedWandText.trim()`).

### 7.3 Turn Card & Live Streaming Card (`ProseGuidancePill.tsx`, `TurnCard.tsx`, `LiveStreamingTurnCard.tsx`)
- **User Bubble:** `renderUserMessageBubble` (`chatHelpers.tsx`) uses `decomposeClientUserMessage` so `@narrator:` lines are excluded from `public_text` and never shown inside `.user-bubble` (rendering `decomposed.public_text` whenever `@narrator:` lines were stripped even when `whispers.length === 0`). `useCampaignTurnActions.ts` initializes `liveStream.userMessage` with clean `publicText` (or full non-narrator message) and `liveStream.proseGuidance` with extracted/forwarded guidance, syncing from `data.pre_turn?.prose_guidance` on `onPhase1Complete`.
- **Shared `ProseGuidancePill` Component:** Extract `frontend/src/components/chat/ProseGuidancePill.tsx` (`{ guidance: string; defaultExpanded?: boolean }`) used by both `TurnCard.tsx` (inside `.turn-prompt-slot`, below the user-bubble / cue branch) and `LiveStreamingTurnCard.tsx` (below the user-bubble / cue branch, right-aligned via `.prose-guidance-pill-wrap`).
  - Collapsed by default: compact muted button pill `<Sparkles size={11} /> @narrator guidance` + chevron (`ChevronDown` / `ChevronUp`) with `aria-expanded`.
  - Expanded on click: renders `.prose-guidance-body` directly beneath the pill with `white-space: pre-wrap`.

### 7.4 Edit, Swipe & Retry (`ChatStage.tsx`)
- **Edit (`handleStartEdit`):** If `turn.pre_turn?.prose_guidance` is present, append `formatNarratorGuidanceLines(turn.pre_turn.prose_guidance)` (each non-empty line prefixed with `@narrator: `) into `inputText` (appending `\n...` when `turn.user_message` is non-empty, or directly when empty) and focus the textarea so the user can edit, add, or remove `@narrator:` lines seamlessly.
- **Swipe (`handleSwipeRegenerate`) & Retry with Route (`handleRetryWithRoute`):** Pass `proseGuidance: turn.pre_turn?.prose_guidance ?? null` in `onSendTurn(...)` so regenerating preserves the turn's prose guidance.
- **Narrator Turn Edit (`handleSend`):** When editing an existing narrator turn (`turn.actor_id === "__narrator__"`), strip `@narrator:` lines first via `extractClientNarratorGuidance(raw)` before passing `cleanText` to `inferNarratorTurnOptions(editingTurn, cleanText)` and `narratorDirective`, forwarding `proseGuidance` so `@narrator:` lines never get baked into `narrator_directive` or `user_message`.

### 7.5 In-App Documentation & Catalog Parity
- **`SlashHelpTray.tsx`:** Add `@narrator: <guidance>` item in `.slash-help-footer` (`Also in Composer:`).
- **`mechanicsCatalog.ts` + `game_mechanics_catalog.json`:** Update `directing-whispers-privacy` (and cross-link from `directing-narrator-clock`) to document `@narrator:` single-turn ephemeral prose guidance vs `/narrate`, and regenerate `backend/app/reference/game_mechanics_catalog.json` via `npm --prefix frontend run mechanics:export` (verified with `mechanics:check`).

---

## 8. Acceptance Criteria

1. Submitting `"I inspect the console.\n@narrator: Keep prose concise; avoid repeating neon metaphors."`:
   - Saves `turn.user_message == "I inspect the console."` (no `@narrator:` text).
   - Saves `turn.pre_turn.prose_guidance == "Keep prose concise; avoid repeating neon metaphors."`.
   - Phase 1, Phase 2, Phase 3, and Phase 5 prompts/inputs contain zero occurrences of `"avoid repeating neon metaphors"`.
   - Phase 4 prompt includes `<prose_guidance>` in Zone 4 with the guidance text, while Zone 1–3 messages are byte-for-byte identical to a turn without `@narrator:`.
   - On Turn N+1, Zone 3, Zone 2, and `turn_verbatim` vectors contain zero occurrences of Turn N's guidance (even if a character is named `"Narrator"`).
2. Submitting *only* `"@narrator: Be terse"` (or whitespace-only `"@narrator:   "`) without dialogue, action, whisper, staged choices, or slash command is blocked client-side with an inline hint and returns HTTP `422` from the backend API.
3. Combining `@narrator:` with slash commands (e.g. `/search behind the desk\n@narrator: Keep tense`) preserves the clean slash argument (`behind the desk`), avoids triggering `"Unknown command"` or breaking `/wait 30m`, and passes `prose_guidance` to Phase 4.
4. Typing `@` in the composer opens `CharacterMentionPicker` with `@narrator` pinned at the top (including in empty/solo rooms and on subsequent lines after a slash pill), navigable with keyboard arrows + `Tab`/`Enter`, and displays an amber removable chip while drafting; clicking Magic Wand enriches only the non-`@narrator:` action text and preserves `@narrator:` lines.
5. `TurnCard` and `LiveStreamingTurnCard` display the clean in-character message plus a collapsed `@narrator guidance` pill (`ProseGuidancePill`) that expands on click.
6. Clicking **Edit** on a turn with `prose_guidance` (including multi-line guidance) populates `@narrator: ...` lines in the composer; **Swipe** and **Retry with Route** preserve `prose_guidance`.
7. All backend checks (`ruff`, `tach check`, `pytest`), frontend checks (`arch:check`, `css:audit`, `mechanics:check`, `build`, `vitest`), and `generate_arch_docs.py --check` pass cleanly.
