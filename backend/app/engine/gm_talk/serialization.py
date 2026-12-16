"""Spoiler-gated formatting and serialization for GM Talk entities, props, and @ pins."""

from __future__ import annotations

from typing import Any

from app.db.repos.turns import resolve_effective_location_props
from app.engine.gm_talk.filtering_and_visibility import (
    _BranchVisibility,
    _collapse_inline,
    _collect_permitted_lore,
    _container_breadcrumb,
    _is_lore_visible,
    _lore_badge,
    _visible_location_exits_for_gm,
    is_turn_visible_to_gm,
    strip_unreceived_whispers_from_user_message,
)
from app.engine.movement import has_live_ongoing_appointment
from app.schemas.character import CharacterRecord, CharacterStateSnapshot
from app.schemas.gm import GmMentionRef, GmSourceRef
from app.schemas.party import is_plan_paused_in_party
from app.schemas.physical import format_physical_state_prompt_value
from app.schemas.turn import TurnNodeRecord


def _format_turn_prose_snippet(
    turn: TurnNodeRecord,
    *,
    include_cognition: bool,
    vis: _BranchVisibility | None = None,
    max_chars: int = 1200,
) -> str:
    loc_id = turn.world_snapshot.active_location_id
    raw_user = (turn.user_message or "").strip()
    if vis is not None and not vis.unlock_lore:
        raw_user = strip_unreceived_whispers_from_user_message(raw_user, turn, vis).strip()
    user_part = raw_user or "[Scene / Narrator Turn]"
    prose_part = (turn.raw_prose or "").strip()
    if len(prose_part) > max_chars:
        prose_part = prose_part[:max_chars].rstrip() + "…"
    lines = [f"[Turn {turn.depth_index} | Time: {turn.world_snapshot.world_timestamp} | LocID: {loc_id}]"]
    lines.append(f"Player: {user_part}")
    if prose_part:
        lines.append(f"Narrative: {prose_part}")
    if turn.user_note:
        lines.append(f"Player Note: {turn.user_note}")
    if include_cognition:
        cog_parts: list[str] = []
        if turn.cognitions:
            for cid, cog in turn.cognitions.items():
                cname = turn.cognition_character_names.get(cid, cid)
                cog_parts.append(f"{cname}: want='{cog.want}' feeling='{cog.feeling}'")
        elif turn.cognition and (turn.cognition.want or turn.cognition.feeling):
            cog_parts.append(f"want='{turn.cognition.want}' feeling='{turn.cognition.feeling}'")
        if cog_parts:
            lines.append("Cognition (GM Mode): " + " | ".join(cog_parts))
    return "\n".join(lines)


def _safe_gm_loc_label(
    loc_id: str | None, vis: _BranchVisibility, *, fallback: str = "Unknown"
) -> str:
    if not loc_id:
        return fallback
    if not vis.unlock_lore and loc_id not in vis.non_secret_reachable_ids:
        return "Off-screen"
    return vis.loc_by_id[loc_id].name if loc_id in vis.loc_by_id else loc_id


