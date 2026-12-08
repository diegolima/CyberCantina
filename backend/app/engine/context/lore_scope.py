"""Token budget estimation, actor context ceilings, working windows, container chains, and lore scoping."""

from __future__ import annotations

import logging
import math
import re

from app.config import (
    ModelProfile,
    settings,
)
from app.engine.movement import get_in_transit_character_ids
from app.schemas.character import (
    CharacterJoinMetadata,
)
from app.schemas.turn import (
    EpisodicChunkRecord,
    PreTurnAnalysis,
    TurnNodeRecord,
)
from app.schemas.world import (
    LocationContainer,
    LocationNode,
    LocationProp,
    LoreNode,
    NeighborLocationView,
    WorldRecord,
)
from collections.abc import (
    Mapping,
    Sequence,
)
from typing import Any

_WORD_TOKEN_RE = re.compile(r"[a-z0-9]{3,}")


logger = logging.getLogger("cybercantina.engine.phase2_context")


_CHAT_MSG_OVERHEAD_TOKENS = 12


_PROMPT_SAFETY_MARGIN_TOKENS = 256


def estimate_text_tokens(text: str) -> int:
    """Conservative char-based token estimate (~3.3 chars/token) without a model-specific BPE tokenizer."""
    if not text:
        return 0
    return max(1, math.ceil(len(text) / 3.3))


def estimate_messages_tokens(messages: Sequence[Mapping[str, str]]) -> int:
    """Estimate prompt tokens across chat messages including per-message framing overhead."""
    return sum(
        estimate_text_tokens(m.get("content", "")) + _CHAT_MSG_OVERHEAD_TOKENS
        for m in messages
    )


def _lookup_openai_compat_context_length(
    endpoint: Any,
    model_name: str,
    *,
    provider_store: Any = None,
) -> int | None:
    """Resolve model context_length from OpenRouter catalog, live probe cache, or persisted provider cache."""
    effective_model = (model_name or "").strip()
    if not effective_model:
        return None
    if getattr(endpoint, "type", None) == "openrouter":
        from app.providers.openrouter_catalog import openrouter_catalog_service

        for m in openrouter_catalog_service.get_cached_models_sync():
            if m.name == effective_model and m.context_length and m.context_length > 0:
                return int(m.context_length)
    from app.providers.probe import probe_service

    provider_id = getattr(endpoint, "provider_id", None)
    cached_ctx = probe_service.get_cached_model_context_length(provider_id, effective_model)
    if cached_ctx and cached_ctx > 0:
        return int(cached_ctx)
    if provider_store is not None and provider_id:
        try:
            record = provider_store.get(provider_id)
        except Exception:  # noqa: BLE001
            record = None
        if record is not None:
            for m in getattr(record, "cached_models", None) or []:
                if m.name == effective_model and m.context_length and m.context_length > 0:
                    return int(m.context_length)
    return None


DEFAULT_OPENAI_COMPAT_SAFETY_CEILING: int = 65_536


def resolve_actor_context_ceiling(
    actor_profile: ModelProfile,
    *,
    provider_store: Any = None,
) -> tuple[int | None, int]:
    """Return (max_context_tokens, reserved_output_tokens) for Ollama/WebGPU and OpenAI-compat models."""
    reserved_out = int(getattr(actor_profile, "max_tokens", 0) or 0)
    endpoint = getattr(actor_profile, "resolved", None)
    if endpoint is not None:
        from app.providers.openai_compat import is_openai_compat_provider
        from app.providers.probe import probe_service

        is_compat_ollama = (
            endpoint.type == "ollama"
            and probe_service.get_cached_protocol(endpoint.provider_id) == "openai_compat"
        )
        if is_openai_compat_provider(endpoint.type) or is_compat_ollama:
            probed_ctx = _lookup_openai_compat_context_length(
                endpoint,
                getattr(actor_profile, "model", ""),
                provider_store=provider_store,
            )
            if probed_ctx is not None and probed_ctx > 0:
                return probed_ctx, reserved_out
            return DEFAULT_OPENAI_COMPAT_SAFETY_CEILING, reserved_out

    ctx = getattr(actor_profile, "context_size", None)
    if ctx is None:
        return None, 0
    if endpoint is not None and endpoint.type == "webgpu":
        from app.providers.webgpu_catalog import get_webgpu_max_context

        clamped = min(int(ctx), get_webgpu_max_context(getattr(actor_profile, "model", None)))
        return clamped, reserved_out
    return int(ctx), reserved_out


