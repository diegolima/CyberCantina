"""Phase 5 Clerk post-lifecycle appointment outcomes: memories, CARE shifts, and history rows."""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from app.engine.appointment_outcome_effects import (
    build_appointment_history_row as _build_history_row_dict,
    compute_appointment_outcome_effects,
    resolve_no_show_targets as _resolve_no_show_targets,
    resolve_present_observers as _resolve_present_observers,
)
from app.engine.clerk.context import ClerkTurnContext
from app.engine.movement.appointment_lifecycle import AppointmentOutcome
from app.schemas.actor_identity import is_controlled_actor
from app.schemas.character import CharacterRecord, CharacterStateSnapshot
from app.schemas.party import PartyRecord

__all__ = [
    "_build_history_row_dict",
    "_resolve_no_show_targets",
    "_resolve_present_observers",
    "process_appointment_outcomes",
]


def _stage4a_already_emitted_rel_event(
    ctx: ClerkTurnContext,
    *,
    observer_id: str,
    target_id: str,
    target_name: str,
) -> bool:
    delta = ctx.char_deltas.get(observer_id)
    if delta is None or not delta.relational_events:
        return False
    aliases = {target_id.casefold(), target_name.casefold()}
    if is_controlled_actor(
        target_id,
        active_pov_actor_id=ctx.effective_pov_actor_id(),
        persona_character_id=ctx.effective_controlled_persona_id(),
    ):
        aliases.update({"user", "player", (ctx.eff_persona_name or "").casefold()})
    aliases.discard("")
    for ev in delta.relational_events:
        ev_tok = " ".join(str(ev.target or "").strip().lstrip("@").split()).casefold()
        if ev_tok in aliases:
            return True
    return False


def _hydrate_observer_char_record(
    ctx: ClerkTurnContext,
    chars_by_id: dict[str, CharacterRecord],
    observer_id: str,
) -> CharacterRecord | None:
    ch = chars_by_id.get(observer_id)
    if ch is not None:
        return ch
    if ctx.character is not None and ctx.character.id == observer_id:
        chars_by_id[observer_id] = ctx.character
        return ctx.character
    loaded = ctx.repo.get_character(observer_id)
    if loaded is not None:
        chars_by_id[observer_id] = loaded
    return loaded


def process_appointment_outcomes(
    ctx: ClerkTurnContext,
    outcomes: Sequence[AppointmentOutcome],
    *,
    non_secret_reachable_ids: Iterable[str],
) -> None:
    """Persist history rows into context and emit ephemeral no-show memories + D6 CARE shifts."""
    if not outcomes:
        return
    loc_name_map = (
        {loc.id: loc.name for loc in ctx.world_rec.locations}
        if ctx.world_rec is not None
        else {}
    )
    parties_by_id: dict[str, PartyRecord] = {
        p.id: p
        for p in (
            *(ctx.completed_turn.world_snapshot.parties or []),
            *(ctx.updated_world_snapshot.parties or []),
        )
    }
    chars_by_id: dict[str, CharacterRecord] = {
        ch.id: ch for ch in (*ctx.known_participants, *ctx.scene_characters)
    }
    if ctx.character is not None:
        chars_by_id.setdefault(ctx.character.id, ctx.character)
    base_states: dict[str, CharacterStateSnapshot] = {
        **(ctx.completed_turn.character_states or {}),
        **ctx.prev_states_by_char,
        **ctx.updated_states_by_char,
    }
    eff_pov = ctx.effective_pov_actor_id()
    effects = compute_appointment_outcome_effects(
        outcomes,
        turn_id=ctx.completed_turn.id,
        turn_depth_index=ctx.completed_turn.depth_index,
        prior_elapsed=ctx.prior_elapsed,
        new_campaign_elapsed=ctx.new_campaign_elapsed,
        parties_by_id=parties_by_id,
        chars_by_id=chars_by_id,
        char_name_map=ctx.char_name_map,
        base_states_by_char=base_states,
        loc_name_map=loc_name_map,
        non_secret_reachable_ids=non_secret_reachable_ids,
        gm_unlocked_spatial=bool(ctx.gm_unlocked_spatial),
        player_label=ctx.eff_persona_name or "the player",
        existing_history_rows=ctx.appointment_history_rows,
        initial_raw_shards_by_char=ctx.raw_shards_by_char,
        load_raw_shards_fn=lambda cid: ctx.repo.get_raw_campaign_character_memories(
            ctx.campaign_id, cid
        ),
        load_char_fn=lambda cid: _hydrate_observer_char_record(ctx, chars_by_id, cid),
        skip_care_fn=lambda obs_id, tid, tname: _stage4a_already_emitted_rel_event(
            ctx, observer_id=obs_id, target_id=tid, target_name=tname
        ),
        player_actor_id=eff_pov,
        persona_character_id=ctx.effective_controlled_persona_id(),
    )
    ctx.appointment_history_rows.extend(effects.history_rows)
    ctx.updated_states_by_char.update(effects.updated_states_by_char)
    ctx.raw_shards_by_char.update(effects.raw_shards_by_char)
    ctx.appointment_miss_memory_char_ids.update(effects.modified_memory_char_ids)
