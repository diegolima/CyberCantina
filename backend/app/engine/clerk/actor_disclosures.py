"""Generalized pairwise secret disclosure detection and gossip propagation."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from app.engine.clerk.gossip import (
    _QUOTED_DIALOGUE_RE,
    _attribute_quote_speakers,
    _build_character_name_patterns,
    _extract_provenance_display_label,
    _match_secret_keyword_in_quote,
)
from app.schemas.character import CharacterDiscoveredState, CharacterRecord, CharacterStateSnapshot
from app.schemas.persona import PersonaKnowledgeProvenance, PersonaRecord, PersonaTurnStateSnapshot
from app.schemas.turn import PersonaGossipEvent


def snapshot_preservation_fields(prev_st: CharacterStateSnapshot) -> dict[str, Any]:
    """Return epistemic & spatial fields that must survive snapshot rebuilds."""
    return {
        "unlocked_persona_keys": list(prev_st.unlocked_persona_keys),
        "persona_knowledge_provenance": dict(prev_st.persona_knowledge_provenance),
        "bypass_blocked_links": list(prev_st.bypass_blocked_links),
        "discovered_state": (
            prev_st.discovered_state.model_copy(deep=True)
            if isinstance(prev_st.discovered_state, CharacterDiscoveredState)
            else CharacterDiscoveredState()
        ),
        "actor_disclosures": {
            k: list(v) for k, v in (prev_st.actor_disclosures or {}).items()
        },
        "actor_disclosure_provenance": {
            subj: dict(entries)
            for subj, entries in (prev_st.actor_disclosure_provenance or {}).items()
        },
        "autonomy_stance": prev_st.autonomy_stance,
        "handover_seeded_at_turn_id": prev_st.handover_seeded_at_turn_id,
    }


def _collect_actor_secret_catalog(
    actor_id: str,
    *,
    chars_by_id: Mapping[str, CharacterRecord],
    states_by_id: Mapping[str, CharacterStateSnapshot],
    persona_snapshot: PersonaRecord | None,
    current_player_state: PersonaTurnStateSnapshot | None,
    persona_character_id: str | None,
) -> dict[str, tuple[list[str], str | None]]:
    """Return `{trait_key: (keywords, display_label)}` for an actor's secrets."""
    catalog: dict[str, tuple[list[str], str | None]] = {}
    is_persona_subject = bool(
        persona_snapshot is not None
        and (
            actor_id == persona_character_id
            or actor_id == persona_snapshot.id
        )
    )
    ch = chars_by_id.get(actor_id)
    st = states_by_id.get(actor_id)

    if ch is not None:
        if ch.age and ch.age_is_secret:
            age_clean = str(ch.age).strip()
            if age_clean:
                catalog["age"] = ([age_clean.lower()], f"Age: {age_clean}"[:200])
        items = (
            [*st.equipped, *st.inventory]
            if st is not None
            else [*ch.equipped, *ch.inventory]
        )
        for it in items:
            if it.is_secret:
                kws = [k.strip().lower() for k in (it.trigger_keywords or [it.name]) if k and k.strip()]
                lbl = f"Item: {it.name.strip()}"[:200] if it.name.strip() else None
                catalog[it.id] = (kws, lbl)
        for lore in ch.lore_entries or ():
            if lore.is_secret:
                kws = [k.strip().lower() for k in (lore.trigger_keywords or [lore.title]) if k and k.strip()]
                lbl = f"Lore: {lore.title.strip()}"[:200] if lore.title.strip() else None
                catalog[lore.id] = (kws, lbl)

    if is_persona_subject and persona_snapshot is not None:
        if "age" not in catalog and persona_snapshot.age and persona_snapshot.age_is_secret:
            age_clean = str(persona_snapshot.age).strip()
            if age_clean:
                catalog["age"] = ([age_clean.lower()], f"Age: {age_clean}"[:200])
        p_items = (
            [*current_player_state.equipped, *current_player_state.inventory]
            if current_player_state is not None
            else [*persona_snapshot.equipped, *persona_snapshot.inventory]
        )
        for it in p_items:
            if it.is_secret and it.id not in catalog:
                kws = [k.strip().lower() for k in (it.trigger_keywords or [it.name]) if k and k.strip()]
                lbl = f"Item: {it.name.strip()}"[:200] if it.name.strip() else None
                catalog[it.id] = (kws, lbl)
        for lore in persona_snapshot.lore_entries or ():
            if lore.is_secret and lore.id not in catalog:
                kws = [k.strip().lower() for k in (lore.trigger_keywords or [lore.title]) if k and k.strip()]
                lbl = f"Lore: {lore.title.strip()}"[:200] if lore.title.strip() else None
                catalog[lore.id] = (kws, lbl)

    return catalog


