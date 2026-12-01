"""Clerk Scene Staging Engine for World-focused Campaign Starts."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence

from app.config import ModelProfile
from app.engine.llm_client import LLMClient
from app.prompts.defaults import (
    DEFAULT_CLERK_WORLD_START_PLACEMENT_SYSTEM,
)
from app.schemas.character import CharacterRecord
from app.schemas.party import PartyRecord, StartingNpcPartySpec
from app.schemas.world import LocationNode, WorldRecord

logger = logging.getLogger("cybercantina.engine.clerk_placement")


def _sanitize_prompt_label(value: str | None, max_len: int) -> str:
    """Collapse control whitespace and strip prompt-delimiting characters from user strings."""
    if not value:
        return ""
    cleaned = " ".join(str(value).split())
    cleaned = cleaned.replace('"', "'").replace("<", "").replace(">", "")
    return cleaned[:max_len].strip()


def _index_npc_parties_by_member(
    characters: Sequence[CharacterRecord],
    starting_npc_parties: Sequence[StartingNpcPartySpec | PartyRecord] | None,
) -> tuple[dict[str, tuple[str, bool, str | None]], list[tuple[str, list[str], str | None]]]:
    """Build per-member party badges and grouped labels for co-located NPC parties."""
    char_names = {c.id: c.name for c in characters}
    by_member: dict[str, tuple[str, bool, str | None]] = {}
    groups: list[tuple[str, list[str], str | None]] = []
    for idx, party in enumerate(starting_npc_parties or [], start=1):
        mids = [m for m in party.member_ids if m in char_names]
        if len(mids) < 2:
            continue
        leader_id = getattr(party, "leader_id", None) or mids[0]
        party_name = _sanitize_prompt_label(getattr(party, "name", None), 120) or f"Companion Group {idx}"
        shared_goal = _sanitize_prompt_label(getattr(party, "shared_goal", None), 300) or None
        for mid in mids:
            by_member[mid] = (party_name, mid == leader_id, shared_goal)
        groups.append((party_name, [char_names[m] for m in mids], shared_goal))
    return by_member, groups


def build_fallback_placement_prose(
    characters: Sequence[CharacterRecord],
    *,
    party_character_ids: Sequence[str] | None = None,
    starting_npc_parties: Sequence[StartingNpcPartySpec | PartyRecord] | None = None,
) -> str:
    """Deterministic fallback staging prose when Clerk LLM fails or times out."""
    if not characters:
        return ""
    party_set = set(party_character_ids or [])
    npc_by_member, _ = _index_npc_parties_by_member(characters, starting_npc_parties)
    lines: list[str] = []
    for c in characters:
        if c.id in party_set:
            lines.append(f"{c.name} stands close by, arriving alongside you.")
        elif c.id in npc_by_member:
            p_name, is_leader, goal = npc_by_member[c.id]
            role_txt = "leading" if is_leader else "with"
            goal_txt = f" ({goal})" if goal else ""
            lines.append(f"{c.name} is positioned nearby, {role_txt} {p_name}{goal_txt}.")
        else:
            lines.append(f"You see {c.name} nearby.")
    return "\n\n" + "\n".join(lines)


async def generate_clerk_starting_placement(
    *,
    world: WorldRecord,
    location: LocationNode,
    participant_characters: Sequence[CharacterRecord],
    profile: ModelProfile,
    llm_client: LLMClient | None = None,
    prompt_template: str | None = None,
    party_character_ids: Sequence[str] | None = None,
    starting_npc_parties: Sequence[StartingNpcPartySpec | PartyRecord] | None = None,
    timeout_seconds: float = 10.0,
) -> str:
    """Invokes the Clerk LLM (max_tokens=256, temp=0.5) to stage non-user characters.

    Enforces strict anti-dialogue and pure physical placement constraints.
    Returns the generated paragraph (prefixed with '\\n\\n') or a deterministic fallback
    upon timeout or provider error.
    """
    if not participant_characters:
        return ""

    party_set = set(party_character_ids or [])
    npc_by_member, npc_groups = _index_npc_parties_by_member(
        participant_characters, starting_npc_parties
    )
    fallback_text = build_fallback_placement_prose(
        participant_characters,
        party_character_ids=party_character_ids,
        starting_npc_parties=starting_npc_parties,
    )

    char_summaries: list[str] = []
    for c in participant_characters:
        tagline = getattr(c, "tagline", None) or ""
        core_persona = getattr(c, "core_persona", None) or ""
        char_desc = tagline or (core_persona[:120] if core_persona else "")
        if c.id in party_set:
            party_tag = " [In Your Party — arriving alongside the protagonist]"
        elif c.id in npc_by_member:
            p_name, is_leader, goal = npc_by_member[c.id]
            role = "Leader" if is_leader else "Member"
            goal_part = f"; Goal: {goal}" if goal else ""
            party_tag = f' [In NPC Party "{p_name}" — {role}{goal_part}]'
        else:
            party_tag = ""
        char_summaries.append(f"- **{c.name}**{party_tag}: {char_desc}")

    guidance_lines: list[str] = []
    if party_set:
        guidance_lines.append(
            "Characters marked [In Your Party] arrived together with the protagonist rather than as unacquainted locals."
        )
    if npc_groups:
        group_descs = "; ".join(
            f'"{pname}" ({", ".join(mnames)})' for pname, mnames, _ in npc_groups
        )
        guidance_lines.append(
            f"Characters marked [In NPC Party ...] form cohesive pre-existing groups ({group_descs}); stage each group together physically."
        )
    party_guidance = ("\n" + "\n".join(guidance_lines)) if guidance_lines else ""

    system_prompt = (prompt_template or DEFAULT_CLERK_WORLD_START_PLACEMENT_SYSTEM).strip()

    user_prompt = (
        f"=== SETTING CONTEXT ===\n"
        f"World: {world.name} ({world.global_rules.genre} - {world.global_rules.tone})\n"
        f"Location: {location.name}\n"
        f"Location Atmosphere:\n{location.starting_message or location.description}\n\n"
        f"=== CHARACTERS PRESENT IN THE ROOM ===\n"
        + "\n".join(char_summaries)
        + f"{party_guidance}\n\n"
        "=== YOUR TASK ===\n"
        "Write a single descriptive paragraph placing these characters in the room. "
        "Strictly NO dialogue, NO internal thoughts. Begin your response with a double newline."
    )

    client = llm_client or LLMClient()
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]

    try:
        raw_output = await asyncio.wait_for(
            client.complete_text(
                messages,
                profile=profile,
                temperature=0.5,
                max_tokens=256,
            ),
            timeout=timeout_seconds,
        )
        cleaned = (raw_output or "").strip()
        if not cleaned:
            return fallback_text
        return f"\n\n{cleaned}"
    except (asyncio.TimeoutError, asyncio.CancelledError) as exc:
        logger.warning(
            "Clerk starting placement timed out after %.1fs; applying deterministic fallback. (%s)",
            timeout_seconds,
            exc,
        )
        return fallback_text
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "Clerk starting placement failed (%s); applying deterministic fallback.",
            exc,
        )
        return fallback_text