def _format_movement_plan_summary(
    mp: Any,
    vis: _BranchVisibility,
) -> str:
    """Format Mode 1 or Mode 2 movement summary honoring Player-Mode secret redaction."""
    nxt_id = mp.waypoints[1] if len(mp.waypoints) >= 2 else None
    nxt_visible = bool(
        nxt_id
        and nxt_id in vis.loc_by_id
        and (vis.unlock_lore or nxt_id in vis.non_secret_reachable_ids)
    )
    if mp.in_transit:
        if nxt_visible and nxt_id:
            return f"In transit -> {vis.loc_by_id[nxt_id].name}"
        return "In transit"

    appts = list(getattr(mp, "appointments", ()) or ())
    if mp.mode == "routine":
        if vis.unlock_lore:
            stops_str = ", ".join(
                f"{e.target_time} {vis.loc_by_id[e.location_id].name if e.location_id in vis.loc_by_id else e.location_id}"
                + (f" ({e.label})" if e.label else "")
                for e in (mp.routine_entries or ())
            )
            appts_str = ", ".join(
                f"{a.scheduled_arrival_at} {vis.loc_by_id[a.location_id].name if a.location_id in vis.loc_by_id else a.location_id}"
                + (f" ({a.label})" if a.label else "")
                + f" [{a.status}]"
                + (f" with {len(a.meeting_with)}" if a.meeting_with else "")
                for a in appts
            )
            late_suffix = (
                f", late {mp.late_by_minutes}m for due {mp.delayed_target_time}"
                if mp.late_by_minutes > 0 and mp.delayed_target_time and not has_live_ongoing_appointment(mp)
                else ""
            )
            dep_suffix = f", next depart {mp.scheduled_departure_at}" if mp.scheduled_departure_at else ""
            route_susp = ", route paused for meeting" if mp.route_suspended_by_appointment_id else ""
            parts: list[str] = []
            if stops_str:
                parts.append(f"routine: {stops_str}")
            if appts_str:
                parts.append(f"appointments: {appts_str}")
            body = "; ".join(parts) or "clock schedule"
            return f"{mp.status} ({body}{route_susp}{dep_suffix}{late_suffix})"
        if is_plan_paused_in_party(mp):
            return mp.status.replace("_", " ")
        if mp.late_by_minutes > 0 and mp.delayed_target_time and not has_live_ongoing_appointment(mp):
            if (
                mp.delayed_target_location_id
                and mp.delayed_target_location_id in vis.non_secret_reachable_ids
                and mp.delayed_target_location_id in vis.loc_by_id
            ):
                t_name = vis.loc_by_id[mp.delayed_target_location_id].name
                lbl = f"{mp.delayed_label} at {t_name}" if mp.delayed_label else t_name
                return f"Running {mp.late_by_minutes}m late for {lbl} (due {mp.delayed_target_time})"
            return f"Running {mp.late_by_minutes}m late (due {mp.delayed_target_time})"
        live_ongoing = next(
            (a for a in appts if a.status in ("ongoing", "ongoing_partial") and a.end_requested_at is None),
            None,
        )
        if live_ongoing is not None:
            status_lbl = "In ongoing (partial) meeting" if live_ongoing.status == "ongoing_partial" else "In ongoing meeting"
            if live_ongoing.location_id in vis.non_secret_reachable_ids and live_ongoing.location_id in vis.loc_by_id:
                t_name = vis.loc_by_id[live_ongoing.location_id].name
                return f"{status_lbl}: {t_name}"
            return status_lbl
        active_appt = next(
            (a for a in appts if mp.active_appointment_id and a.id == mp.active_appointment_id),
            appts[0] if appts and not mp.routine_entries else None,
        )
        if active_appt is not None:
            if (
                active_appt.location_id in vis.non_secret_reachable_ids
                and active_appt.location_id in vis.loc_by_id
            ):
                t_name = vis.loc_by_id[active_appt.location_id].name
                return f"Appointment: {t_name} due {active_appt.scheduled_arrival_at}"
            return f"Scheduled engagement due {active_appt.scheduled_arrival_at}"
        active_entry = (
            mp.routine_entries[mp.target_index]
            if mp.routine_entries and 0 <= mp.target_index < len(mp.routine_entries)
            else None
        )
        if active_entry is not None:
            if (
                active_entry.location_id in vis.non_secret_reachable_ids
                and active_entry.location_id in vis.loc_by_id
            ):
                t_name = vis.loc_by_id[active_entry.location_id].name
                return f"Routine stop: {t_name} due {active_entry.target_time}"
            return f"Scheduled engagement due {active_entry.target_time}"
        return mp.status.replace("_", " ")

    live_ongoing = next(
        (a for a in appts if a.status in ("ongoing", "ongoing_partial") and a.end_requested_at is None),
        None,
    )
    if live_ongoing is not None and not vis.unlock_lore:
        status_lbl = "In ongoing (partial) meeting" if live_ongoing.status == "ongoing_partial" else "In ongoing meeting"
        if live_ongoing.location_id in vis.non_secret_reachable_ids and live_ongoing.location_id in vis.loc_by_id:
            t_name = vis.loc_by_id[live_ongoing.location_id].name
            return f"{status_lbl}: {t_name}"
        return status_lbl
    if vis.unlock_lore:
        targets_str = " -> ".join(
            vis.loc_by_id[t].name if t in vis.loc_by_id else t for t in mp.target_location_ids
        )
        susp = ", route paused for meeting" if mp.route_suspended_by_appointment_id else ""
        return f"{mp.status} ({targets_str}{', loop' if mp.loop else ''}{susp})"
    return mp.status.replace("_", " ")


