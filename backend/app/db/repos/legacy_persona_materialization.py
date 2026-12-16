"""Lazy `'campaign_persona'` materialization for legacy pre-m0014 campaigns."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from app.db.repos.base import (
    _dump_care_state_json,
    utc_now_iso,
)
from app.db.repos.campaign_defaults import materialize_campaign_persona_character_conn
from app.db.repos.turns.save_turn import TurnsSaveMixin
from app.engine.affective_engine import seed_initial_care_state
from app.schemas.character import (
    CharacterDiscoveredState,
    CharacterRecord,
    CharacterStateSnapshot,
)
from app.schemas.persona import PersonaRecord, get_default_persona
from app.schemas.physical import normalize_physical_stance, sanitize_physical_context
from app.schemas.spatial_links import MovementLinkOverride


def _parse_str_list(raw_json: str | None) -> list[str]:
    if not raw_json:
        return []
    try:
        parsed = json.loads(raw_json)
    except Exception:
        return []
    return [str(x).strip() for x in parsed if str(x or "").strip()] if isinstance(parsed, list) else []


def _parse_json_items_as_character_items(raw_json: str | None) -> list[dict[str, object]]:
    if not raw_json:
        return []
    try:
        parsed = json.loads(raw_json)
    except Exception:
        return []
    return [x for x in parsed if isinstance(x, dict)] if isinstance(parsed, list) else []


def _seed_leaf_persona_character_state_conn(
    conn: sqlite3.Connection,
    *,
    campaign_id: str,
    leaf_turn_id: str,
    persona: PersonaRecord,
    persona_char: CharacterRecord,
    now: str,
) -> None:
    """Seed the leaf turn's character_states row for a newly materialized legacy persona."""
    existing_cs = conn.execute(
        "SELECT 1 FROM character_states WHERE turn_id = ? AND character_id = ?",
        (leaf_turn_id, persona_char.id),
    ).fetchone()
    if existing_cs is not None:
        return

    ws_row = conn.execute(
        """
        SELECT active_location_id, visited_location_ids_json, visited_container_ids_json,
               revealed_lore_ids_json, revealed_edge_ids_json, revealed_prop_ids_json,
               met_character_ids_json
        FROM world_state_snapshots
        WHERE turn_id = ?
        """,
        (leaf_turn_id,),
    ).fetchone()
    if ws_row is None:
        return

    pts_row = conn.execute(
        """
        SELECT equipped_json, inventory_json, physical_stance, physical_context,
               player_bypass_blocked_links_json
        FROM persona_turn_states
        WHERE turn_id = ?
        """,
        (leaf_turn_id,),
    ).fetchone()

    ws_keys = ws_row.keys()
    discovered = CharacterDiscoveredState(
        visited_location_ids=_parse_str_list(ws_row["visited_location_ids_json"]),
        visited_container_ids=(
            _parse_str_list(ws_row["visited_container_ids_json"])
            if "visited_container_ids_json" in ws_keys
            else []
        ),
        revealed_lore_ids=_parse_str_list(ws_row["revealed_lore_ids_json"]),
        revealed_edge_ids=_parse_str_list(ws_row["revealed_edge_ids_json"]),
        revealed_prop_ids=(
            _parse_str_list(ws_row["revealed_prop_ids_json"])
            if "revealed_prop_ids_json" in ws_keys
            else []
        ),
        met_character_ids=(
            _parse_str_list(ws_row["met_character_ids_json"])
            if "met_character_ids_json" in ws_keys
            else []
        ),
    )

    if pts_row is not None:
        pts_keys = pts_row.keys()
        equipped_raw = _parse_json_items_as_character_items(pts_row["equipped_json"])
        inventory_raw = _parse_json_items_as_character_items(pts_row["inventory_json"])
        phys_stance = normalize_physical_stance(
            pts_row["physical_stance"] if "physical_stance" in pts_keys else "unspecified"
        )
        phys_ctx = sanitize_physical_context(
            pts_row["physical_context"] if "physical_context" in pts_keys else ""
        )
        raw_bypasses = (
            pts_row["player_bypass_blocked_links_json"]
            if "player_bypass_blocked_links_json" in pts_keys
            else "[]"
        )
    else:
        equipped_raw = [it.model_dump() for it in persona.equipped]
        inventory_raw = [it.model_dump() for it in persona.inventory]
        phys_stance = "unspecified"
        phys_ctx = ""
        raw_bypasses = "[]"

    bypasses: list[MovementLinkOverride] = []
    try:
        parsed_b = json.loads(raw_bypasses or "[]")
        if isinstance(parsed_b, list):
            for entry in parsed_b:
                if isinstance(entry, dict):
                    bypasses.append(MovementLinkOverride.model_validate(entry))
    except Exception:
        bypasses = []

    psyche = persona_char.baseline_psyche
    care_state = seed_initial_care_state(psyche)
    st = CharacterStateSnapshot.model_validate(
        {
            "turn_id": leaf_turn_id,
            "character_id": persona_char.id,
            "current_location_id": str(ws_row["active_location_id"]),
            "mood_label": psyche.mood_label,
            "valence": psyche.valence,
            "arousal": psyche.arousal,
            "active_want": psyche.default_want,
            "active_plan": psyche.default_plan,
            "relationship_notes": {},
            "equipped": equipped_raw,
            "inventory": inventory_raw,
            "unlocked_persona_keys": [],
            "persona_knowledge_provenance": {},
            "care_state": json.loads(_dump_care_state_json(care_state)),
            "physical_stance": phys_stance,
            "physical_context": phys_ctx,
            "bypass_blocked_links": [b.model_dump() for b in bypasses],
            "discovered_state": discovered.model_dump(),
            "autonomy_stance": "autonomous",
        }
    )
    TurnsSaveMixin._insert_character_state_row_conn(
        conn,
        turn_id=leaf_turn_id,
        campaign_id=campaign_id,
        persona_char_id=persona_char.id,
        st=st,
        now=now,
    )