_DISCOVERY_CHECK_STEMS = (
    "search",
    "investigat",
    "inspect",
    "examin",
    "perceiv",
    "percept",
    "spot",
    "notice",
    "scan",
    "hack",
    "intrusion",
    "decrypt",
    "lockpick",
    "pick",
    "pry",
    "sweep",
    "snoop",
    "uncover",
    "find",
    "look",
    "listen",
    "eavesdrop",
    "sense",
    "probe",
    "check",
)


def _tag_matches_text(tag: str, text_lower: str) -> bool:
    cleaned = tag.strip().lower()
    if len(cleaned) < 2 or not text_lower:
        return False
    pattern = r"(?<![a-z0-9])" + re.escape(cleaned) + r"(?![a-z0-9])"
    return bool(re.search(pattern, text_lower))


_LORE_OVERLAP_STOPWORDS = {
    "the",
    "and",
    "for",
    "from",
    "with",
    "into",
    "over",
    "under",
    "this",
    "that",
    "these",
    "those",
    "about",
    "after",
    "before",
    "during",
    "between",
    "through",
    "around",
    "was",
    "were",
    "been",
    "being",
    "have",
    "has",
    "had",
    "having",
    "their",
    "there",
    "they",
    "them",
    "her",
    "his",
    "its",
    "she",
    "him",
    "you",
    "your",
    "who",
    "whom",
    "which",
    "what",
    "when",
    "where",
    "while",
    "only",
    "very",
    "just",
    "still",
    "some",
    "more",
    "most",
    "such",
    "than",
    "then",
    "also",
    "item",
    "items",
    "worn",
    "carried",
    "equipped",
}


_ITEM_SIGNAL_ADJECTIVES = {
    "old",
    "new",
    "worn",
    "dark",
    "light",
    "heavy",
    "small",
    "large",
    "tiny",
    "black",
    "white",
    "red",
    "blue",
    "green",
    "silver",
    "gold",
    "golden",
    "brass",
    "iron",
    "steel",
    "copper",
    "wooden",
    "leather",
    "cloth",
    "tarnished",
    "rusted",
    "rusty",
    "broken",
    "cracked",
    "damaged",
    "polished",
    "ornate",
    "ancient",
    "weathered",
    "faded",
    "stained",
    "concealed",
    "hidden",
    "spare",
    "standard",
    "custom",
    "modified",
    "battered",
    "scratched",
}


def was_character_present_on_turn(turn: TurnNodeRecord, character_id: str) -> bool:
    """Return True if character_id was present in the turn's active_location (or was the speaker)."""
    if turn.actor_id == character_id:
        return True
    in_transit_ids = get_in_transit_character_ids(
        turn.world_snapshot.parties,
        turn.character_states,
    )
    if character_id in in_transit_ids:
        return False
    if turn.character_states and character_id in turn.character_states:
        return (
            turn.character_states[character_id].current_location_id
            == turn.world_snapshot.active_location_id
        )
    if turn.character_state.character_id == character_id:
        return turn.character_state.current_location_id == turn.world_snapshot.active_location_id
    return False


def did_character_witness_turn(
    turn: TurnNodeRecord,
    character_id: str,
    join_meta: CharacterJoinMetadata | None = None,
) -> bool:
    """Return True if character_id witnessed turn, honoring mid-campaign join cutoffs."""
    if join_meta is None:
        return was_character_present_on_turn(turn, character_id)
    if join_meta.entry_mode == "arrived":
        if turn.depth_index <= join_meta.joined_at_depth:
            return False
        return was_character_present_on_turn(turn, character_id)
    # entry_mode == "present_for_stay"
    if turn.depth_index > join_meta.joined_at_depth:
        return was_character_present_on_turn(turn, character_id)
    if (
        join_meta.witness_from_depth is not None
        and join_meta.witness_from_depth <= turn.depth_index <= join_meta.joined_at_depth
    ):
        return (
            turn.actor_id != "__arrival__"
            and turn.world_snapshot.active_location_id == join_meta.join_location_id
        )
    return False


