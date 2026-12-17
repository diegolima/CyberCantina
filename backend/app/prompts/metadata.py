"""Authoritative prompt scope, category taxonomy, and documentation metadata."""

from __future__ import annotations

from typing import Any

from app.prompts.system_defaults import (
    PROMPT_KEY_APPOINTMENT_EXTRACTOR,
    PROMPT_KEY_CLERK_INVENTORY,
    PROMPT_KEY_CLERK_MEMORY_COMPACTION,
    PROMPT_KEY_MOVEMENT_PLAN_SUGGEST,
    PROMPT_KEY_PROP_SPAWN,
    PROMPT_KEY_ROUTINE_EXTRACTOR,
)

PROMPT_KEY_ACTOR_ZONE1 = "actor_zone1_system"
PROMPT_KEY_ACTOR_STORYTELLER_ZONE1 = "actor_zone1_storyteller_system"
PROMPT_KEY_NARRATOR_ZONE1 = "narrator_zone1_system"
PROMPT_KEY_GM_TALK_SYSTEM = "gm_talk_system"
PROMPT_KEY_GM_CODEX_DRAFT = "gm_codex_draft"
PROMPT_KEY_CHAPTER_NOVELIZER = "chapter_novelizer_system"
PROMPT_KEY_CHAPTER_METADATA = "chapter_metadata_system"
PROMPT_KEY_CLERK_PRE_TURN = "clerk_pre_turn_system"
PROMPT_KEY_ROUTING_CLASSIFIER = "routing_classifier_system"
PROMPT_KEY_CHARACTER_COGNITION = "character_cognition_system"
PROMPT_KEY_CLERK_SUMMARY = "clerk_episodic_summary_system"
PROMPT_KEY_CLERK_BOOKMARK_SUMMARY = "clerk_turn_bookmark_summary_system"
PROMPT_KEY_CLERK_POST_TURN = "clerk_post_turn_system"
PROMPT_KEY_CLERK_IMPROVISE_LOCATION = "clerk_improvise_location_system"
PROMPT_KEY_CHARACTER_POST_TURN = "character_post_turn_system"
PROMPT_KEY_CLERK_ARBITRATION = "clerk_arbitration_system"
PROMPT_KEY_CLERK_WORLD_START_PLACEMENT = "clerk_world_start_placement_system"
PROMPT_KEY_WIZARD_WORLD = "wizard_world_system"
PROMPT_KEY_WIZARD_CHARACTER = "wizard_character_system"
PROMPT_KEY_WIZARD_CHARACTER_PASS1 = "wizard_character_pass1_system"
PROMPT_KEY_WIZARD_CHARACTER_PASS2 = "wizard_character_pass2_system"
PROMPT_KEY_WIZARD_CHARACTER_PASS3 = "wizard_character_pass3_system"
PROMPT_KEY_WIZARD_MAP_REIMAGINE = "wizard_map_reimagine_system"
PROMPT_KEY_WIZARD_CHARACTER_IMPORT_ST = "wizard_character_sillytavern_system"

PRESET_PROMPT_KEYS: list[str] = [
    PROMPT_KEY_ACTOR_ZONE1,
    PROMPT_KEY_ACTOR_STORYTELLER_ZONE1,
    PROMPT_KEY_NARRATOR_ZONE1,
    PROMPT_KEY_GM_TALK_SYSTEM,
    PROMPT_KEY_CHAPTER_NOVELIZER,
    PROMPT_KEY_CLERK_SUMMARY,
    PROMPT_KEY_CLERK_BOOKMARK_SUMMARY,
    PROMPT_KEY_CLERK_WORLD_START_PLACEMENT,
    PROMPT_KEY_CHARACTER_COGNITION,
    PROMPT_KEY_WIZARD_WORLD,
    PROMPT_KEY_WIZARD_CHARACTER_PASS1,
    PROMPT_KEY_WIZARD_CHARACTER_PASS2,
    PROMPT_KEY_WIZARD_CHARACTER_PASS3,
    PROMPT_KEY_WIZARD_MAP_REIMAGINE,
    PROMPT_KEY_WIZARD_CHARACTER_IMPORT_ST,
]

