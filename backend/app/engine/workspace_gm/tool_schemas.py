"""Role-scoped LLM function-tool definitions for Workspace Neuromancer."""

from __future__ import annotations

from app.engine.workspace_gm.config_registry import (
    list_visible_config_sections,
    list_writable_config_sections,
)
from app.schemas.llm_tools import LlmToolDefinition


def _build_world_cast_create_tool_def() -> LlmToolDefinition:
    """Build schema definition for staging a new world-bundled cast member."""
    return LlmToolDefinition(
        name="propose_world_cast_create",
        description=(
            "Stage a checklist proposal to create a NEW supporting NPC (`world_bundled` cast member) inside an owned active World. "
            "Does NOT save automatically—the user reviews checkboxes and may edit fields before applying."
        ),
        parameters={
            "type": "object",
            "properties": {
                "world_id_or_name": {
                    "type": "string",
                    "description": "Exact ID or name of the owned active World for this cast member.",
                },
                "summary": {
                    "type": "string",
                    "description": "Brief 1-sentence summary of the proposed new cast member.",
                },
                "name": {"type": "string", "description": "NPC full name."},
                "tagline": {"type": "string", "description": "Concise 1-line role/hook."},
                "core_persona": {"type": "string", "description": "Core behavioral personality profile."},
                "default_starting_location_id": {
                    "type": "string",
                    "description": "Optional World base location ID or name where the NPC starts.",
                },
                "temperament_archetype": {
                    "type": "string",
                    "enum": ["balanced", "stoic", "volatile", "confidant", "paranoiac", "proud_rival"],
                },
                "address_aliases": {"type": "array", "items": {"type": "string"}},
                "species": {"type": "string", "default": "Human"},
                "pronouns": {"type": "string"},
                "sex": {"type": "string"},
                "age": {"type": "string"},
                "distinctive_features": {"type": "array", "items": {"type": "string"}},
                "personality_traits": {"type": "array", "items": {"type": "string"}},
                "communication_style": {"type": "array", "items": {"type": "string"}},
                "voice_anchors": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "context": {"type": "string"},
                            "snippet": {"type": "string"},
                        },
                        "required": ["context", "snippet"],
                    },
                },
                "memory_shards": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "title": {"type": "string"},
                            "content": {"type": "string"},
                            "keywords": {"type": "array", "items": {"type": "string"}},
                            "emotional_weight": {"type": "number", "minimum": 0.0, "maximum": 1.0},
                        },
                        "required": ["title", "content"],
                    },
                },
                "equipped": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string"},
                            "slot": {"type": "string"},
                            "description": {"type": "string"},
                        },
                        "required": ["name"],
                    },
                },
            },
            "required": ["world_id_or_name", "summary", "name", "tagline", "core_persona"],
        },
    )


def _build_proposal_tool_definitions(*, is_admin: bool) -> list[LlmToolDefinition]:
    writable_sections = [s.id for s in list_writable_config_sections(is_admin=is_admin)]
    return [
        LlmToolDefinition(
            name="propose_asset_changes",
            description=(
                "Stage a batched sparse-patch checklist proposal (max 15 patches) to edit a saved World, Character, or Persona. "
                "For large World maps, batch edits one container or ~6-12 locations at a time. "
                "Does NOT save automatically—the user reviews checkboxes and may edit values before applying."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": ["world", "character", "persona"]},
                    "id_or_name": {"type": "string", "description": "Exact ID or name of the owned asset."},
                    "world_id": {
                        "type": "string",
                        "description": "Optional World ID or name to disambiguate world-bundled characters.",
                    },
                    "summary": {"type": "string", "description": "Brief 1-sentence summary of the proposed edits."},
                    "patches": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "field": {"type": "string", "description": "Allowed field path (e.g. 'global_rules.tone', 'location.description', 'container.depth' [int 1-4], 'lore_nodes', 'core_persona', 'default_starting_location_id', 'equipped')."},
                                "op": {"type": "string", "enum": ["set", "add_item", "update_item", "remove_item"]},
                                "value": {"description": "Replacement value or item/lore object (omit for remove_item)."},
                                "target_id": {"type": "string", "description": "Item, shard, voice anchor ('va_0'), location, container (any L1-L4 for 'container.depth'; depth=1 for narrative container fields), or lore ID."},
                                "parent_id": {"type": "string", "description": "Parent location or depth=1 container ID for scoped lore_nodes."},
                                "rationale": {"type": "string", "description": "Short reason why this edit helps."},
                            },
                            "required": ["field", "op", "rationale"],
                        },
                    },
                },
                "required": ["kind", "id_or_name", "summary", "patches"],
            },
        ),
        _build_world_cast_create_tool_def(),
        LlmToolDefinition(
            name="propose_note_change",
            description=(
                "Stage a proposal to create or update a personal scratchpad note (`user_notes`). "
                "Rejected for read-only character notes (`char_note_*`). Requires explicit user approval."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "mode": {"type": "string", "enum": ["create", "update"]},
                    "note_id_or_title": {"type": "string", "description": "Existing note ID or exact title (required for mode='update')."},
                    "summary": {"type": "string", "description": "Brief 1-sentence summary of the note change."},
                    "title": {"type": "string"},
                    "content": {"type": "string"},
                    "tags": {"type": "array", "items": {"type": "string"}},
                    "is_starred": {"type": "boolean"},
                },
                "required": ["mode", "summary"],
            },
        ),
        LlmToolDefinition(
            name="propose_config_changes",
            description=(
                "Stage a batched configuration change checklist for a role-permitted Profile or Server settings section. "
                "Does NOT save automatically. Inspect get_config_section first for current values and available_providers. "
                "Model selection uses field='<role>.provider_model' with value={'provider_id': ..., 'model': ...}."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "section": {
                        "type": "string",
                        "enum": writable_sections,
                        "description": "Target writable configuration section ID.",
                    },
                    "summary": {"type": "string", "description": "Brief 1-sentence summary of the proposed configuration updates."},
                    "patches": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "field": {"type": "string", "description": "Writable field path inside the section (e.g. 'gm_tools_enabled', 'actor_profile.provider_model', 'actor_profile.temperature', 'model_routing.rules')."},
                                "op": {"type": "string", "enum": ["set", "add_item", "update_item", "remove_item"]},
                                "value": {"description": "Replacement scalar, null (for nullable fields), {'provider_id', 'model'}, or routing rule object."},
                                "target_id": {"type": "string", "description": "Existing routing rule ID for model_routing.rules update_item/remove_item."},
                                "rationale": {"type": "string", "description": "Short explanation of why this setting change helps."},
                            },
                            "required": ["field", "op", "rationale"],
                        },
                    },
                },
                "required": ["section", "summary", "patches"],
            },
        ),
    ]