def did_character_witness_chunk(
    chunk: EpisodicChunkRecord,
    character_id: str,
    branch_turns: Sequence[TurnNodeRecord],
    join_meta: CharacterJoinMetadata | None = None,
) -> bool:
    """Return True if character_id witnessed a sealed episodic chunk without straddling leaks."""
    wids = getattr(chunk, "witness_character_ids", None) or []
    if join_meta is None:
        if wids:
            return character_id in wids
        return any(
            chunk.start_turn_depth <= t.depth_index <= chunk.end_turn_depth
            and was_character_present_on_turn(t, character_id)
            for t in branch_turns
        )
    if join_meta.entry_mode == "arrived":
        if chunk.start_turn_depth <= join_meta.joined_at_depth:
            return False
        if wids:
            return character_id in wids
        return any(
            chunk.start_turn_depth <= t.depth_index <= chunk.end_turn_depth
            and did_character_witness_turn(t, character_id, join_meta)
            for t in branch_turns
        )
    # entry_mode == "present_for_stay"
    if chunk.end_turn_depth <= join_meta.joined_at_depth:
        return (
            join_meta.witness_from_depth is not None
            and chunk.start_turn_depth >= join_meta.witness_from_depth
        )
    if (
        join_meta.witness_from_depth is not None
        and chunk.start_turn_depth < join_meta.witness_from_depth
    ):
        return False
    if wids:
        return character_id in wids
    return any(
        chunk.start_turn_depth <= t.depth_index <= chunk.end_turn_depth
        and did_character_witness_turn(t, character_id, join_meta)
        for t in branch_turns
    )


def get_character_working_window(
    branch_turns: list[TurnNodeRecord],
    episodic_chunks: list[EpisodicChunkRecord],
    *,
    character_id: str | None = None,
    is_narrator: bool = False,
    working_memory_turns: int | None = None,
    join_meta: CharacterJoinMetadata | None = None,
) -> list[TurnNodeRecord]:
    """Return the exact slice of unsummarized turns present in Zone 3 Working Memory."""
    max_summarized_depth = max((c.end_turn_depth for c in episodic_chunks), default=-1)
    unsummarized_turns = [
        t
        for t in branch_turns
        if t.depth_index > max_summarized_depth
        and (
            is_narrator
            or not character_id
            or did_character_witness_turn(t, character_id, join_meta)
        )
    ]
    wm_limit = (
        working_memory_turns
        if working_memory_turns is not None
        else settings.memory_config.working_memory_turns
    )
    return unsummarized_turns[-wm_limit:]


def is_lore_substantively_in_working_window(
    lore_text: str,
    working_window: list[TurnNodeRecord],
    *,
    overlap_threshold: float = 0.60,
) -> bool:
    """Return True if the substantive content of lore_text is already present in Zone 3."""
    clean_lore = re.sub(r"\s+", " ", (lore_text or "").strip().lower())
    if not clean_lore or not working_window:
        return False

    window_corpus = "\n".join(
        f"{t.user_message}\n{t.raw_prose}" for t in working_window
    ).lower()
    if not window_corpus.strip():
        return False

    if len(clean_lore) >= 12 and clean_lore in window_corpus:
        return True

    lore_tokens = {
        tok
        for tok in _WORD_TOKEN_RE.findall(clean_lore)
        if tok not in _LORE_OVERLAP_STOPWORDS
    }
    if not lore_tokens:
        return False

    window_tokens = set(_WORD_TOKEN_RE.findall(window_corpus))
    matched_count = len(lore_tokens & window_tokens)
    return (matched_count / len(lore_tokens)) >= overlap_threshold