SYSTEM_PROMPT_KEYS: list[str] = [
    PROMPT_KEY_CLERK_PRE_TURN,
    PROMPT_KEY_CLERK_POST_TURN,
    PROMPT_KEY_CLERK_INVENTORY,
    PROMPT_KEY_CHARACTER_POST_TURN,
    PROMPT_KEY_CLERK_ARBITRATION,
    PROMPT_KEY_ROUTING_CLASSIFIER,
    PROMPT_KEY_GM_CODEX_DRAFT,
    PROMPT_KEY_CLERK_IMPROVISE_LOCATION,
    PROMPT_KEY_CLERK_MEMORY_COMPACTION,
    PROMPT_KEY_PROP_SPAWN,
    PROMPT_KEY_MOVEMENT_PLAN_SUGGEST,
    PROMPT_KEY_ROUTINE_EXTRACTOR,
    PROMPT_KEY_APPOINTMENT_EXTRACTOR,
    PROMPT_KEY_CHAPTER_METADATA,
    PROMPT_KEY_WIZARD_CHARACTER,
]

PRESET_PROMPTS_METADATA: list[dict[str, Any]] = [
    {
        "key": PROMPT_KEY_ACTOR_ZONE1,
        "scope": "preset",
        "category": "storytelling",
        "title": "Actor Zone 1 (System Prompt Prefix)",
        "description": (
            "The foundational static prefix sent to the Main Actor LLM. Sets character persona, "
            "world rules, voice anchors, and enforces the <cognition> flow. Cached across turns."
        ),
        "available_variables": [
            {"name": "character_name", "description": "The active character's name"},
            {"name": "world_name", "description": "Name of the active world"},
            {"name": "genre", "description": "Genre label (e.g. Cyberpunk Noir)"},
            {"name": "tone", "description": "Tone directive (e.g. Atmospheric, tense)"},
            {"name": "setting_overview", "description": "2-4 sentence world overview"},
            {"name": "tech_or_magic_rules", "description": "Core world rules & constraints"},
            {"name": "tagline", "description": "Character short tagline"},
            {"name": "appearance_section", "description": "Formatted physical appearance block (empty if none)"},
            {"name": "physical_appearance", "description": "Raw character physical appearance string"},
            {"name": "core_persona", "description": "Core persona and psychology sheet"},
            {"name": "core_drive", "description": "Primary psychological drive"},
            {"name": "core_fear", "description": "Deepest psychological fear"},
            {"name": "voice_lines", "description": "List of voice and mannerism anchor snippets"},
        ],
        "required_tags": ["<cognition>", "</cognition>"],
    },
    {
        "key": PROMPT_KEY_ACTOR_STORYTELLER_ZONE1,
        "scope": "preset",
        "category": "storytelling",
        "title": "Storyteller Zone 1 (3rd-Person Cast Prompt)",
        "description": (
            "Static 3rd-person Storyteller prefix sent to the Main Actor LLM for single- or multi-character scenes. "
            "Portrays NPCs in 3rd person while addressing the player in 2nd person ('you'). Cached across turns."
        ),
        "available_variables": [
            {"name": "world_name", "description": "Name of the active world"},
            {"name": "genre", "description": "Genre label (e.g. Cyberpunk Noir)"},
            {"name": "tone", "description": "Tone directive (e.g. Atmospheric, tense)"},
            {"name": "setting_overview", "description": "2-4 sentence world overview"},
            {"name": "tech_or_magic_rules", "description": "Core world rules & constraints"},
            {"name": "cast_section", "description": "Formatted character sheet(s) for all present NPCs"},
        ],
        "required_tags": [],
    },
    {
        "key": PROMPT_KEY_NARRATOR_ZONE1,
        "scope": "preset",
        "category": "storytelling",
        "title": "Narrator Zone 1 (System Prompt Prefix)",
        "description": (
            "The static prefix sent to the Narrator Meta-Actor LLM. Enforces neutral, objective, "
            "unblinking environmental and world descriptions without character emotion puppeteering."
        ),
        "available_variables": [
            {"name": "world_name", "description": "Name of the active world"},
            {"name": "genre", "description": "Genre label (e.g. Cyberpunk Noir)"},
            {"name": "tone", "description": "Tone directive (e.g. Atmospheric, tense)"},
            {"name": "setting_overview", "description": "2-4 sentence world overview"},
            {"name": "tech_or_magic_rules", "description": "Core world rules & constraints"},
        ],
        "required_tags": [],
    },
    {
        "key": PROMPT_KEY_GM_TALK_SYSTEM,
        "scope": "preset",
        "category": "storytelling",
        "title": "Neuromancer · GM Talk (OOC Assistant)",
        "description": (
            "System prompt for Neuromancer, the out-of-character Game Master assistant accessed via "
            "GM Talk or /gm to discuss lore, world state, party state, and past turns."
        ),
        "available_variables": [
            {"name": "world_name", "description": "Name of the active campaign world"},
            {"name": "spoiler_policy", "description": "Dynamic spoiler gating rule based on Unlock Lore & Secrets (GM Mode)"},
        ],
        "required_tags": [],
    },
    {
        "key": PROMPT_KEY_CHAPTER_NOVELIZER,
        "scope": "preset",
        "category": "storytelling",
        "title": "Chapter Novelizer (Prose LLM)",
        "description": (
            "Transforms a closed chapter's turn transcript into literary Markdown novel prose "
            "using the configured POV, pacing preset, and optional user steering note."
        ),
        "available_variables": [
            {"name": "world_name", "description": "Name of the active campaign world"},
            {"name": "pov_directive", "description": "Perspective and tense instructions (3rd/1st/2nd person)"},
            {"name": "length_directive", "description": "Pacing and target length guidance (concise/standard/detailed)"},
            {"name": "steering_directive", "description": "Optional user direction or empty string"},
        ],
        "required_tags": [],
    },
    {
        "key": PROMPT_KEY_CLERK_SUMMARY,
        "scope": "preset",
        "category": "storytelling",
        "title": "Episodic Memory Summarizer",
        "description": (
            "Compresses slices of verbatim working memory turns into permanent episodic memory "
            "paragraphs (Zone 2)."
        ),
        "available_variables": [],
        "required_tags": [],
    },
    {
        "key": PROMPT_KEY_CLERK_BOOKMARK_SUMMARY,
        "scope": "preset",
        "category": "storytelling",
        "title": "Bookmark Turn Summarizer",
        "description": (
            "Generates an objective 1-sentence bookmark note summarizing a single bookmarked turn "
            "when triggered via the note Magic Wand, using the immediate previous turn for context."
        ),
        "available_variables": [],
        "required_tags": [],
    },
    {
        "key": PROMPT_KEY_CLERK_WORLD_START_PLACEMENT,
        "scope": "preset",
        "category": "storytelling",
        "title": "Clerk World Start Scene Staging",
        "description": (
            "Generates a concise physical staging paragraph describing the presence and postures of participant "
            "characters to be appended to a world-focused campaign start message."
        ),
        "available_variables": [],
        "required_tags": [],
    },
    {
        "key": PROMPT_KEY_CHARACTER_COGNITION,
        "scope": "preset",
        "category": "cognition",
        "title": "Character Subconscious Cognition Agent",
        "description": (
            "Formulates an individual character's private 4-step cognition block "
            "(recall, feeling, want, plan) before narrative prose is written."
        ),
        "available_variables": [
            {"name": "character_name", "description": "The active character's name"},
            {"name": "character_id", "description": "The active character's ID"},
            {"name": "world_name", "description": "Name of the active world"},
            {"name": "genre", "description": "Genre label"},
            {"name": "tone", "description": "Tone directive"},
            {"name": "setting_overview", "description": "World overview"},
            {"name": "tech_or_magic_rules", "description": "Core world rules"},
            {"name": "tagline", "description": "Character short tagline"},
            {"name": "appearance_section", "description": "Formatted physical appearance"},
            {"name": "core_persona", "description": "Core persona sheet"},
            {"name": "core_drive", "description": "Core drive"},
            {"name": "core_fear", "description": "Core fear"},
        ],
        "required_tags": [],
    },
    {
        "key": PROMPT_KEY_WIZARD_WORLD,
        "scope": "preset",
        "category": "wizard",
        "title": "World Generation Wizard",
        "description": "System prompt used when generating interconnected world maps, locations, edges, and lore.",
        "available_variables": [
            {"name": "location_count", "description": "Number of locations requested in the world seed"},
        ],
        "required_tags": ["WorldWizardDraft"],
    },
    {
        "key": PROMPT_KEY_WIZARD_CHARACTER_PASS1,
        "scope": "preset",
        "category": "wizard",
        "title": "Character Wizard: Pass 1 (Identity & Anatomy)",
        "description": "Pass 1 prompt focused strictly on core identity, demographics, height, immutable anatomy, and genre-coherent gear.",
        "available_variables": [],
        "required_tags": ["CharacterWizardPass1LLMOutput"],
    },
    {
        "key": PROMPT_KEY_WIZARD_CHARACTER_PASS2,
        "scope": "preset",
        "category": "wizard",
        "title": "Character Wizard: Pass 2 (Psychology & Voice)",
        "description": "Pass 2 prompt conditioned on Pass 1 output, focused strictly on demeanor, aligned moral code, author-grounded voice anchors, action plan, and concrete episodic memories.",
        "available_variables": [],
        "required_tags": ["CharacterWizardPass2LLMOutput"],
    },
    {
        "key": PROMPT_KEY_WIZARD_CHARACTER_PASS3,
        "scope": "preset",
        "category": "wizard",
        "title": "Character Wizard: Pass 3 (Turn 0 Scene & In-Character Greeting)",
        "description": "Pass 3 prompt conditioned on finalized Pass 1 + Pass 2 character profile and starting location, focused strictly on generating an evocative Turn 0 opening scene narrative and spoken greeting.",
        "available_variables": [],
        "required_tags": ["CharacterWizardPass3LLMOutput"],
    },
    {
        "key": PROMPT_KEY_WIZARD_MAP_REIMAGINE,
        "scope": "preset",
        "category": "wizard",
        "title": "Spatial Map Re-imagining Wizard",
        "description": "System prompt used when re-imagining or regenerating spatial topology maps from user guidance.",
        "available_variables": [
            {"name": "genre", "description": "Active world genre"},
            {"name": "tone", "description": "Active world tone"},
            {"name": "location_count", "description": "Number of locations requested"},
        ],
        "required_tags": ["WorldMapDraft"],
    },
    {
        "key": PROMPT_KEY_WIZARD_CHARACTER_IMPORT_ST,
        "scope": "preset",
        "category": "wizard",
        "title": "SillyTavern Card Ingestion Wizard",
        "description": "System prompt used when deconstructing unstructured SillyTavern character cards into cognitive RPG character drafts.",
        "available_variables": [],
        "required_tags": ["CharacterWizardDraft"],
    },
]