def build_workspace_gm_tool_definitions(*, is_admin: bool) -> list[LlmToolDefinition]:
    """Build the 7-tool Workspace Neuromancer catalog scoped to the caller's role."""
    visible_sections = [s.id for s in list_visible_config_sections(is_admin=is_admin)]
    return [
        LlmToolDefinition(
            name="list_workspace_assets",
            description="List saved Worlds, Characters, Personas, or Notes owned by the current user.",
            parameters={
                "type": "object",
                "properties": {
                    "kind": {
                        "type": "string",
                        "enum": ["world", "character", "persona", "note"],
                        "description": "Optional asset category filter.",
                    },
                    "query": {"type": "string", "description": "Optional substring search filter."},
                    "world_id": {
                        "type": "string",
                        "description": "Optional World ID or name to list that world's bundled supporting cast and linked characters.",
                    },
                    "include_bundled": {
                        "type": "boolean",
                        "default": False,
                        "description": "Set true when listing characters to include world-bundled supporting cast alongside library characters.",
                    },
                    "limit": {"type": "integer", "minimum": 1, "maximum": 25, "default": 12},
                },
                "required": [],
            },
        ),
        LlmToolDefinition(
            name="get_asset",
            description=(
                "Inspect a saved World, Character, Persona, or Note owned by the current user. "
                "For large World maps, call section='map' first for the full hierarchy directory, then pass container_id, location_id, or offset/limit for full descriptions."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": ["world", "character", "persona", "note"]},
                    "id_or_name": {"type": "string", "description": "Exact ID or name/title."},
                    "world_id": {
                        "type": "string",
                        "description": "Optional World ID or name to disambiguate world-bundled characters.",
                    },
                    "section": {
                        "type": "string",
                        "enum": ["overview", "rules", "lore", "map", "cast"],
                        "default": "overview",
                        "description": "For worlds, choose 'overview', 'rules', 'lore', 'map', or 'cast'.",
                    },
                    "container_id": {
                        "type": "string",
                        "description": "Optional for section='map': filter to one container ID or name (or 'root' for unassigned locations).",
                    },
                    "location_id": {
                        "type": "string",
                        "description": "Optional for section='map': inspect one location ID or name in full detail.",
                    },
                    "offset": {
                        "type": "integer",
                        "minimum": 0,
                        "default": 0,
                        "description": "Optional for section='map': 0-based location offset for pagination.",
                    },
                    "limit": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 20,
                        "description": "Optional for section='map': max locations to return in full detail (1-20).",
                    },
                },
                "required": ["kind", "id_or_name"],
            },
        ),
        LlmToolDefinition(
            name="get_config_section",
            description="Read one permitted CyberCantina configuration section for the current user's role.",
            parameters={
                "type": "object",
                "properties": {
                    "section": {
                        "type": "string",
                        "enum": visible_sections,
                        "description": "Configuration section ID to inspect.",
                    }
                },
                "required": ["section"],
            },
        ),
        LlmToolDefinition(
            name="lookup_game_rules",
            description="Look up CyberCantina game/engine mechanics (CARE, d20, /choice, parties, memory, Neuromancer).",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Mechanics topic or keyword."},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 3, "default": 2},
                },
                "required": ["query"],
            },
        ),
        *_build_proposal_tool_definitions(is_admin=is_admin),
    ]