def _select_scoped_lore_for_turn(
    lore_nodes: Sequence[LoreNode],
    *,
    user_message: str = "",
    pre_turn: PreTurnAnalysis | None = None,
    narrator_directive: str | None = None,
    max_ambient_entries: int = 5,
) -> list[LoreNode]:
    """Shared scorer & hard Python secret gate for location_lore and Level 1 container_lore."""
    if not lore_nodes:
        return []

    ambient_entries = [n for n in lore_nodes if n.category != "secret"]
    secret_entries = [n for n in lore_nodes if n.category == "secret"]

    mentioned = list(pre_turn.mentioned_entities) if pre_turn else []
    queries = list(pre_turn.memory_search_queries) if pre_turn else []
    combined_signal = " ".join(
        part for part in [user_message, narrator_directive or "", *mentioned, *queries] if part
    ).lower()
    signal_tokens = set(_WORD_TOKEN_RE.findall(combined_signal))

    scored_ambient: list[tuple[int, int, LoreNode]] = []
    for idx, entry in enumerate(ambient_entries):
        score = 0
        for tag in entry.entity_tags:
            if _tag_matches_text(tag, combined_signal):
                score += 10
        entry_tokens = set(
            _WORD_TOKEN_RE.findall(
                f"{entry.title} {' '.join(entry.entity_tags)} {entry.content}".lower()
            )
        )
        score += len(signal_tokens & entry_tokens)
        scored_ambient.append((score, -idx, entry))

    scored_ambient.sort(key=lambda item: (item[0], item[1]), reverse=True)
    selected_ambient_set = {id(item[2]) for item in scored_ambient[: max(0, max_ambient_entries)]}
    selected: list[LoreNode] = [
        entry for entry in ambient_entries if id(entry) in selected_ambient_set
    ]

    if not secret_entries:
        return selected

    # Evaluate roll outcomes for hard secret gating
    all_rolls = []
    if pre_turn is not None:
        if pre_turn.character_rolls:
            all_rolls.extend(pre_turn.character_rolls.values())
        elif pre_turn.resolved_roll is not None:
            all_rolls.append(pre_turn.resolved_roll)

    succeeding_rolls = [
        r for r in all_rolls if r.outcome_tier in ("Clean Success", "Critical Success")
    ]
    has_only_failed_rolls = bool(all_rolls) and not succeeding_rolls

    has_discovery_roll_success = False
    roll_signal_lower = ""
    if succeeding_rolls:
        roll_signal_lower = " ".join(
            f"{r.action_description} {r.skill_or_approach}" for r in succeeding_rolls
        ).lower()
        combined_roll_context = f"{roll_signal_lower} {(user_message or '').lower()}"
        has_discovery_roll_success = bool(pre_turn and pre_turn.is_search_action) or any(
            stem in combined_roll_context for stem in _DISCOVERY_CHECK_STEMS
        )

    user_and_mentioned_lower = " ".join(
        part for part in [user_message, *mentioned] if part
    ).lower()
    directive_lower = (narrator_directive or "").lower()

    for secret in secret_entries:
        # Explicit narrator directive mentioning a secret tag always unlocks it for narrator scenes
        if directive_lower and any(
            _tag_matches_text(tag, directive_lower) for tag in secret.entity_tags
        ):
            selected.append(secret)
            continue

        # Never leak secrets on turns where a mechanical check occurred and failed
        if has_only_failed_rolls:
            continue

        # Unlock on Clean/Critical Success discovery roll or roll matching secret tags
        if succeeding_rolls:
            if has_discovery_roll_success or any(
                _tag_matches_text(tag, roll_signal_lower) for tag in secret.entity_tags
            ):
                selected.append(secret)
                continue

        # Unlock on direct uncontested keyword mention in player message / mentioned entities
        if user_and_mentioned_lower and any(
            _tag_matches_text(tag, user_and_mentioned_lower) for tag in secret.entity_tags
        ):
            selected.append(secret)

    return selected


_EDGE_DISCOVERY_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "from",
        "with",
        "into",
        "back",
        "way",
        "door",
        "passage",
        "return",
        "path",
        "route",
        "corridor",
        "hallway",
        "exit",
    }
)


def _extract_secret_edge_keywords(nb: NeighborLocationView) -> list[str]:
    """Build match phrases/tokens from a secret link's obstacles, direction label, and destination name."""
    keywords: list[str] = []
    seen: set[str] = set()
    for obs in nb.obstacles or []:
        phrase = obs.strip().lower()
        if phrase and phrase not in seen:
            seen.add(phrase)
            keywords.append(phrase)
    for tok in _WORD_TOKEN_RE.findall(
        f"{nb.direction_label} {nb.destination.name}".lower()
    ):
        if len(tok) >= 4 and tok not in _EDGE_DISCOVERY_STOPWORDS and tok not in seen:
            seen.add(tok)
            keywords.append(tok)
    return keywords


