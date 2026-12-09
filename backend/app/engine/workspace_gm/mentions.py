"""Role-scoped `@` mention search across saved library assets, config sections, and mechanics."""

from __future__ import annotations

from app.db.repository import CantinaRepository
from app.engine.game_mechanics import list_mechanics_articles, search_mechanics_articles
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
) -> list[WorkspaceGmMentionCandidate]:
    """Return owner-scoped and role-scoped `@` mention candidates for Workspace Neuromancer."""
    query_cf = (q or "").strip().casefold()
    cap = max(1, min(int(limit), 50))
    is_admin = user.role == "admin"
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
        for char in repo.list_characters(owner_id=user.id):
            if _matches(query_cf, char.name, char.tagline, char.species):
                subtitle = char.tagline or char.species or "Character"
                if _add(
                    WorkspaceGmMentionCandidate(
                        kind="character",
                        id=char.id,
                        label=char.name,
                        subtitle=subtitle[:80],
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