def _format_character_detail(
    char: CharacterRecord,
    state: CharacterStateSnapshot | None,
    *,
    vis: _BranchVisibility,
    detailed: bool,
) -> str:
    eq_src = state.equipped if state else char.equipped
    inv_src = state.inventory if state else char.inventory
    if vis.unlock_lore:
        equipped = [it.name for it in eq_src]
        inventory = [it.name for it in inv_src]
    else:
        disclosed_keys: set[str] = set()
        if state is not None:
            if vis.pov_actor_id:
                disclosed_keys.update((state.actor_disclosures or {}).get(vis.pov_actor_id, ()))
            if vis.is_persona_pov:
                disclosed_keys.update(state.unlocked_persona_keys or ())
        equipped = [
            it.name
            for it in eq_src
            if not getattr(it, "is_secret", False)
            or (it.id in disclosed_keys or f"inv:{it.id}" in disclosed_keys)
        ]
        inventory = [
            it.name
            for it in inv_src
            if not getattr(it, "is_secret", False)
            or (it.id in disclosed_keys or f"inv:{it.id}" in disclosed_keys)
        ]
    loc_id = state.current_location_id if state else None
    loc_name = _safe_gm_loc_label(loc_id, vis)

    scope_tag = " [World Cast]" if char.character_scope == "world_bundled" else ""
    lines = [f"- {char.name} (id={char.id}){scope_tag}: {char.tagline or char.core_persona[:140]}"]
    if char.character_scope == "world_bundled" and char.address_aliases:
        lines.append(f"  Address Aliases: {', '.join(char.address_aliases)}")
    lines.append(f"  Location: {loc_name}")
    if state is not None:
        phys_str = format_physical_state_prompt_value(
            state.physical_stance, state.physical_context
        )
        if phys_str:
            lines.append(f"  Physical State: {phys_str}")
        if state.arc_objective is not None:
            lines.append(f"  Arc Objective: {state.arc_objective.format_prompt_text()}")
        if state.movement_plan is not None:
            summary = _format_movement_plan_summary(state.movement_plan, vis)
            prefix = "  [GM Mode] Movement Plan:" if vis.unlock_lore else "  Movement Status:"
            lines.append(f"{prefix} {summary}")
    if equipped:
        lines.append(f"  Equipped: {', '.join(equipped)}")
    if inventory:
        lines.append(f"  Inventory: {', '.join(inventory)}")
    if detailed:
        if char.physical_appearance:
            lines.append(f"  Appearance: {_collapse_inline(char.physical_appearance, 220)}")
        if char.core_persona:
            lines.append(f"  Public Persona Summary: {_collapse_inline(char.core_persona, 260)}")
    if vis.unlock_lore:
        lines.append(
            f"  [GM Mode] Core Drive: {char.baseline_psyche.core_drive} | "
            f"Core Fear: {char.baseline_psyche.core_fear}"
        )
        if state and state.mood_label:
            stances = ", ".join(state.relationship_notes.keys()) or "none"
            lines.append(
                f"  [GM Mode] Mood: {state.mood_label} | Want: {state.active_want} | Stances: {stances}"
            )
        if detailed and char.memory_shards:
            shards = "; ".join(f"{m.title}: {_collapse_inline(m.content, 120)}" for m in char.memory_shards[:4])
            lines.append(f"  [GM Mode] Memory Shards: {shards}")
    return "\n".join(lines)