def select_newly_discovered_secret_edges(
    undiscovered_secret_neighbors: Sequence[NeighborLocationView],
    *,
    user_message: str = "",
    pre_turn: PreTurnAnalysis | None = None,
    dice_mode: str = "auto",
    narrator_directive: str | None = None,
) -> list[NeighborLocationView]:
    """Select secret links uncovered this turn via discovery/keyword rolls or diceless search intent."""
    if not undiscovered_secret_neighbors:
        return []

    all_rolls = []
    if pre_turn is not None:
        if pre_turn.character_rolls:
            all_rolls.extend(pre_turn.character_rolls.values())
        elif pre_turn.resolved_roll is not None:
            all_rolls.append(pre_turn.resolved_roll)

    succeeding_rolls = [
        r for r in all_rolls if r.outcome_tier in ("Clean Success", "Critical Success")
    ]
    has_only_failed_rolls = bool(all_rolls) and not succeeding_rolls

    user_lower = (user_message or "").lower()
    directive_lower = (narrator_directive or "").lower()
    roll_signal_lower = ""
    has_discovery_roll_success = False
    if succeeding_rolls:
        roll_signal_lower = " ".join(
            f"{r.action_description} {r.skill_or_approach}" for r in succeeding_rolls
        ).lower()
        combined_roll_context = f"{roll_signal_lower} {user_lower}"
        has_discovery_roll_success = bool(pre_turn and pre_turn.is_search_action) or any(
            stem in combined_roll_context for stem in _DISCOVERY_CHECK_STEMS
        )

    has_diceless_search_intent = dice_mode == "disabled" and any(
        stem in user_lower for stem in _DISCOVERY_CHECK_STEMS
    )

    discovered: list[NeighborLocationView] = []
    for nb in undiscovered_secret_neighbors:
        keywords = _extract_secret_edge_keywords(nb)
        if directive_lower and any(_tag_matches_text(kw, directive_lower) for kw in keywords):
            discovered.append(nb)
            continue

        if has_only_failed_rolls:
            continue

        if succeeding_rolls:
            if has_discovery_roll_success or any(
                _tag_matches_text(kw, roll_signal_lower) for kw in keywords
            ):
                discovered.append(nb)
            continue

        if dice_mode == "disabled":
            if has_diceless_search_intent or (
                user_lower and any(_tag_matches_text(kw, user_lower) for kw in keywords)
            ):
                discovered.append(nb)

    return discovered


def select_newly_discovered_hidden_props(
    unrevealed_hidden_props: Sequence[LocationProp],
    *,
    user_message: str = "",
    pre_turn: PreTurnAnalysis | None = None,
) -> list[LocationProp]:
    """Unlock hidden LocationProps on Clean/Critical Success from /search or freeform discovery rolls."""
    if not unrevealed_hidden_props or pre_turn is None:
        return []

    all_rolls = []
    if pre_turn.character_rolls:
        all_rolls.extend(pre_turn.character_rolls.values())
    elif pre_turn.resolved_roll is not None:
        all_rolls.append(pre_turn.resolved_roll)

    if not all_rolls:
        return []

    succeeding_rolls = [
        r for r in all_rolls if r.outcome_tier in ("Clean Success", "Critical Success")
    ]
    if not succeeding_rolls:
        return []

    if pre_turn.is_search_action:
        return list(unrevealed_hidden_props)

    user_lower = (user_message or "").lower()
    roll_signal_lower = " ".join(
        f"{r.action_description} {r.skill_or_approach}" for r in succeeding_rolls
    ).lower()
    combined_roll_context = f"{roll_signal_lower} {user_lower}"
    has_discovery_roll_success = any(
        stem in combined_roll_context for stem in _DISCOVERY_CHECK_STEMS
    )
    if has_discovery_roll_success:
        return list(unrevealed_hidden_props)

    matched: list[LocationProp] = []
    for prop in unrevealed_hidden_props:
        prop_tokens = [t for t in _WORD_TOKEN_RE.findall(prop.name.lower()) if len(t) >= 4]
        if any(_tag_matches_text(tok, combined_roll_context) for tok in prop_tokens):
            matched.append(prop)
    return matched


def select_active_location_lore_for_turn(
    active_location: LocationNode,
    *,
    user_message: str = "",
    pre_turn: PreTurnAnalysis | None = None,
    narrator_directive: str | None = None,
    max_ambient_entries: int = 5,
) -> list[LoreNode]:
    """Select active-location lore for prompt injection with hard Python secret gating."""
    return _select_scoped_lore_for_turn(
        active_location.lore_nodes,
        user_message=user_message,
        pre_turn=pre_turn,
        narrator_directive=narrator_directive,
        max_ambient_entries=max_ambient_entries,
    )