SYSTEM_PROMPTS_METADATA: list[dict[str, Any]] = [
    {
        "key": PROMPT_KEY_CLERK_PRE_TURN,
        "scope": "system",
        "category": "simulation",
        "title": "Pre-Turn Clerk (Auxiliary Subconscious / GM)",
        "description": (
            "Analyzes user message sentiment, spatial movement intent, entity mentions for RAG, "
            "and determines if a d20 skill check or dice roll is required."
        ),
        "available_variables": [],
        "required_tags": ["PreTurnAnalysis"],
    },
    {
        "key": PROMPT_KEY_CLERK_POST_TURN,
        "scope": "system",
        "category": "simulation",
        "title": "Global Post-Turn World Clerk",
        "description": (
            "Advances the world clock, mutates global environmental/tactical scene flags, "
            "records macro plot events, and handles spatial transitions or improvised locations."
        ),
        "available_variables": [
            {"name": "character_name", "description": "The active character's name"},
        ],
        "required_tags": ["WorldPostTurnDelta"],
    },
    {
        "key": PROMPT_KEY_CLERK_INVENTORY,
        "scope": "system",
        "category": "simulation",
        "title": "Post-Turn Inventory Clerk (Step 2)",
        "description": (
            "Single-owner Step-2 clerk handling all tracked item transfers, prop claims, room drops, "
            "equip/unequip, consumption, and improvised item acquisitions for both the player and co-present NPCs."
        ),
        "available_variables": [],
        "required_tags": ["InventoryClerkDelta"],
    },
    {
        "key": PROMPT_KEY_CHARACTER_POST_TURN,
        "scope": "system",
        "category": "simulation",
        "title": "Post-Turn Character State Agent",
        "description": (
            "Updates an individual present character's 2-4 word mood, valence/arousal drift, "
            "directed stances toward the player and co-present NPCs, "
            "independent room movement, and personal memories."
        ),
        "available_variables": [
            {"name": "character_name", "description": "Name of the character being evaluated"},
            {"name": "character_id", "description": "Stable ID of the character being evaluated"},
        ],
        "required_tags": ["CharacterAgentDelta"],
    },
    {
        "key": PROMPT_KEY_CLERK_ARBITRATION,
        "scope": "system",
        "category": "simulation",
        "title": "Clerk Inventory Dispute Arbitrator (Legacy)",
        "description": (
            "Legacy/historical referee for contested item claims from pre-unified turns; "
            "live turns are handled directly by the Step-2 Inventory Clerk."
        ),
        "available_variables": [],
        "required_tags": ["InventoryArbitrationResult"],
    },
    {
        "key": PROMPT_KEY_ROUTING_CLASSIFIER,
        "scope": "system",
        "category": "simulation",
        "title": "Situational Model Routing Classifier",
        "description": (
            "Scores incoming turn or chapter context against configured situational model routing rules "
            "when running a standalone classification pass."
        ),
        "available_variables": [],
        "required_tags": ["scores"],
    },
    {
        "key": PROMPT_KEY_GM_CODEX_DRAFT,
        "scope": "system",
        "category": "simulation",
        "title": "Neuromancer · GM Codex Entry Drafter",
        "description": (
            "Structured extraction prompt used by GM Talk when drafting a candidate World Codex entry "
            "for deterministic user review and confirmation."
        ),
        "available_variables": [
            {"name": "world_name", "description": "Name of the active campaign world"},
            {"name": "spoiler_policy", "description": "Dynamic spoiler gating rule based on Unlock Lore & Secrets (GM Mode)"},
        ],
        "required_tags": [],
    },
    {
        "key": PROMPT_KEY_CLERK_IMPROVISE_LOCATION,
        "scope": "system",
        "category": "spatial_and_memory",
        "title": "Clerk Location Improviser & Disambiguator",
        "description": (
            "Authors full 11-field improvised location nodes and resolves aliases vs. distinct rooms "
            "during Phase 5 two-step spatial resolution."
        ),
        "available_variables": [],
        "required_tags": [],
    },
    {
        "key": PROMPT_KEY_CLERK_MEMORY_COMPACTION,
        "scope": "system",
        "category": "spatial_and_memory",
        "title": "Clerk Ephemeral Memory Compaction",
        "description": (
            "Consolidates aged unpromoted ephemeral character memory shards into a concise permanent "
            "memory shard during Phase 5 housekeeping."
        ),
        "available_variables": [
            {"name": "character_name", "description": "Name of the character whose memories are being compacted"},
        ],
        "required_tags": [],
    },
    {
        "key": PROMPT_KEY_PROP_SPAWN,
        "scope": "system",
        "category": "spatial_and_memory",
        "title": "Critical Search Prop Quartermaster",
        "description": (
            "Generates one modest, grounded portable room prop when a Critical Success room search "
            "triggers opt-in auto-spawning."
        ),
        "available_variables": [],
        "required_tags": [],
    },
    {
        "key": PROMPT_KEY_MOVEMENT_PLAN_SUGGEST,
        "scope": "system",
        "category": "spatial_and_memory",
        "title": "Movement Plan & Routine Suggester",
        "description": (
            "Drafts a grounded Mode 1 patrol route or Mode 2 daily schedule for a party or solo NPC "
            "against allowed location IDs."
        ),
        "available_variables": [
            {"name": "mode_instruction", "description": "Clock-dependent Mode 1 ('manual') or Mode 2 ('routine') output directive"},
        ],
        "required_tags": [],
    },
    {
        "key": PROMPT_KEY_ROUTINE_EXTRACTOR,
        "scope": "system",
        "category": "spatial_and_memory",
        "title": "Post-Turn Party Routine Extractor",
        "description": (
            "Inspects newly formed or split NPC groups after a turn to extract implied patrols or "
            "timed schedules when auto-extraction is enabled."
        ),
        "available_variables": [
            {"name": "mode_instruction", "description": "Clock-dependent Mode 1 ('manual') or Mode 2 ('routine') schedule directive"},
        ],
        "required_tags": ["has_routine"],
    },
    {
        "key": PROMPT_KEY_APPOINTMENT_EXTRACTOR,
        "scope": "system",
        "category": "spatial_and_memory",
        "title": "Post-Turn Dialogue Appointment Extractor",
        "description": (
            "Inspects co-present turn dialogue when opt-in appointment extraction is enabled to add, "
            "reschedule, or cancel explicitly agreed dated appointments."
        ),
        "available_variables": [],
        "required_tags": ["explicitly_agreed"],
    },
    {
        "key": PROMPT_KEY_CHAPTER_METADATA,
        "scope": "system",
        "category": "fallback",
        "title": "Chapter Title & Card Summary (Clerk LLM)",
        "description": (
            "Generates a short evocative chapter title and one-line collapsed-card summary "
            "after chapter novel prose completes."
        ),
        "available_variables": [],
        "required_tags": ["ChapterMetadataLLMOutput"],
    },
    {
        "key": PROMPT_KEY_WIZARD_CHARACTER,
        "scope": "system",
        "category": "fallback",
        "title": "Character Generation Wizard (Monolithic Fallback)",
        "description": (
            "Legacy monolithic single-pass character generator. Only overrides the default 3-pass "
            "character wizard pipeline when explicitly modified from the Factory Default."
        ),
        "available_variables": [],
        "required_tags": ["CharacterWizardDraft"],
    },
]