def _format_gm_location_props_block(
    loc: Any,
    snap: Any,
    *,
    unlock_lore: bool,
) -> str | None:
    """Format spoiler-gated portable room props for GM Talk context blocks."""
    permitted_props = resolve_effective_location_props(
        loc,
        snap,
        include_hidden=unlock_lore,
        preserve_hidden_flag=True,
    )
    if not permitted_props:
        return None
    rev_set = set(getattr(snap, "revealed_prop_ids", None) or [])
    prop_strs = []
    for p in permitted_props:
        status_tag = ""
        if unlock_lore:
            if p.is_hidden and p.id not in rev_set:
                status_tag = " [Hidden]"
            elif p.is_hidden and p.id in rev_set:
                status_tag = " [Revealed]"
            if p.auto_spawned:
                status_tag += " [Auto-spawned]"
        prop_strs.append(
            f"- {p.name}{status_tag}" + (f": {p.note}" if p.note else "")
        )
    return "Portable Props:\n" + "\n".join(prop_strs)


def _serialize_pinned_location(
    ref_id: str,
    vis: _BranchVisibility,
) -> tuple[str, GmSourceRef] | None:
    loc = vis.loc_by_id.get(ref_id)
    if not loc:
        return None
    if not vis.unlock_lore and loc.id not in vis.visited_location_ids:
        return None
    lines = [
        f"### Pinned Location: {loc.name}",
        f"Summary: {loc.summary}",
        f"Description: {loc.description}",
    ]
    if loc.environmental_tags:
        lines.append("Tags: " + ", ".join(loc.environmental_tags))
    permitted_exits = _visible_location_exits_for_gm(loc.id, vis)
    if permitted_exits:
        exit_strs = []
        for ex in permitted_exits:
            tags = [ex["distance"], ex["travel"]]
            if ex["obstacles"]:
                tags.append("obstacles: " + ", ".join(ex["obstacles"]))
            if ex["is_blocked"]:
                tags.append("Blocked")
            if "secret_status" in ex:
                tags.append(ex["secret_status"])
            exit_strs.append(
                f"- [{ex['compass_direction'] or 'N'}] {ex['direction_label']} -> {ex['destination']} ({'; '.join(tags)})"
            )
        lines.append("Connections:\n" + "\n".join(exit_strs))
    permitted_loc_lore = [
        ln for ln in loc.lore_nodes if _is_lore_visible(ln, vis, owner_location_id=loc.id)
    ]
    if permitted_loc_lore:
        lines.append(
            "Local Lore:\n"
            + "\n".join(f"- [{ln.category}] {ln.title}: {ln.content}" for ln in permitted_loc_lore)
        )
    props_block = _format_gm_location_props_block(
        loc,
        vis.bundle.current_world_snapshot,
        unlock_lore=vis.unlock_lore,
    )
    if props_block:
        lines.append(props_block)
    return "\n".join(lines), GmSourceRef(kind="location", id=loc.id, label=loc.name)


