"""Role-scoped `@` mention search across saved library assets, config sections, and mechanics."""

from __future__ import annotations

from app.db.repository import CantinaRepository
from app.engine.game_mechanics import list_mechanics_articles, search_mechanics_articles
from app.engine.workspace_gm.character_lookup import list_accessible_characters
from app.engine.workspace_gm.config_registry import list_visible_config_sections
from app.schemas.auth import UserProfile
from app.schemas.workspace_gm import (
    WorkspaceGmMentionCandidate,
    WorkspaceGmMentionCategory,
)


def _matches(query_cf: str, *fields: str) -> bool:
    if not query_cf:
        return True
    return any(query_cf in (f or "").casefold() for f in fields)


def search_workspace_gm_mentions(
    repo: CantinaRepository,
    *,
    user: UserProfile,
    category: WorkspaceGmMentionCategory | None = None,
    q: str = "",
    limit: int = 25,
    active_world_id: str | None = None,
) -> list[WorkspaceGmMentionCandidate]:
    """Return owner-scoped and role-scoped `@` mention candidates for Workspace Neuromancer."""
    query_cf = (q or "").strip().casefold()
    cap = max(1, min(int(limit), 50))
    is_admin = user.role == "admin"
    active_wid = (active_world_id or "").strip() or None
    out: list[WorkspaceGmMentionCandidate] = []

    def _add(item: WorkspaceGmMentionCandidate) -> bool:
        out.append(item)
        return len(out) >= cap

    if category in (None, "worlds"):
        for world in repo.list_worlds(owner_id=user.id):
            if _matches(query_cf, world.name, world.global_rules.genre, world.global_rules.tone):
                subtitle = f"{world.global_rules.genre} · {len(world.locations)} locations"
                if _add(
                    WorkspaceGmMentionCandidate(
                        kind="world",
                        id=world.id,
                        label=world.name,
                        subtitle=subtitle,
                    )
                ):
                    return out

    if category in (None, "characters"):
        chars, worlds_by_id = list_accessible_characters(repo, user.id, include_bundled=True)

        def _char_rank(c: object) -> tuple[int, str]:
            scope = getattr(c, "character_scope", "library")
            wid = getattr(c, "world_id", None)
            name_key = str(getattr(c, "name", "") or "").casefold()
            if active_wid:
                if scope == "world_bundled" and wid == active_wid:
                    return (0, name_key)
                if scope != "world_bundled":
                    return (1, name_key)
                return (2, name_key)
            return (0 if scope != "world_bundled" else 1, name_key)

        for char in sorted(chars, key=_char_rank):
            world_obj = worlds_by_id.get(char.world_id) if char.world_id else None
            world_name = world_obj.name if world_obj else ""
            aliases_str = " ".join(char.address_aliases or [])
            if _matches(query_cf, char.name, char.tagline, char.species, aliases_str, world_name):
                subtitle = char.tagline or char.species or "Character"
                badge = (
                    f"World Cast · {world_name}"
                    if char.character_scope == "world_bundled" and world_name
                    else ("World Cast" if char.character_scope == "world_bundled" else None)
                )
                if _add(
                    WorkspaceGmMentionCandidate(
                        kind="character",
                        id=char.id,
                        label=char.name,
                        subtitle=subtitle[:80],
                        badge=badge,
                    )
                ):
                    return out

    if category in (None, "personas"):
        for persona in repo.list_personas(owner_id=user.id):
            if _matches(query_cf, persona.name, persona.tagline, persona.species):
                subtitle = persona.tagline or persona.species or "Persona"
                if _add(
                    WorkspaceGmMentionCandidate(
                        kind="persona",
                        id=persona.id,
                        label=persona.name,
                        subtitle=subtitle[:80],
                    )
                ):
                    return out

    if category in (None, "notes"):
        for note in repo.list_user_notes(user.id):
            title = note.title.strip() or "(Untitled Note)"
            if _matches(query_cf, title, note.content, " ".join(note.tags)):
                subtitle = ", ".join(note.tags[:3]) if note.tags else "Note"
                if _add(
                    WorkspaceGmMentionCandidate(
                        kind="note",
                        id=note.id,
                        label=title,
                        subtitle=subtitle[:80],
                    )
                ):
                    return out

    if category in (None, "settings"):
        for spec in list_visible_config_sections(is_admin=is_admin):
            if _matches(query_cf, spec.id, spec.label, spec.summary):
                if _add(
                    WorkspaceGmMentionCandidate(
                        kind="settings_section",
                        id=spec.id,
                        label=spec.label,
                        subtitle=spec.summary[:80],
                    )
                ):
                    return out

    if category in (None, "mechanics"):
        if query_cf:
            matched = [art for _, art in search_mechanics_articles(query_cf, limit=cap, min_score=1)]
        else:
            matched = list(list_mechanics_articles())
        for art in matched:
            if _add(
                WorkspaceGmMentionCandidate(
                    kind="mechanic",
                    id=art.id,
                    label=art.title,
                    subtitle=art.in_one_line[:80],
                )
            ):
                break

    return out[:cap]