def _record_actor_disclosure(
    st: CharacterStateSnapshot,
    *,
    subject_id: str | None,
    trait_key: str,
    learned_from: str,
    turn_id: str,
    display_label: str | None,
    mirror_legacy_persona: bool,
) -> tuple[CharacterStateSnapshot, bool]:
    """Append a pairwise secret disclosure + provenance entry, optionally mirroring legacy persona fields."""
    changed = False
    prov_obj = PersonaKnowledgeProvenance(
        unlocked_at_turn_id=turn_id,
        learned_from=learned_from,
        display_label=display_label,
    )
    disc_map = {k: list(v) for k, v in (st.actor_disclosures or {}).items()}
    prov_map = {k: dict(v) for k, v in (st.actor_disclosure_provenance or {}).items()}

    if subject_id:
        subj_keys = disc_map.setdefault(subject_id, [])
        if trait_key not in subj_keys:
            subj_keys.append(trait_key)
            prov_map.setdefault(subject_id, {})[trait_key] = prov_obj.model_dump(mode="json")
            changed = True

    legacy_keys = list(st.unlocked_persona_keys)
    legacy_prov = dict(st.persona_knowledge_provenance)
    if mirror_legacy_persona and trait_key not in legacy_keys:
        legacy_keys.append(trait_key)
        legacy_prov[trait_key] = prov_obj
        changed = True

    if not changed:
        return st, False
    return (
        st.model_copy(
            update={
                "actor_disclosures": disc_map,
                "actor_disclosure_provenance": prov_map,
                "unlocked_persona_keys": legacy_keys,
                "persona_knowledge_provenance": legacy_prov,
            }
        ),
        True,
    )


def _known_traits_for_actor(
    st: CharacterStateSnapshot,
    *,
    legacy_subject_id: str | None,
) -> list[tuple[str, str]]:
    """Yield deduplicated `(subject_id, trait_key)` pairs known by an actor."""
    pairs: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for subj_id, keys in (st.actor_disclosures or {}).items():
        for tk in keys:
            pair = (subj_id, tk)
            if pair not in seen:
                seen.add(pair)
                pairs.append(pair)
    if legacy_subject_id:
        for tk in st.unlocked_persona_keys or ():
            pair = (legacy_subject_id, tk)
            if pair not in seen:
                seen.add(pair)
                pairs.append(pair)
    return pairs


def _actor_already_knows(
    st: CharacterStateSnapshot,
    *,
    subject_id: str,
    trait_key: str,
    legacy_subject_id: str | None,
) -> bool:
    if trait_key in (st.actor_disclosures or {}).get(subject_id, ()):
        return True
    if legacy_subject_id and subject_id == legacy_subject_id:
        return trait_key in (st.unlocked_persona_keys or ())
    return False


def _match_quote_for_secret(
    src_quotes: Sequence[str],
    *,
    trait_key: str,
    kw_candidates: Sequence[str],
) -> str | None:
    for quote_text in src_quotes:
        for kw in kw_candidates:
            kw_clean = kw.strip().lower()
            if not kw_clean:
                continue
            m = _match_secret_keyword_in_quote(
                quote_text,
                trait_key=trait_key,
                kw_clean=kw_clean,
            )
            if m:
                start = max(0, m.start() - 25)
                end = min(len(quote_text), m.end() + 25)
                return quote_text[start:end].strip()
    return None


def _extract_speaker_quotes(
    raw_prose: str,
    present_list: Sequence[CharacterRecord],
    speaker_id: str | None,
) -> dict[str, list[str]]:
    quote_spans: list[tuple[str, int, int]] = []
    for qm in _QUOTED_DIALOGUE_RE.finditer(raw_prose):
        inner = qm.group(1) if qm.group(1) is not None else (qm.group(2) or "")
        if inner.strip():
            quote_spans.append((inner, qm.start(), qm.end()))
    if not quote_spans:
        return {}
    present_ids = {c.id for c in present_list}
    name_patterns = _build_character_name_patterns(present_list)
    quotes_by_speaker: dict[str, list[str]] = {}
    for inner, q_start, q_end in quote_spans:
        for sid in _attribute_quote_speakers(
            raw_prose, q_start, q_end, inner,
            present_char_ids=present_ids, name_patterns=name_patterns, speaker_id=speaker_id,
        ):
            quotes_by_speaker.setdefault(sid, []).append(inner)
    return quotes_by_speaker