PROMPTS_METADATA: list[dict[str, Any]] = [*PRESET_PROMPTS_METADATA, *SYSTEM_PROMPTS_METADATA]

_METADATA_BY_KEY: dict[str, dict[str, Any]] = {m["key"]: m for m in PROMPTS_METADATA}
_PRESET_KEY_SET: frozenset[str] = frozenset(PRESET_PROMPT_KEYS)
_SYSTEM_KEY_SET: frozenset[str] = frozenset(SYSTEM_PROMPT_KEYS)


def is_preset_prompt_key(key: str) -> bool:
    """Return True if the prompt key belongs to user/campaign Prompt Presets."""
    return key in _PRESET_KEY_SET


def is_system_prompt_key(key: str) -> bool:
    """Return True if the prompt key belongs to server-global Admin System Prompts."""
    return key in _SYSTEM_KEY_SET


def get_prompt_scope(key: str) -> str | None:
    """Return 'preset', 'system', or None for an unknown prompt key."""
    meta = _METADATA_BY_KEY.get(key)
    return str(meta["scope"]) if meta else None


def get_prompt_category(key: str) -> str | None:
    """Return the category string for a registered prompt key, or None if unknown."""
    meta = _METADATA_BY_KEY.get(key)
    return str(meta["category"]) if meta else None