def _serialize_pinned_mention(
    ref: GmMentionRef,
    vis: _BranchVisibility,
) -> tuple[str, GmSourceRef] | None:
    """Resolve and format an explicit `@` mention subject to active-branch + `unlock_lore` gating."""
    bundle = vis.bundle
    if ref.kind == "persona":
        if not vis.is_persona_pov:
            p_cid = vis.persona_character_id
            p_char = bundle.character_records.get(p_cid) if p_cid else None
            if p_char is not None and (vis.unlock_lore or p_char.id in vis.visible_character_ids):
                p_state = bundle.character_states.get(p_char.id)
                return (
                    f"### Pinned Character: {p_char.name}\n"
                    + _format_character_detail(p_char, p_state, vis=vis, detailed=True),
                    GmSourceRef(kind="character", id=p_char.id, label=p_char.name),
                )
            return None
        persona = bundle.campaign.persona_snapshot
        if not persona or persona.id != ref.id:
            return None
        lines = [
            f"### Pinned Persona: {persona.name}",
            f"Species/Age/Pronouns: {persona.species or 'Human'} / {persona.age or 'unspecified'} / {persona.pronouns or 'unspecified'}",
            f"Tagline: {persona.tagline}",
            f"Bio: {persona.persona_bio}",
        ]
        player_turn_state = bundle.current_persona_turn_state
        if player_turn_state is not None:
            phys_str = format_physical_state_prompt_value(
                player_turn_state.physical_stance,
                player_turn_state.physical_context,
            )
            if phys_str:
                lines.append(f"Physical State: {phys_str}")
        if persona.equipped:
            lines.append("Equipped: " + ", ".join(it.name for it in persona.equipped))
        if persona.inventory:
            lines.append("Inventory: " + ", ".join(it.name for it in persona.inventory))
        if persona.lore_entries:
            lines.append(
                "Persona Lore: "
                + "; ".join(f"{le.title}: {le.content}" for le in persona.lore_entries)
            )
        return "\n".join(lines), GmSourceRef(kind="persona", id=persona.id, label=persona.name)

    if ref.kind == "character":
        char = bundle.character_records.get(ref.id)
        if not char or char.id not in vis.visible_character_ids:
            return None
        state = bundle.character_states.get(char.id)
        return (
            f"### Pinned Character: {char.name}\n"
            + _format_character_detail(char, state, vis=vis, detailed=True),
            GmSourceRef(kind="character", id=char.id, label=char.name),
        )

    if ref.kind == "location":
        return _serialize_pinned_location(ref.id, vis)

    if ref.kind == "container":
        cont = vis.cont_by_id.get(ref.id)
        if not cont or (not vis.unlock_lore and cont.id not in vis.visited_container_ids):
            return None
        crumb = _container_breadcrumb(cont.id, vis.cont_by_id)
        lines = [
            f"### Pinned Container (Level {cont.depth}): {crumb or cont.name}",
            f"Description: {cont.description}",
        ]
        if cont.environmental_tags:
            lines.append("Tags: " + ", ".join(cont.environmental_tags))
        permitted_cont_lore = [
            ln for ln in cont.lore_nodes if _is_lore_visible(ln, vis, owner_container_id=cont.id)
        ]
        if permitted_cont_lore:
            lines.append(
                "Container Lore:\n"
                + "\n".join(f"- [{ln.category}] {ln.title}: {ln.content}" for ln in permitted_cont_lore)
            )
        return "\n".join(lines), GmSourceRef(kind="container", id=cont.id, label=cont.name)

    if ref.kind == "lore":
        for lore, scope_label, _loc_id, _cont_id in _collect_permitted_lore(vis):
            if lore.id == ref.id:
                tags = ", ".join(lore.entity_tags)
                txt = (
                    f"### Pinned Lore: {lore.title} ({_lore_badge(lore, scope_label, vis)})\n"
                    f"Tags: {tags}\n"
                    f"Content: {lore.content}"
                )
                return txt, GmSourceRef(kind="lore", id=lore.id, label=lore.title)
        return None

    if ref.kind == "turn":
        turn = vis.turn_by_id.get(ref.id)
        if not turn or not is_turn_visible_to_gm(turn, vis):
            return None
        txt = f"### Pinned Turn {turn.depth_index}\n" + _format_turn_prose_snippet(
            turn, include_cognition=vis.unlock_lore, vis=vis, max_chars=2800
        )
        return txt, GmSourceRef(kind="turn", id=turn.id, label=f"Turn {turn.depth_index}")

    if ref.kind == "chapter":
        chapter = next((c for c in (bundle.chapters or []) if c.id == ref.id), None)
        if not chapter:
            return None
        title_lbl = (chapter.title or "").strip() or "(Untitled)"
        prose_text = (chapter.novel_prose or "").strip()
        word_count = len(prose_text.split()) if prose_text else 0
        lines = [
            f"### Pinned Chapter {chapter.chapter_number}: {title_lbl}",
            f"Chapter ID: {chapter.id} | Status: {chapter.status} | Edited: {'yes' if chapter.user_edited else 'no'}",
            f"Turn Span: Turns #{chapter.start_turn_depth}–#{chapter.end_turn_depth} ({chapter.turn_count} turns)",
            f"Settings: POV={chapter.pov_mode} | Length={chapter.length_preset}",
            f"Prose Size: {word_count} words ({len(chapter.novel_prose or '')} chars)" if prose_text else "Prose Size: empty (no novel prose yet)",
        ]
        if (chapter.summary or "").strip():
            lines.append(f"Summary: {chapter.summary.strip()}")
        return (
            "\n".join(lines),
            GmSourceRef(kind="chapter", id=chapter.id, label=f"Chapter {chapter.chapter_number}: {title_lbl}"),
        )

    return None