def _apply_direct_pov_disclosures(
    updated: dict[str, CharacterStateSnapshot],
    *,
    present_characters: Sequence[CharacterRecord],
    eff_pov: str | None,
    persona_character_id: str | None,
    persona_snapshot: PersonaRecord | None,
    player_revealed_keys: Sequence[str],
    whisper_secret_player_unlocks: Sequence[tuple[str, str, str]],
    turn_id: str,
    get_catalog: Any,
    pov_fallback_catalog: dict[str, tuple[list[str], str | None]],
) -> None:
    pov_catalog = get_catalog(eff_pov) if eff_pov else pov_fallback_catalog
    direct_learned_from = eff_pov or "player"
    mirror_pov_legacy = bool(
        eff_pov is None or persona_character_id is None or eff_pov == persona_character_id
    )
    if player_revealed_keys:
        for ch in present_characters:
            if eff_pov and ch.id == eff_pov:
                continue
            st = updated.get(ch.id)
            if st is None:
                continue
            for key in player_revealed_keys:
                _, label = pov_catalog.get(key, ([], None))
                st, _ = _record_actor_disclosure(
                    st,
                    subject_id=eff_pov,
                    trait_key=key,
                    learned_from=direct_learned_from,
                    turn_id=turn_id,
                    display_label=label,
                    mirror_legacy_persona=mirror_pov_legacy,
                )
            updated[ch.id] = st

    for donor_id, item_id, item_name in whisper_secret_player_unlocks:
        st = updated.get(donor_id)
        if st is None:
            continue
        st, _ = _record_actor_disclosure(
            st,
            subject_id=eff_pov,
            trait_key=item_id,
            learned_from=direct_learned_from,
            turn_id=turn_id,
            display_label=f"Item: {item_name.strip()}"[:200],
            mirror_legacy_persona=mirror_pov_legacy,
        )
        updated[donor_id] = st


def _apply_speaking_npc_disclosures_and_gossip(
    updated: dict[str, CharacterStateSnapshot],
    *,
    src: CharacterRecord,
    src_quotes: Sequence[str],
    src_state: CharacterStateSnapshot,
    listener_ids: Sequence[str],
    legacy_subj: str | None,
    turn_id: str,
    get_catalog: Any,
    gossip_events: list[PersonaGossipEvent],
) -> None:
    for trait_key, (kws, label) in get_catalog(src.id).items():
        snippet = _match_quote_for_secret(src_quotes, trait_key=trait_key, kw_candidates=kws)
        if not snippet:
            continue
        for rec_id in listener_ids:
            if rec_id == src.id:
                continue
            rec_state = updated.get(rec_id)
            if rec_state is None or _actor_already_knows(
                rec_state, subject_id=src.id, trait_key=trait_key, legacy_subject_id=legacy_subj
            ):
                continue
            next_rec, changed = _record_actor_disclosure(
                rec_state, subject_id=src.id, trait_key=trait_key, learned_from=src.id,
                turn_id=turn_id, display_label=label,
                mirror_legacy_persona=bool(legacy_subj and src.id == legacy_subj),
            )
            if changed:
                updated[rec_id] = next_rec

    for subj_id, trait_key in _known_traits_for_actor(src_state, legacy_subject_id=legacy_subj):
        if subj_id == src.id:
            continue
        kws, label = get_catalog(subj_id).get(trait_key, ([], None))
        if label is None:
            prov_entry = (src_state.actor_disclosure_provenance or {}).get(subj_id, {}).get(trait_key)
            if prov_entry is None and legacy_subj and subj_id == legacy_subj:
                prov_entry = (src_state.persona_knowledge_provenance or {}).get(trait_key)
            label = _extract_provenance_display_label(prov_entry)
        if not kws and label:
            clean_lbl = label.split(":", 1)[-1].strip().lower()
            if clean_lbl:
                kws = [clean_lbl]
        if not kws:
            continue
        snippet = _match_quote_for_secret(src_quotes, trait_key=trait_key, kw_candidates=kws)
        if not snippet:
            continue
        for rec_id in listener_ids:
            if rec_id == src.id or rec_id == subj_id:
                continue
            rec_state = updated.get(rec_id)
            if rec_state is None or _actor_already_knows(
                rec_state, subject_id=subj_id, trait_key=trait_key, legacy_subject_id=legacy_subj
            ):
                continue
            next_rec, changed = _record_actor_disclosure(
                rec_state, subject_id=subj_id, trait_key=trait_key, learned_from=src.id,
                turn_id=turn_id, display_label=label,
                mirror_legacy_persona=bool(legacy_subj and subj_id == legacy_subj),
            )
            if changed:
                updated[rec_id] = next_rec
                gossip_events.append(
                    PersonaGossipEvent(
                        source_character_id=src.id, recipient_character_id=rec_id,
                        trait_key=trait_key, verbatim_reference=snippet,
                    )
                )


