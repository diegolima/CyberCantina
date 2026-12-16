"""Spoiler-gated `@` mention candidate search for GM Talk."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.db.repository import CantinaRepository
from app.engine.game_mechanics import (
    UMBRELLA_MECHANIC_ID,
    UMBRELLA_MECHANIC_LABEL,
    get_subcategory_map,
    list_mechanics_articles,
    search_mechanics_articles,
)
from app.engine.gm_talk.filtering_and_visibility import (
    _BranchVisibility,
    _collapse_inline,
    _collect_permitted_lore,
    _compute_branch_visibility,
    _container_breadcrumb,
    _lore_badge,
    is_turn_visible_to_gm,
)
from app.engine.parties import get_player_party
from app.schemas.gm import GmMentionCandidate, GmMentionCategory
from app.schemas.turn import CampaignStateBundle


def _parse_turn_number_query(q: str) -> str | None:
    """Extract numeric turn query if user typed e.g. '2', 'turn 2', 'turn2', or 't2'."""
    cleaned = q.strip().lower()
    if not cleaned:
        return None
    if cleaned.isdigit():
        return cleaned
    for prefix in ("turn ", "turn", "t "):
        if cleaned.startswith(prefix):
            rest = cleaned[len(prefix) :].strip()
            if rest.isdigit():
                return rest
    if cleaned.startswith("t") and len(cleaned) > 1 and cleaned[1:].isdigit():
        return cleaned[1:]
    return None


@dataclass
class _MentionSearchAccumulator:
    category: GmMentionCategory | None
    ql: str
    scored: list[tuple[int, int, GmMentionCandidate, str]] = field(default_factory=list)
    seq: int = 0

    def add(self, cand: GmMentionCandidate, extra_search: str = "", boost: int = 0) -> None:
        self.seq += 1
        if self.category and cand.category != self.category:
            return
        if not self.ql:
            self.scored.append((100 + boost, self.seq, cand, extra_search))
            return
        lbl = cand.label.lower()
        hay = f"{lbl} {cand.subtitle.lower()} {cand.badge.lower()} {extra_search.lower()}"
        if self.ql in lbl:
            score = 10 if lbl.startswith(self.ql) else 25
            self.scored.append((score + boost, self.seq, cand, extra_search))
        elif self.ql in hay:
            self.scored.append((50 + boost, self.seq, cand, extra_search))

    def add_exact(self, score: int, cand: GmMentionCandidate) -> None:
        self.seq += 1
        self.scored.append((score, self.seq, cand, ""))


def _collect_character_mentions(
    acc: _MentionSearchAccumulator,
    bundle: CampaignStateBundle,
    vis: _BranchVisibility,
    party_ids: set[str],
    present_ids: set[str],
) -> None:
    persona = bundle.campaign.persona_snapshot
    if vis.is_persona_pov and persona is not None:
        acc.add(
            GmMentionCandidate(
                kind="persona",
                category="characters",
                id=persona.id,
                label=persona.name,
                subtitle=_collapse_inline(persona.tagline or persona.persona_bio or "Player Persona", 72),
                badge="Persona",
            ),
            extra_search=" ".join(persona.tags),
            boost=-5,
        )
    elif vis.pov_actor_id and vis.pov_actor_id in bundle.character_records:
        pov_char = bundle.character_records[vis.pov_actor_id]
        acc.add(
            GmMentionCandidate(
                kind="character",
                category="characters",
                id=pov_char.id,
                label=pov_char.name,
                subtitle=_collapse_inline(pov_char.tagline or pov_char.character_bio or "Active POV Character", 72),
                badge="Active POV",
            ),
            extra_search=f"{pov_char.tagline} {pov_char.core_persona}",
            boost=-5,
        )
    for char in bundle.character_records.values():
        if char.id not in vis.visible_character_ids:
            continue
        tags_bits: list[str] = []
        if char.character_scope == "world_bundled":
            tags_bits.append("World Cast")
        if char.id in party_ids:
            tags_bits.append("In Party")
        if char.id in present_ids:
            tags_bits.append("Present")
        badge = " · ".join(tags_bits) if tags_bits else "Campaign NPC"
        acc.add(
            GmMentionCandidate(
                kind="character",
                category="characters",
                id=char.id,
                label=char.name,
                subtitle=_collapse_inline(char.tagline or char.core_persona, 72),
                badge=badge,
            ),
            extra_search=" ".join([*char.tags, *(char.address_aliases or [])]),
            boost=-3 if char.id in party_ids else (-1 if char.id in present_ids else 0),
        )


def _collect_lore_and_spatial_mentions(
    acc: _MentionSearchAccumulator,
    vis: _BranchVisibility,
    bundle: CampaignStateBundle,
    category: GmMentionCategory | None,
) -> None:
    if category in (None, "lore"):
        for lore, scope_label, _loc_id, _cont_id in _collect_permitted_lore(vis):
            acc.add(
                GmMentionCandidate(
                    kind="lore",
                    category="lore",
                    id=lore.id,
                    label=lore.title,
                    subtitle=_collapse_inline(lore.content, 72),
                    badge=_lore_badge(lore, scope_label, vis),
                ),
                extra_search=" ".join(lore.entity_tags),
            )

    if category in (None, "locations"):
        ordered_locs = sorted(
            vis.loc_by_id.values(),
            key=lambda loc: (
                0 if loc.id == bundle.active_location.id else (1 if loc.is_visited else 2),
                loc.name.lower(),
            ),
        )
        for loc in ordered_locs:
            if not vis.unlock_lore and loc.id not in vis.visited_location_ids:
                continue
            badge = (
                "Current"
                if loc.id == bundle.active_location.id
                else ("Visited" if loc.is_visited else "Unvisited")
            )
            acc.add(
                GmMentionCandidate(
                    kind="location",
                    category="locations",
                    id=loc.id,
                    label=loc.name,
                    subtitle=_collapse_inline(loc.summary or loc.description, 72),
                    badge=badge,
                ),
                extra_search=" ".join(loc.environmental_tags),
                boost=-2 if loc.id == bundle.active_location.id else 0,
            )

    if category in (None, "containers"):
        ordered_conts = sorted(
            vis.cont_by_id.values(),
            key=lambda c: (0 if c.id in vis.active_container_ancestors else 1, c.depth, c.name.lower()),
        )
        for cont in ordered_conts:
            if not vis.unlock_lore and cont.id not in vis.visited_container_ids:
                continue
            crumb = _container_breadcrumb(cont.parent_container_id, vis.cont_by_id)
            subtitle = crumb if crumb else _collapse_inline(cont.description, 72)
            badge = "Current" if cont.id in vis.active_container_ancestors else f"L{cont.depth}"
            acc.add(
                GmMentionCandidate(
                    kind="container",
                    category="containers",
                    id=cont.id,
                    label=cont.name,
                    subtitle=subtitle,
                    badge=badge,
                ),
                extra_search=" ".join(cont.environmental_tags),
            )


def _collect_turn_mentions(
    acc: _MentionSearchAccumulator,
    bundle: CampaignStateBundle,
    turn_digits: str | None,
    vis: _BranchVisibility | None = None,
) -> None:
    for turn in reversed(bundle.active_branch_turns):
        if vis is not None and not is_turn_visible_to_gm(turn, vis):
            continue
        turn_num = str(turn.depth_index)
        label = f"Turn {turn.depth_index}"
        preview_src = turn.user_note or turn.user_message or turn.raw_prose or "Opening Scene"
        subtitle = _collapse_inline(preview_src, 72)
        badge = "Bookmarked" if turn.is_bookmarked else (turn.world_snapshot.world_timestamp or "")
        cand = GmMentionCandidate(
            kind="turn",
            category="turns",
            id=turn.id,
            label=label,
            subtitle=subtitle,
            badge=badge,
        )
        if not acc.ql:
            acc.add(cand)
            continue
        if turn_digits is not None:
            if turn_num == turn_digits:
                acc.add_exact(1, cand)
                continue
            if turn_num.startswith(turn_digits):
                acc.add_exact(8, cand)
                continue
        acc.add(cand, extra_search=f"{turn.user_message} {turn.raw_prose} {turn.user_note or ''}")


def _parse_chapter_number_query(q: str) -> str | None:
    """Extract numeric chapter query if user typed e.g. '2', 'chapter 2', 'ch2', or 'ch 2'."""
    cleaned = q.strip().lower()
    if not cleaned:
        return None
    if cleaned.isdigit():
        return cleaned
    for prefix in ("chapter ", "chapter", "ch ", "ch"):
        if cleaned.startswith(prefix):
            rest = cleaned[len(prefix) :].strip()
            if rest.isdigit():
                return rest
    return None


def _collect_chapter_mentions(
    acc: _MentionSearchAccumulator,
    bundle: CampaignStateBundle,
    chapter_digits: str | None,
) -> None:
    for ch in bundle.chapters or []:
        ch_num = str(ch.chapter_number)
        title = (ch.title or "").strip() or f"Chapter {ch.chapter_number}"
        summary_snippet = _collapse_inline(ch.summary or "", 56)
        subtitle = f"{title} — {summary_snippet}" if summary_snippet and title != summary_snippet else title
        badge = f"Turns #{ch.start_turn_depth}–#{ch.end_turn_depth}"
        if ch.status != "ready":
            badge = f"{badge} · {ch.status}"
        cand = GmMentionCandidate(
            kind="chapter",
            category="chapters",
            id=ch.id,
            label=f"Chapter {ch.chapter_number}",
            subtitle=_collapse_inline(subtitle, 72),
            badge=badge,
        )
        if not acc.ql:
            acc.add(cand)
            continue
        if chapter_digits is not None:
            if ch_num == chapter_digits:
                acc.add_exact(1, cand)
                continue
            if ch_num.startswith(chapter_digits):
                acc.add_exact(8, cand)
                continue
        acc.add(cand, extra_search=f"{ch.title} {ch.summary} chapter {ch.chapter_number}")


def _collect_mechanics_mentions(
    acc: _MentionSearchAccumulator,
    category: GmMentionCategory | None,
) -> None:
    ql = acc.ql
    if category == "mechanics":
        subcat_map = get_subcategory_map()
        include_umbrella = not ql or ql in (
            "all",
            "any",
            "rule",
            "rules",
            "mech",
            "mecha",
            "mechan",
            "mechani",
            "mechanic",
            "mechanics",
        )
        if include_umbrella:
            acc.add_exact(
                0,
                GmMentionCandidate(
                    kind="mechanic",
                    category="mechanics",
                    id=UMBRELLA_MECHANIC_ID,
                    label=UMBRELLA_MECHANIC_LABEL,
                    subtitle="Let Neuromancer search all CyberCantina game rules",
                    badge="All Rules",
                ),
            )
        if not ql:
            for art in list_mechanics_articles():
                sub = subcat_map.get(art.subcategory_id)
                acc.add_exact(
                    100,
                    GmMentionCandidate(
                        kind="mechanic",
                        category="mechanics",
                        id=art.id,
                        label=art.title,
                        subtitle=_collapse_inline(art.in_one_line, 72),
                        badge=sub.short_label if sub else art.subcategory_id,
                    ),
                )
        else:
            rank_by_id = {
                art.id: rank_score
                for rank_score, art in search_mechanics_articles(ql, limit=50, min_score=1)
            }
            for art in list_mechanics_articles():
                sub = subcat_map.get(art.subcategory_id)
                sub_short = sub.short_label if sub else art.subcategory_id
                sub_full = sub.label if sub else art.subcategory_id
                rank_score = rank_by_id.get(art.id, 0)
                if rank_score > 0:
                    sort_key = max(1, 100 - min(99, rank_score))
                else:
                    hay = (
                        f"{art.id} {art.title} {art.short_title or ''} "
                        f"{sub_full} {' '.join(art.keywords)} {art.in_one_line}"
                    ).lower()
                    if ql not in hay:
                        continue
                    sort_key = 120
                acc.add_exact(
                    sort_key,
                    GmMentionCandidate(
                        kind="mechanic",
                        category="mechanics",
                        id=art.id,
                        label=art.title,
                        subtitle=_collapse_inline(art.in_one_line, 72),
                        badge=sub_short,
                    ),
                )
    elif category is None and ql and len(ql) >= 4 and "mechanics".startswith(ql):
        acc.add_exact(
            5,
            GmMentionCandidate(
                kind="mechanic",
                category="mechanics",
                id=UMBRELLA_MECHANIC_ID,
                label=UMBRELLA_MECHANIC_LABEL,
                subtitle="Enable CyberCantina game rules lookup for this question",
                badge="All Rules",
            ),
        )


def search_gm_mentions(
    repo: CantinaRepository,
    campaign_id: str,
    owner_id: str,
    *,
    category: GmMentionCategory | None = None,
    q: str = "",
    limit: int = 25,
) -> list[GmMentionCandidate]:
    """Return active-branch, spoiler-gated `@` mention candidates for GM Talk."""
    bundle = repo.get_campaign_state_bundle(campaign_id, owner_id=owner_id)
    vis = _compute_branch_visibility(bundle)
    ql = (q or "").strip().lower()
    turn_digits = _parse_turn_number_query(ql) if ql else None
    chapter_digits = _parse_chapter_number_query(ql) if ql else None

    player_party = get_player_party(
        bundle.current_world_snapshot.parties or [],
        player_actor_id=vis.pov_actor_id,
        persona_character_id=vis.persona_character_id if vis.is_persona_pov else None,
    )
    party_ids = set(player_party.member_ids) if player_party else set()
    present_ids = set(bundle.present_character_ids or [])

    acc = _MentionSearchAccumulator(category=category, ql=ql)
    if category in (None, "characters"):
        _collect_character_mentions(acc, bundle, vis, party_ids, present_ids)
    _collect_lore_and_spatial_mentions(acc, vis, bundle, category)
    if category in (None, "turns"):
        _collect_turn_mentions(acc, bundle, turn_digits, vis)
    if category in (None, "chapters"):
        _collect_chapter_mentions(acc, bundle, chapter_digits)
    _collect_mechanics_mentions(acc, category)

    acc.scored.sort(key=lambda item: (item[0], item[1]))
    return [item[2] for item in acc.scored[:limit]]