def select_active_container_lore_for_turn(
    container: LocationContainer,
    *,
    user_message: str = "",
    pre_turn: PreTurnAnalysis | None = None,
    narrator_directive: str | None = None,
    max_ambient_entries: int = 2,
) -> list[LoreNode]:
    """Select Level 1 immediate container lore for prompt injection (strictly capped, secret-gated)."""
    if container.depth != 1 or not container.lore_nodes:
        return []
    return _select_scoped_lore_for_turn(
        container.lore_nodes,
        user_message=user_message,
        pre_turn=pre_turn,
        narrator_directive=narrator_directive,
        max_ambient_entries=max_ambient_entries,
    )


def build_container_chain(
    location: LocationNode,
    containers: Sequence[LocationContainer],
) -> list[LocationContainer]:
    """Resolve root-to-leaf ancestor chain [OuterRealm (L4), ..., ImmediateParent] for a location."""
    if not location.container_id or not containers:
        return []
    by_id = {c.id: c for c in containers}
    chain_rev: list[LocationContainer] = []
    seen: set[str] = set()
    curr_id: str | None = location.container_id
    while curr_id and curr_id in by_id and curr_id not in seen:
        seen.add(curr_id)
        cont = by_id[curr_id]
        chain_rev.append(cont)
        curr_id = cont.parent_container_id
    chain_rev.reverse()
    return chain_rev


def get_immediate_level1_container(
    location: LocationNode,
    world: WorldRecord | None,
) -> LocationContainer | None:
    """Return the location's immediate parent container iff it is a Level 1 container."""
    if world is None or not location.container_id:
        return None
    for cont in world.containers:
        if cont.id == location.container_id:
            return cont if cont.depth == 1 else None
    return None


def _truncate_cue_text(text: str, limit: int = 200) -> str:
    """Clamp narrative threshold cues strictly within the 200-char prompt budget."""
    clean = " ".join(text.split()).strip()
    if len(clean) <= limit:
        return clean
    clipped = clean[: max(1, limit - 1)].rsplit(" ", 1)[0].rstrip(" ,;:")
    if len(clipped) < max(1, limit // 2):
        clipped = clean[: max(1, limit - 1)].rstrip()
    return f"{clipped}…"


def compute_lca_transition_cue(
    origin_location: LocationNode | None,
    target_location: LocationNode,
    containers: Sequence[LocationContainer],
) -> str:
    """Compute Zone 4 threshold cue via Lowest Common Ancestor with Entry Precedence & Turn 0/1 suppression."""
    if origin_location is None or origin_location.id == target_location.id:
        return ""

    origin_chain = build_container_chain(origin_location, containers)
    target_chain = build_container_chain(target_location, containers)

    lca_len = 0
    while (
        lca_len < len(origin_chain)
        and lca_len < len(target_chain)
        and origin_chain[lca_len].id == target_chain[lca_len].id
    ):
        lca_len += 1

    departed = origin_chain[lca_len:]
    entered = target_chain[lca_len:]

    # Entry Precedence: whenever Entered is non-empty, suppress <narrative_exit_cue> completely
    if entered:
        leaf = entered[-1]
        summary_note = f" — {leaf.description}" if leaf.description else ""
        if len(entered) == 1:
            raw = f"You cross into {leaf.name}{summary_note}"
        else:
            path_str = " > ".join(c.name for c in entered)
            raw = f"You enter {path_str}{summary_note}"
        return f"\n  <narrative_entry_cue>{_truncate_cue_text(raw, 200)}</narrative_entry_cue>"

    if departed:
        names = ", ".join(c.name for c in reversed(departed))
        raw = f"You step out of {names} into {target_location.name}."
        return f"\n  <narrative_exit_cue>{_truncate_cue_text(raw, 200)}</narrative_exit_cue>"

    return ""


def _item_matches_turn_signal(*args: Any, **kwargs: Any) -> bool:
    """Compatibility forwarder to ``app.engine.context.item_lore._item_matches_turn_signal``."""
    from app.engine.context.item_lore import _item_matches_turn_signal as _impl

    return _impl(*args, **kwargs)


def resolve_triggered_item_lore(*args: Any, **kwargs: Any):
    """Compatibility forwarder to ``app.engine.context.item_lore.resolve_triggered_item_lore``."""
    from app.engine.context.item_lore import resolve_triggered_item_lore as _impl

    return _impl(*args, **kwargs)
