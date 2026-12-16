"""Parsing and validation for `/party` slash commands and PartyActionSpec requests."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import re

from app.engine.parties.lifecycle import get_player_party
from app.schemas.character import CharacterRecord
from app.schemas.actor_identity import is_controlled_actor
from app.schemas.party import PartyActionSpec, PartyRecord


def is_party_slash_command(raw_text: str) -> bool:
    """Return True if raw_text begins with /party (standalone or with arguments)."""
    trimmed = (raw_text or "").strip()
    return bool(re.match(r"^/party(?=\s|$)", trimmed, flags=re.IGNORECASE))


def _match_at_target_prefix(
    body_after_at: str,
    characters: Sequence[CharacterRecord],
) -> tuple[CharacterRecord | None, str, str | None]:
    """Match the longest character name (or unambiguous first name) after '@'."""
    candidates_sorted = sorted(
        characters,
        key=lambda c: len(c.name.strip()),
        reverse=True,
    )
    body_low = body_after_at.lower()

    for ch in candidates_sorted:
        cname = ch.name.strip()
        if not cname:
            continue
        clen = len(cname)
        if body_low.startswith(cname.lower()):
            if clen == len(body_after_at) or (
                body_after_at[clen].isspace() or body_after_at[clen] in ",;:"
            ):
                rest = body_after_at[clen:].lstrip(" ,;:\t")
                return ch, rest, None

    tok_match = re.match(r"^([^\s,;:@]+)(.*)$", body_after_at, flags=re.DOTALL)
    token = tok_match.group(1) if tok_match else ""
    rest_after_token = (tok_match.group(2) if tok_match else "").lstrip(" ,;:\t")
    token_low = token.lower()
    if token_low:
        first_matches = [
            ch
            for ch in characters
            if ch.name.strip().split()
            and ch.name.strip().split()[0].lower() == token_low
        ]
        if len(first_matches) == 1:
            return first_matches[0], rest_after_token, None
        if len(first_matches) > 1:
            names_list = ", ".join(c.name for c in first_matches)
            return (
                None,
                "",
                f"Ambiguous character name '@{token}' (matches {names_list}); use the full @Full Name.",
            )

    bad_label = token or body_after_at.split()[0] if body_after_at.strip() else ""
    return (
        None,
        "",
        f"Unknown character '@{bad_label}' — use @ autocomplete to pick an exact character.",
    )


def _extract_chained_at_targets(
    body: str,
    characters: Sequence[CharacterRecord],
) -> tuple[list[CharacterRecord], str | None, str | None]:
    """Consume consecutive leading @Character mentions and return (targets, trailing_msg, error)."""
    targets: list[CharacterRecord] = []
    seen_ids: set[str] = set()
    cursor = body.lstrip()

    while cursor.startswith("@"):
        matched, rest, err = _match_at_target_prefix(cursor[1:], characters)
        if err is not None:
            return [], None, err
        assert matched is not None
        if matched.id not in seen_ids:
            seen_ids.add(matched.id)
            targets.append(matched)
        cursor = rest.lstrip()

    trailing = cursor.strip() or None
    return targets, trailing, None


def parse_party_slash_command(
    raw_text: str,
    *,
    all_characters: Sequence[CharacterRecord],
    present_character_ids: set[str],
    active_parties: Sequence[PartyRecord],
    location_name_by_id: Mapping[str, str] | None = None,
    char_locations: Mapping[str, str] | None = None,
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> tuple[PartyActionSpec | None, str | None]:
    """Parse /party commands strictly without falling back to invite-all on bad targets."""
    if not is_party_slash_command(raw_text):
        return None, None

    trimmed = raw_text.strip()
    after_cmd = trimmed[len("/party") :].lstrip()
    player_party = get_player_party(
        active_parties,
        player_actor_id=player_actor_id,
        persona_character_id=persona_character_id,
    )
    party_member_ids = (
        {
            m
            for m in player_party.member_ids
            if not is_controlled_actor(
                m,
                active_pov_actor_id=player_actor_id,
                persona_character_id=persona_character_id,
            )
        }
        if player_party
        else set()
    )

    if not after_cmd:
        eligible = [cid for cid in present_character_ids if cid not in party_member_ids]
        if not present_character_ids:
            return None, "No characters are present in this location to invite."
        if not eligible:
            return None, "Everyone present in this location is already in your party."
        return PartyActionSpec(kind="invite", target_character_ids=eligible, source="slash_command"), None

    sub_match = re.match(r"^(leave|kick|disband|invite)(?=\s|$)(.*)$", after_cmd, flags=re.I | re.DOTALL)
    sub_cmd = sub_match.group(1).lower() if sub_match else "invite"
    rest_body = sub_match.group(2).lstrip() if sub_match else after_cmd

    if sub_cmd == "leave":
        if player_party is None:
            return None, "You are not currently in a party."
        return PartyActionSpec(
            kind="leave", target_character_ids=[], message=rest_body.strip() or None, source="slash_command"
        ), None

    if sub_cmd == "disband":
        if player_party is None:
            return None, "You are not currently in a party."
        return PartyActionSpec(
            kind="disband", target_character_ids=[], message=rest_body.strip() or None, source="slash_command"
        ), None

    if sub_cmd == "kick":
        if player_party is None:
            return None, "You are not currently in a party."
        if not rest_body.startswith("@"):
            return None, "Specify which companion to remove using /party kick @Character Name."
        targets, trailing_msg, err = _extract_chained_at_targets(rest_body, all_characters)
        if err is not None:
            return None, err
        if not targets:
            return None, "Specify at least one @Character Name to remove from your party."
        for ch in targets:
            if ch.id not in party_member_ids:
                return None, f"{ch.name} is not currently in your party."
        return (
            PartyActionSpec(
                kind="kick",
                target_character_ids=[ch.id for ch in targets],
                message=trailing_msg,
                source="slash_command",
            ),
            None,
        )

    if not rest_body:
        eligible = [cid for cid in present_character_ids if cid not in party_member_ids]
        if not present_character_ids:
            return None, "No characters are present in this location to invite."
        if not eligible:
            return None, "Everyone present in this location is already in your party."
        return PartyActionSpec(kind="invite", target_character_ids=eligible, source="slash_command"), None

    if rest_body.startswith("@"):
        targets, trailing_msg, err = _extract_chained_at_targets(rest_body, all_characters)
        if err is not None:
            return None, err
        if not targets:
            return None, "Specify a valid @Character Name to invite."
        for ch in targets:
            if ch.id in party_member_ids:
                return None, f"{ch.name} is already in your party."
            if ch.id not in present_character_ids:
                loc_id = (char_locations or {}).get(ch.id)
                loc_label = (location_name_by_id or {}).get(loc_id, "") if loc_id else ""
                loc_suffix = f" (currently in {loc_label})" if loc_label else ""
                return None, f"{ch.name} is not present in this location{loc_suffix} to invite."
        return (
            PartyActionSpec(
                kind="invite",
                target_character_ids=[ch.id for ch in targets],
                message=trailing_msg,
                source="slash_command",
            ),
            None,
        )

    eligible = [cid for cid in present_character_ids if cid not in party_member_ids]
    if not present_character_ids:
        return None, "No characters are present in this location to invite."
    if not eligible:
        return None, "Everyone present in this location is already in your party."
    return (
        PartyActionSpec(
            kind="invite",
            target_character_ids=eligible,
            message=rest_body.strip() or None,
            source="slash_command",
        ),
        None,
    )


def validate_party_action(
    action: PartyActionSpec,
    *,
    all_characters: Sequence[CharacterRecord],
    present_character_ids: set[str],
    active_parties: Sequence[PartyRecord],
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> PartyActionSpec:
    """Validate and normalize an explicit PartyActionSpec against live room and party state."""
    char_by_id = {c.id: c for c in all_characters}
    player_party = get_player_party(
        active_parties,
        player_actor_id=player_actor_id,
        persona_character_id=persona_character_id,
    )
    party_member_ids = (
        {
            m
            for m in player_party.member_ids
            if not is_controlled_actor(
                m,
                active_pov_actor_id=player_actor_id,
                persona_character_id=persona_character_id,
            )
        }
        if player_party
        else set()
    )

    if action.kind in ("leave", "disband"):
        if player_party is None:
            raise ValueError("You are not currently in a party.")
        return action.model_copy(update={"target_character_ids": []})

    if action.kind == "kick":
        if player_party is None:
            raise ValueError("You are not currently in a party.")
        if not action.target_character_ids:
            raise ValueError("Specify at least one party member to remove.")
        for tid in action.target_character_ids:
            if tid not in party_member_ids:
                label = char_by_id[tid].name if tid in char_by_id else tid
                raise ValueError(f"{label} is not currently in your party.")
        return action

    if action.target_character_ids:
        for tid in action.target_character_ids:
            if tid not in char_by_id:
                raise ValueError(f"Unknown campaign character '{tid}'.")
            if tid in party_member_ids:
                raise ValueError(f"{char_by_id[tid].name} is already in your party.")
            if tid not in present_character_ids:
                raise ValueError(f"{char_by_id[tid].name} is not present in this location.")
        return action

    eligible = [c.id for c in all_characters if c.id in present_character_ids and c.id not in party_member_ids]
    if not eligible:
        if not present_character_ids:
            raise ValueError("No characters are present in this location to invite.")
        raise ValueError("Everyone present in this location is already in your party.")
    return action.model_copy(update={"target_character_ids": eligible})


def synthesize_party_action_message(
    action: PartyActionSpec,
    name_map: Mapping[str, str] | None = None,
) -> str:
    """Build a concise user-facing turn message summarizing a /party command or modal action."""
    names = name_map or {}
    target_labels = [names.get(cid, cid) for cid in action.target_character_ids]
    pitch = f" — \"{action.message}\"" if action.message else ""

    if action.kind == "invite":
        if target_labels:
            return f"[Party Invite to {', '.join(target_labels)}]{pitch}"
        return f"[Party Invite to everyone here]{pitch}"
    if action.kind == "leave":
        return f"[Leave Party]{pitch}"
    if action.kind == "kick":
        who = ", ".join(target_labels) if target_labels else "companion"
        return f"[Dismissed {who} from Party]{pitch}"
    return f"[Disband Party]{pitch}"