def apply_generalized_disclosures_and_gossip(
    *,
    turn_id: str,
    raw_prose: str,
    present_characters: Sequence[CharacterRecord],
    all_participants: Sequence[CharacterRecord],
    character_states: dict[str, CharacterStateSnapshot],
    pov_actor_id: str | None,
    persona_character_id: str | None,
    persona_snapshot: PersonaRecord | None,
    current_player_state: PersonaTurnStateSnapshot | None,
    player_revealed_keys: Sequence[str],
    speaker_id: str | None,
    whisper_secret_player_unlocks: Sequence[tuple[str, str, str]] = (),
) -> tuple[dict[str, CharacterStateSnapshot], PersonaTurnStateSnapshot | None, list[PersonaGossipEvent]]:
    """Apply direct POV revelations, speaking NPC self-disclosures, and pairwise gossip propagation."""
    updated = dict(character_states)
    chars_by_id = {c.id: c for c in [*all_participants, *present_characters]}
    eff_pov = (pov_actor_id or "").strip() or (persona_character_id or "").strip() or None
    legacy_subj = (persona_character_id or "").strip() or eff_pov
    gossip_events: list[PersonaGossipEvent] = []
    catalog_cache: dict[str, dict[str, tuple[list[str], str | None]]] = {}

    def _get_catalog(subj_id: str) -> dict[str, tuple[list[str], str | None]]:
        if subj_id not in catalog_cache:
            catalog_cache[subj_id] = _collect_actor_secret_catalog(
                subj_id, chars_by_id=chars_by_id, states_by_id=updated,
                persona_snapshot=persona_snapshot, current_player_state=current_player_state,
                persona_character_id=persona_character_id,
            )
        return catalog_cache[subj_id]

    pov_fallback = _collect_actor_secret_catalog(
        persona_snapshot.id if persona_snapshot else "",
        chars_by_id=chars_by_id, states_by_id=updated, persona_snapshot=persona_snapshot,
        current_player_state=current_player_state, persona_character_id=persona_character_id,
    )
    _apply_direct_pov_disclosures(
        updated, present_characters=present_characters, eff_pov=eff_pov,
        persona_character_id=persona_character_id, persona_snapshot=persona_snapshot,
        player_revealed_keys=player_revealed_keys,
        whisper_secret_player_unlocks=whisper_secret_player_unlocks,
        turn_id=turn_id, get_catalog=_get_catalog, pov_fallback_catalog=pov_fallback,
    )

    present_list = list(present_characters)
    listener_ids = [c.id for c in present_list]
    if eff_pov and eff_pov in updated and eff_pov not in listener_ids:
        listener_ids.append(eff_pov)
    if len(listener_ids) < 2 or not (raw_prose or "").strip():
        return updated, current_player_state, gossip_events

    quotes_by_speaker = _extract_speaker_quotes(raw_prose, present_list, speaker_id)
    if not quotes_by_speaker:
        return updated, current_player_state, gossip_events

    for src in present_list:
        src_quotes = quotes_by_speaker.get(src.id)
        src_state = updated.get(src.id)
        if not src_quotes or src_state is None:
            continue
        _apply_speaking_npc_disclosures_and_gossip(
            updated, src=src, src_quotes=src_quotes, src_state=src_state,
            listener_ids=listener_ids, legacy_subj=legacy_subj, turn_id=turn_id,
            get_catalog=_get_catalog, gossip_events=gossip_events,
        )
    return updated, current_player_state, gossip_events
