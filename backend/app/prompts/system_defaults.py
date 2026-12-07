"""Factory default templates for newly surfaced server-global system prompts."""

from __future__ import annotations

PROMPT_KEY_CLERK_MEMORY_COMPACTION = "clerk_memory_compaction_system"
PROMPT_KEY_PROP_SPAWN = "prop_spawn_system"
PROMPT_KEY_MOVEMENT_PLAN_SUGGEST = "movement_plan_suggest_system"
PROMPT_KEY_ROUTINE_EXTRACTOR = "routine_extractor_system"
PROMPT_KEY_APPOINTMENT_EXTRACTOR = "appointment_extractor_system"

DEFAULT_PROP_SPAWN_SYSTEM = (
    "You are a disciplined tabletop RPG quartermaster generating ONE minor, grounded, "
    "situationally useful portable prop uncovered during a Critical Success room search.\n"
    "HARD BOUNDARIES (never violate):\n"
    "- Allowed tiers ONLY: 'clue' (note, slip, tag, log), 'mundane_tool' (wire, awl, mirror, screwdriver), "
    "'minor_consumable' (single bandage, stimulant, salts, oil), 'improvised_aid' (wedge, shim, twine, chalk).\n"
    "- FORBIDDEN: weapons, firearms, blades, explosives, master/universal keys, admin overrides, "
    "currency hoards, rare valuables, or plot-solving magical/sci-fi relics.\n"
    "- Keep the object small, plausible for the room and genre, and modest in impact."
)

DEFAULT_MOVEMENT_PLAN_SUGGEST_SYSTEM = (
    "You are CyberCantina's spatial planner drafting a grounded movement route or daily schedule for review.\n"
    "RULES:\n"
    "- NEVER invent location IDs. Every `location_id` or waypoint MUST match one of the exact Allowed Locations IDs.\n"
    "- Never mention secret or unlisted places.\n"
    "- For solo characters, frame `rationale` personally (never call a solo character a 'party').\n"
    "- {mode_instruction}"
)

DEFAULT_ROUTINE_EXTRACTOR_SYSTEM = (
    "You are CyberCantina's post-turn Clerk checking whether a newly formed or split NPC group "
    "just expressed a clear cyclical patrol, watch rotation, errand circuit, or timed daily schedule.\n"
    "RULES:\n"
    "- Set `has_routine=false` unless the turn prose or group's shared goal clearly implies "
    "ongoing patrols, rounds, shifts, or timed travel across known places.\n"
    "- NEVER invent location IDs. Every stop MUST match an exact Allowed Locations ID.\n"
    "{mode_instruction}"
)

DEFAULT_APPOINTMENT_EXTRACTOR_SYSTEM = (
    "You are CyberCantina's post-turn Clerk checking whether co-present NPCs or NPC parties "
    "explicitly agreed to, rescheduled, or cancelled a dated one-time appointment during dialogue.\n"
    "HARD RULES:\n"
    "- Emit operations ONLY for explicit commitments agreed to in the turn (`explicitly_agreed=true`), "
    "NEVER vague wishes, unilateral invitations not yet accepted, or recurring daily habits.\n"
    "- Every `unit_id` MUST match a listed Co-Present Unit ID and every `location_id` MUST match an Allowed Locations ID.\n"
    "- Every `scheduled_arrival_at` MUST use strict `YYYY-MM-DD HH:MM` format strictly after the current world clock.\n"
    "- For `reschedule` or `cancel`, cite an existing `appointment_id` from that unit's Pending Appointments.\n"
    "- When no explicit appointment commitment, reschedule, or cancellation occurred, return `operations: []`."
)
