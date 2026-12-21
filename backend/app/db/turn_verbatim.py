"""Pure verbatim turn vector specification builder, whisper sanitizer, and missing-turn collector."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import json
import re
import sqlite3
from typing import Any

from app.schemas.turn import NON_CHARACTER_ACTORS, SYNTHETIC_WAYPOINT_ACTORS

_SMART_DOUBLE_QUOTES = ("“", "”", "„", "‟", "«", "»")
_SMART_SINGLE_QUOTES = ("‘", "’", "‚", "‛")
_MENTION_LINE_RE = re.compile(r"^@(?P<name>[^:\n]+):(?P<content>.*)$")


@dataclass(frozen=True)
class TurnVerbatimIndexSpec:
    """Normalized vector_entries payload for a committed turn."""

    entry_id: str
    character_id: str | None
    anchor_turn_id: str
    title: str
    content: str
    keywords: list[str]


def _normalize_quotes(text: str) -> str:
    if not text:
        return ""
    out = text
    for q in _SMART_DOUBLE_QUOTES:
        out = out.replace(q, '"')
    for q in _SMART_SINGLE_QUOTES:
        out = out.replace(q, "'")
    return out


def _normalize_name_key(name: str) -> str:
    return " ".join(name.strip().lower().split())


def _extract_quoted_speech(content: str) -> list[str]:
    normalized = _normalize_quotes(content).strip()
    if not normalized or '"' not in normalized:
        return []
    parts = normalized.split('"')
    return [
        parts[idx].strip()
        for idx in range(1, len(parts), 2)
        if parts[idx].strip()
    ]


def _collapse_ws(text: str) -> str:
    return " ".join((text or "").replace("\r", " ").replace("\n", " ").split()).strip()


def _truncate_excerpt(user_text: str, prose_text: str, *, speaker_label: str, is_scene_start: bool, max_chars: int) -> str:
    clean_prose = _collapse_ws(prose_text)
    if is_scene_start:
        base = f"{speaker_label}: {clean_prose}" if clean_prose else ""
        return base[:max_chars].rstrip()
    clean_user = _collapse_ws(user_text)
    if not clean_user and not clean_prose:
        return ""
    if not clean_user:
        return f"{speaker_label}: {clean_prose}"[:max_chars].rstrip()
    if not clean_prose:
        return f"User: {clean_user}"[:max_chars].rstrip()

    sep = f" | {speaker_label}: "
    prefix = "User: "
    overhead = len(prefix) + len(sep)
    avail = max(80, max_chars - overhead)
    if len(clean_user) + len(clean_prose) <= avail:
        return f"{prefix}{clean_user}{sep}{clean_prose}"

    # Allocate up to ~30% to user prompt and ~70% to prose, letting either side borrow unused slack
    user_cap = min(len(clean_user), max(40, int(avail * 0.30)))
    prose_cap = min(len(clean_prose), max(60, avail - user_cap))
    if prose_cap < len(clean_prose) and user_cap < len(clean_user):
        pass
    elif prose_cap == len(clean_prose):
        user_cap = min(len(clean_user), avail - prose_cap)
    return f"{prefix}{clean_user[:user_cap].rstrip()}{sep}{clean_prose[:prose_cap].rstrip()}"


def _extract_remote_plan_fallback(raw_cog: Any) -> str:
    if raw_cog is None:
        return ""
    if isinstance(raw_cog, Mapping):
        if raw_cog.get("skipped"):
            return ""
        raw_plan = str(raw_cog.get("plan") or "")
    else:
        if getattr(raw_cog, "skipped", False):
            return ""
        raw_plan = str(getattr(raw_cog, "plan", "") or "")
    for line in raw_plan.splitlines():
        clean = line.lstrip("-*• ").strip()
        if clean:
            return clean
    return ""


def _build_remote_verbatim_specs(
    *,
    turn_id: str,
    title: str,
    speaker_label: str,
    whispers_by_char: Mapping[str, list[str]],
    participant_names_by_id: Mapping[str, str],
    clean_keywords: list[str],
    remote_comms_character_ids: Sequence[str],
    remote_comms_recaps: Mapping[str, str] | None,
    remote_cognitions: Mapping[str, Any] | None,
    max_chars: int,
) -> list[TurnVerbatimIndexSpec]:
    specs: list[TurnVerbatimIndexSpec] = []
    seen_remote: set[str] = set()
    recaps_map = remote_comms_recaps or {}
    cogs_map = remote_cognitions or {}
    for cid in remote_comms_character_ids:
        if not cid or cid in seen_remote:
            continue
        seen_remote.add(cid)
        priv_user = "\n".join(whispers_by_char.get(cid, ())).strip()
        recap = str(recaps_map.get(cid) or "").strip()
        if not recap:
            recap = _extract_remote_plan_fallback(cogs_map.get(cid))
        if not recap:
            recap = "Exchanged brief remote comms with the player."
        remote_body = f"[Remote Comms Recap] {recap}"
        excerpt = _truncate_excerpt(
            priv_user,
            remote_body,
            speaker_label=participant_names_by_id.get(cid, speaker_label),
            is_scene_start=False,
            max_chars=max_chars,
        )
        if not excerpt:
            continue
        specs.append(
            TurnVerbatimIndexSpec(
                entry_id=f"turn_remote_{turn_id}::{cid}",
                character_id=cid,
                anchor_turn_id=turn_id,
                title=title,
                content=excerpt,
                keywords=clean_keywords,
            )
        )
    return specs


def _partition_user_mentions(
    raw_user: str,
    *,
    is_scene_start: bool,
    participant_names_by_id: Mapping[str, str],
) -> tuple[str, dict[str, list[str]], list[str], list[str]]:
    name_to_id: dict[str, tuple[str, str]] = {}
    for cid, cname in participant_names_by_id.items():
        clean_name = (cname or "").strip()
        if clean_name:
            name_to_id[_normalize_name_key(clean_name)] = (cid, clean_name)

    public_lines: list[str] = []
    whispers_by_char: dict[str, list[str]] = {}
    whisper_order: list[str] = []
    spoken_lines: list[str] = []
    if not is_scene_start:
        for raw_line in raw_user.splitlines():
            norm_line = _normalize_quotes(raw_line).lstrip()
            match = _MENTION_LINE_RE.match(norm_line)
            if match:
                cand_key = _normalize_name_key(match.group("name"))
                if cand_key == "narrator":
                    continue
                matched = name_to_id.get(cand_key)
                if matched is not None:
                    cid, cname = matched
                    if cid not in whispers_by_char:
                        whispers_by_char[cid] = []
                        whisper_order.append(cid)
                    whispers_by_char[cid].append(raw_line)
                    speeches = _extract_quoted_speech(match.group("content").lstrip())
                    if speeches:
                        speech_str = " ".join(f'"{s}"' for s in speeches)
                        spoken_lines.append(f"[{cname}]: {speech_str}")
                    continue
            public_lines.append(raw_line)
    return "\n".join(public_lines).strip(), whispers_by_char, whisper_order, spoken_lines


def build_turn_verbatim_index_specs(
    *,
    turn_id: str,
    depth_index: int,
    actor_id: str,
    speaker_label: str,
    user_message: str,
    raw_prose: str,
    participant_names_by_id: Mapping[str, str],
    mentioned_entities: Sequence[str] = (),
    max_chars: int = 1500,
    remote_comms_character_ids: Sequence[str] = (),
    remote_comms_recaps: Mapping[str, str] | None = None,
    remote_cognitions: Mapping[str, Any] | None = None,
) -> list[TurnVerbatimIndexSpec]:
    """Build whisper-safe TurnVerbatimIndexSpec row(s) for a committed turn.

    - Skips synthetic ``__arrival__`` turns.
    - For public or mixed turns, scrubs private sensory whispers while retaining public text and
      spoken mention dialogue under shared ``turn_{turn_id}`` (``character_id=None``).
    - For 100% private whisper-only turns (empty public text), emits strictly character-scoped
      ``turn_priv_{turn_id}`` (or ``turn_priv_{turn_id}_{cid}``) rows so co-present peers can never
      retrieve or score private whispers.
    """
    if actor_id in SYNTHETIC_WAYPOINT_ACTORS:
        return []

    raw_user = user_message or ""
    raw_body = raw_prose or ""
    is_scene_start = depth_index == 0 and raw_user.strip() == "[Scene Start]"
    if (not raw_user.strip() or is_scene_start) and not raw_body.strip():
        return []

    public_text, whispers_by_char, whisper_order, spoken_lines = _partition_user_mentions(
        raw_user,
        is_scene_start=is_scene_start,
        participant_names_by_id=participant_names_by_id,
    )
    clean_keywords = list(
        dict.fromkeys(str(k).strip() for k in mentioned_entities if isinstance(k, str) and k.strip())
    )[:12]
    title = f"Turn {depth_index} ({speaker_label})"
    remote_id_set = {cid for cid in remote_comms_character_ids if cid}
    # Mixed (recap-only for remote targets) when a physical cast shared the room or several
    # remote targets shared the turn; a lone remote target on a solo turn keeps raw prose (FR-9).
    remote_mixed = bool(remote_id_set) and (
        actor_id not in NON_CHARACTER_ACTORS or len(remote_id_set) > 1
    )

    def _mk(entry_id: str, character_id: str | None, user_text: str) -> TurnVerbatimIndexSpec | None:
        excerpt = _truncate_excerpt(
            user_text,
            raw_body,
            speaker_label=speaker_label,
            is_scene_start=is_scene_start,
            max_chars=max_chars,
        )
        if not excerpt:
            return None
        return TurnVerbatimIndexSpec(
            entry_id=entry_id,
            character_id=character_id,
            anchor_turn_id=turn_id,
            title=title,
            content=excerpt,
            keywords=clean_keywords,
        )

    def _remote_recap_specs() -> list[TurnVerbatimIndexSpec]:
        return _build_remote_verbatim_specs(
            turn_id=turn_id,
            title=title,
            speaker_label=speaker_label,
            whispers_by_char=whispers_by_char,
            participant_names_by_id=participant_names_by_id,
            clean_keywords=clean_keywords,
            remote_comms_character_ids=remote_comms_character_ids,
            remote_comms_recaps=remote_comms_recaps,
            remote_cognitions=remote_cognitions,
            max_chars=max_chars,
        )

    is_physical_actor = actor_id not in NON_CHARACTER_ACTORS
    if not is_scene_start and not public_text and whisper_order:
        has_mixed_remote = remote_mixed or (
            bool(remote_id_set) and any(cid not in remote_id_set for cid in whisper_order)
        )
        specs: list[TurnVerbatimIndexSpec] = []
        multi = len(whisper_order) > 1
        for cid in whisper_order:
            if has_mixed_remote and cid in remote_id_set:
                continue
            entry_id = f"turn_priv_{turn_id}::{cid}" if multi else f"turn_priv_{turn_id}"
            priv_spec = _mk(entry_id, cid, "\n".join(whispers_by_char[cid]).strip())
            if priv_spec is not None:
                specs.append(priv_spec)
        if has_mixed_remote:
            if is_physical_actor and spoken_lines and all(cid in remote_id_set for cid in whisper_order):
                # Co-present witnesses overheard the quoted comms speech and saw the room prose.
                shared_spec = _mk(f"turn_{turn_id}", None, "\n".join(spoken_lines))
                if shared_spec is not None:
                    specs.append(shared_spec)
            specs.extend(_remote_recap_specs())
        return specs

    specs_out: list[TurnVerbatimIndexSpec] = []
    sanitized_user = "\n".join([*([public_text] if public_text else []), *spoken_lines]).strip()
    shared = _mk(f"turn_{turn_id}", None, sanitized_user)
    if shared is not None:
        specs_out.append(shared)
    if remote_id_set and not is_scene_start and remote_mixed:
        specs_out.extend(_remote_recap_specs())
    elif remote_id_set and not is_scene_start:
        for cid in sorted(remote_id_set):
            solo_spec = _mk(
                f"turn_priv_{turn_id}::{cid}", cid, "\n".join(whispers_by_char.get(cid, ())).strip()
            )
            if solo_spec is not None:
                specs_out.append(solo_spec)
    return specs_out


def extract_turn_id_from_vector_entry_id(entry_id: str, source_type: str | None = None) -> str | None:
    """Extract the underlying turn_id from event_{turn_id} or turn_[priv_|remote_]{turn_id} IDs."""
    if not entry_id:
        return None
    if entry_id.startswith("event_"):
        return entry_id[len("event_") :] or None
    if source_type == "turn_verbatim" or entry_id.startswith(("turn_", "turn_priv_", "turn_remote_")):
        for prefix in ("turn_priv_", "turn_remote_"):
            if entry_id.startswith(prefix):
                rest = entry_id[len(prefix) :]
                if "::" in rest:
                    return rest.split("::", 1)[0] or None
                return rest or None
        if entry_id.startswith("turn_"):
            return entry_id[len("turn_") :] or None
    return None


def _parse_verbatim_turn_metadata(
    row: Any,
) -> tuple[list[str], list[str], dict[str, str], dict[str, Any]]:
    mentioned: list[str] = []
    remote_ids: list[str] = []
    raw_pre = row["pre_turn_json"]
    if isinstance(raw_pre, str) and raw_pre.strip():
        try:
            parsed_pre = json.loads(raw_pre)
            if isinstance(parsed_pre, dict):
                if isinstance(parsed_pre.get("mentioned_entities"), list):
                    mentioned = [str(e) for e in parsed_pre["mentioned_entities"] if isinstance(e, str)]
                if isinstance(parsed_pre.get("remote_comms_character_ids"), list):
                    remote_ids = [
                        str(e)
                        for e in parsed_pre["remote_comms_character_ids"]
                        if isinstance(e, str) and e
                    ]
                if isinstance(parsed_pre.get("threshold_target_character_ids"), list):
                    for e in parsed_pre["threshold_target_character_ids"]:
                        if isinstance(e, str) and e and e not in remote_ids:
                            remote_ids.append(e)
        except Exception:
            mentioned = []
            remote_ids = []

    remote_recaps: dict[str, str] = {}
    raw_post = row["post_turn_json"]
    if isinstance(raw_post, str) and raw_post.strip():
        try:
            parsed_post = json.loads(raw_post)
            if isinstance(parsed_post, dict) and isinstance(parsed_post.get("remote_comms_recaps"), dict):
                remote_recaps = {
                    str(k): str(v)
                    for k, v in parsed_post["remote_comms_recaps"].items()
                    if isinstance(k, str) and isinstance(v, str)
                }
        except Exception:
            remote_recaps = {}

    remote_cogs: dict[str, Any] = {}
    raw_cogs = row["cognitions_json"]
    if isinstance(raw_cogs, str) and raw_cogs.strip():
        try:
            parsed_cogs = json.loads(raw_cogs)
            if isinstance(parsed_cogs, dict):
                inner = parsed_cogs.get("cognitions")
                remote_cogs = inner if isinstance(inner, dict) else parsed_cogs
        except Exception:
            remote_cogs = {}
    return mentioned, remote_ids, remote_recaps, remote_cogs


def _build_specs_for_turn_rows(
    conn: sqlite3.Connection,
    turn_rows: Sequence[sqlite3.Row],
) -> list[tuple[str, str, TurnVerbatimIndexSpec]]:
    if not turn_rows:
        return []

    camp_ids = sorted({str(r["campaign_id"]) for r in turn_rows})
    placeholders = ",".join("?" for _ in camp_ids)
    char_rows = conn.execute(
        f"""
        SELECT cc.campaign_id, ch.id AS char_id, ch.name AS char_name
        FROM campaign_characters cc
        JOIN characters ch ON ch.id = cc.character_id
        WHERE cc.campaign_id IN ({placeholders})
        """,
        camp_ids,
    ).fetchall()
    participants_by_camp: dict[str, dict[str, str]] = {}
    for cr in char_rows:
        participants_by_camp.setdefault(str(cr["campaign_id"]), {})[str(cr["char_id"])] = str(
            cr["char_name"]
        )

    # Ensure primary character is always present in participant map
    primary_ids = {str(r["primary_char_id"]) for r in turn_rows if r["primary_char_id"]}
    if primary_ids:
        p_holders = ",".join("?" for _ in primary_ids)
        prim_rows = conn.execute(
            f"SELECT id, name FROM characters WHERE id IN ({p_holders})",
            sorted(primary_ids),
        ).fetchall()
        prim_name_map = {str(r["id"]): str(r["name"]) for r in prim_rows}
    else:
        prim_name_map = {}

    results: list[tuple[str, str, TurnVerbatimIndexSpec]] = []
    for row in turn_rows:
        cid = str(row["campaign_id"])
        wid = str(row["world_id"])
        pmap = dict(participants_by_camp.get(cid, {}))
        p_char_id = str(row["primary_char_id"] or "")
        if p_char_id and p_char_id not in pmap and p_char_id in prim_name_map:
            pmap[p_char_id] = prim_name_map[p_char_id]

        actor_id = str(row["actor_id"])
        if actor_id in ("__narrator__", "__solo__"):
            speaker_label = "Narrator"
        else:
            speaker_label = pmap.get(actor_id, actor_id)

        mentioned, remote_ids, remote_recaps, remote_cogs = _parse_verbatim_turn_metadata(row)

        specs = build_turn_verbatim_index_specs(
            turn_id=str(row["id"]),
            depth_index=int(row["depth_index"] or 0),
            actor_id=actor_id,
            speaker_label=speaker_label,
            user_message=str(row["user_message"] or ""),
            raw_prose=str(row["raw_prose"] or ""),
            participant_names_by_id=pmap,
            mentioned_entities=mentioned,
            remote_comms_character_ids=remote_ids,
            remote_comms_recaps=remote_recaps,
            remote_cognitions=remote_cogs,
        )
        for spec in specs:
            results.append((cid, wid, spec))

    return results


def collect_turn_verbatim_rows_for_turn_ids(
    conn: sqlite3.Connection,
    *,
    campaign_id: str,
    turn_ids: Sequence[str],
) -> list[tuple[str, str, TurnVerbatimIndexSpec]]:
    """Build whisper- and remote-comms-safe turn_verbatim specs for explicit turn IDs."""
    deduped = list(dict.fromkeys(str(tid) for tid in turn_ids if tid))
    if not deduped:
        return []
    collected_rows: list[sqlite3.Row] = []
    chunk_size = 500
    for start in range(0, len(deduped), chunk_size):
        chunk = deduped[start : start + chunk_size]
        placeholders = ",".join("?" for _ in chunk)
        rows = conn.execute(
            f"""
            SELECT t.id, t.campaign_id, c.world_id, c.character_id AS primary_char_id,
                   t.depth_index, t.actor_id, t.user_message, t.raw_prose, t.pre_turn_json,
                   t.post_turn_json, t.cognitions_json
            FROM turn_nodes t
            JOIN campaigns c ON c.id = t.campaign_id
            WHERE t.campaign_id = ?
              AND t.actor_id NOT IN ('__arrival__', '__fast_travel__')
              AND t.id IN ({placeholders})
            ORDER BY t.depth_index ASC, t.created_at ASC
            """,
            (campaign_id, *chunk),
        ).fetchall()
        collected_rows.extend(rows)
    return _build_specs_for_turn_rows(conn, collected_rows)


def collect_missing_turn_verbatim_rows(
    conn: sqlite3.Connection,
    *,
    campaign_id: str | None = None,
) -> list[tuple[str, str, TurnVerbatimIndexSpec]]:
    """Find committed non-arrival turns lacking a turn_verbatim vector row and build their specs."""
    if campaign_id is not None:
        turn_rows = conn.execute(
            """
            SELECT t.id, t.campaign_id, c.world_id, c.character_id AS primary_char_id,
                   t.depth_index, t.actor_id, t.user_message, t.raw_prose, t.pre_turn_json,
                   t.post_turn_json, t.cognitions_json
            FROM turn_nodes t
            JOIN campaigns c ON c.id = t.campaign_id
            WHERE t.campaign_id = ?
              AND t.actor_id NOT IN ('__arrival__', '__fast_travel__')
              AND NOT EXISTS (
                  SELECT 1 FROM vector_entries v
                  WHERE v.campaign_id = t.campaign_id
                    AND v.source_type = 'turn_verbatim'
                    AND v.anchor_turn_id = t.id
              )
            ORDER BY t.depth_index ASC, t.created_at ASC
            """,
            (campaign_id,),
        ).fetchall()
    else:
        turn_rows = conn.execute(
            """
            SELECT t.id, t.campaign_id, c.world_id, c.character_id AS primary_char_id,
                   t.depth_index, t.actor_id, t.user_message, t.raw_prose, t.pre_turn_json,
                   t.post_turn_json, t.cognitions_json
            FROM turn_nodes t
            JOIN campaigns c ON c.id = t.campaign_id
            WHERE t.actor_id NOT IN ('__arrival__', '__fast_travel__')
              AND NOT EXISTS (
                  SELECT 1 FROM vector_entries v
                  WHERE v.campaign_id = t.campaign_id
                    AND v.source_type = 'turn_verbatim'
                    AND v.anchor_turn_id = t.id
              )
            ORDER BY t.campaign_id ASC, t.depth_index ASC, t.created_at ASC
            """
        ).fetchall()

    return _build_specs_for_turn_rows(conn, turn_rows)