def ensure_campaign_persona_materialized_conn(
    conn: sqlite3.Connection,
    *,
    campaign_id: str,
    owner_id: str | None = None,
) -> str | None:
    """Materialize a missing `'campaign_persona'` character for a legacy campaign if it has a Persona."""
    if owner_id is not None:
        camp_row = conn.execute(
            "SELECT * FROM campaigns WHERE id = ? AND owner_id = ?",
            (campaign_id, owner_id),
        ).fetchone()
    else:
        camp_row = conn.execute(
            "SELECT * FROM campaigns WHERE id = ?",
            (campaign_id,),
        ).fetchone()
    if camp_row is None:
        raise KeyError(f"Campaign '{campaign_id}' not found")

    keys = camp_row.keys()
    existing_persona_char_id = (
        str(camp_row["persona_character_id"]).strip()
        if "persona_character_id" in keys and camp_row["persona_character_id"]
        else ""
    )
    if existing_persona_char_id:
        return existing_persona_char_id

    raw_snapshot = camp_row["persona_snapshot_json"] if "persona_snapshot_json" in keys else None
    if not raw_snapshot:
        return None

    eff_owner = (
        str(camp_row["owner_id"])
        if "owner_id" in keys and camp_row["owner_id"]
        else "default_user"
    )
    try:
        persona = PersonaRecord.model_validate_json(str(raw_snapshot))
    except Exception:
        persona = get_default_persona(owner_id=eff_owner)

    now = utc_now_iso()
    persona_char = materialize_campaign_persona_character_conn(
        conn,
        campaign_id=campaign_id,
        owner_id=camp_row["owner_id"] if "owner_id" in keys else None,
        persona=persona,
        now=now,
    )
    existing_active_pov = (
        str(camp_row["active_pov_actor_id"]).strip()
        if "active_pov_actor_id" in keys and camp_row["active_pov_actor_id"]
        else ""
    )
    eff_active_pov = existing_active_pov or persona_char.id
    conn.execute(
        "UPDATE campaigns SET persona_character_id = ?, active_pov_actor_id = ? WHERE id = ?",
        (persona_char.id, eff_active_pov, campaign_id),
    )

    leaf_turn_id = (
        str(camp_row["active_leaf_turn_id"]).strip()
        if "active_leaf_turn_id" in keys and camp_row["active_leaf_turn_id"]
        else ""
    )
    if leaf_turn_id:
        _seed_leaf_persona_character_state_conn(
            conn,
            campaign_id=campaign_id,
            leaf_turn_id=leaf_turn_id,
            persona=persona,
            persona_char=persona_char,
            now=now,
        )
    return persona_char.id


def save_campaign_persona_autonomous_profile_tx(
    repo: Any,
    campaign_id: str,
    profile: Any,
    *,
    save_to_master: bool = False,
    owner_id: str | None = None,
) -> Any:
    """Persist Persona Autonomous Profile on campaign snapshot, campaign_persona, and optional master persona."""
    from app.db.repos.pov_switch_helpers import (
        save_campaign_persona_autonomous_profile_conn,
    )

    def _apply(conn: sqlite3.Connection) -> None:
        ensure_campaign_persona_materialized_conn(
            conn, campaign_id=campaign_id, owner_id=owner_id
        )
        save_campaign_persona_autonomous_profile_conn(
            conn,
            campaign_id=campaign_id,
            owner_id=owner_id,
            profile=profile,
            save_to_master=save_to_master,
        )

    repo._run_write_tx(_apply)
    return repo.get_campaign_state_bundle(campaign_id, owner_id=owner_id)


def switch_campaign_pov_tx(
    repo: Any,
    campaign_id: str,
    target_actor_id: str,
    *,
    handover_draft: Any = None,
    autonomy_stance: Any = None,
    skip_handover: bool = False,
    replay_mode: Any = None,
    owner_id: str | None = None,
) -> Any:
    """Atomically switch active POV actor on the active leaf turn with handover seeding."""
    from app.db.repos.pov_switch_helpers import apply_pov_switch_conn
    from app.errors import DomainBadRequestError

    repo.ensure_campaign_persona_materialized(campaign_id, owner_id=owner_id)
    campaign = repo.get_campaign(campaign_id, owner_id=owner_id)
    if not campaign.active_leaf_turn_id:
        raise DomainBadRequestError("Campaign has no active leaf turn to switch viewpoints.")
    leaf_turn = repo.get_turn_node(campaign.active_leaf_turn_id)
    repo._run_write_tx(
        lambda conn: apply_pov_switch_conn(
            conn,
            campaign=campaign,
            leaf_turn=leaf_turn,
            target_actor_id=target_actor_id,
            handover_draft=handover_draft,
            autonomy_stance=autonomy_stance,
            skip_handover=skip_handover,
            replay_mode=replay_mode,
        )
    )
    return repo.get_campaign_state_bundle(campaign_id, owner_id=owner_id)
