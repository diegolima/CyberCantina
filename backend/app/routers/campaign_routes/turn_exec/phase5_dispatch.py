"""Campaign turn execution Phase 5: shielded post-turn clerk worker and Phase 5 retry."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
import inspect
from typing import Any

from fastapi import HTTPException

from app.dependencies import (
    get_effective_agent_dispatch_mode,
    get_effective_user_model_settings,
    get_repo,
    resolve_effective_models,
)
from app.engine.llm_client import ContentFilterBlockedError
from app.engine.model_router import (
    StrictRoutingUnavailableError,
    find_rule_by_id,
    format_strict_routing_user_message,
    profiles_match,
    resolve_fallback_rule,
    resolve_rule_profiles,
)
from app.engine.movement import get_in_transit_character_ids
from app.engine.phase5_clerk import run_phase5_post_turn_clerk
from app.engine.telemetry import TurnTelemetryCollector, active_turn_telemetry
from app.routers.campaign_routes.prose_diagnostics_routes import (
    attach_delta_prose_variety_summary,
    attach_prose_variety_summary,
)
from app.routers.campaign_routes.turn_exec.context_helpers import build_player_state_fallback
from app.routers.campaign_routes.slim_context import project_turn_delta_for_slim
from app.routers.campaign_routes.schemas_and_gate import campaign_turn_gate, logger
from app.routers.campaign_routes.turn_exec.types import (
    TurnExecutionContext,
    _PhaseQueueItem,
    _StreamDoneSentinel,
    _StreamErrorItem,
    _StreamPacketItem,
    resolve_turn_attr,
)
from app.schemas.auth import UserProfile
from app.schemas.character import CharacterRecord
from app.schemas.persona import PersonaRecord
from app.schemas.turn import CampaignStateBundle, Phase5ProgressEvent, TurnNodeRecord
from app.schemas.world import is_edge_revealed
from app.security.log_sanitize import sanitize_log_value

_DEFAULT_GET_REPO = get_repo
_DEFAULT_CAMPAIGN_TURN_GATE = campaign_turn_gate


def _attach_optional_prompt_kwargs(
    phase5_runner: Any,
    kwargs: dict[str, Any],
    effective_prompts: dict[str, str] | None,
) -> None:
    """Attach optional Phase 5 prompt templates when accepted by `phase5_runner`."""
    mapping = (
        ("improvise_location_prompt_template", "clerk_improvise_location_system"),
        ("inventory_prompt_template", "clerk_inventory_system"),
        ("memory_compaction_prompt_template", "clerk_memory_compaction_system"),
        ("routine_extractor_prompt_template", "routine_extractor_system"),
        ("appointment_extractor_prompt_template", "appointment_extractor_system"),
    )
    prompts = effective_prompts or {}
    try:
        sig = inspect.signature(phase5_runner)
        has_varkw = any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
        )
    except (TypeError, ValueError):
        return
    for kwarg_name, prompt_key in mapping:
        tpl = prompts.get(prompt_key)
        if tpl is None:
            continue
        if has_varkw or kwarg_name in sig.parameters:
            kwargs[kwarg_name] = tpl


def _attach_improvise_prompt_kwarg(
    phase5_runner: Any,
    kwargs: dict[str, Any],
    effective_prompts: dict[str, str] | None,
) -> None:
    """Attach `improvise_location_prompt_template` when accepted by `phase5_runner`."""
    tpl = (effective_prompts or {}).get("clerk_improvise_location_system")
    if tpl is None:
        return
    try:
        sig = inspect.signature(phase5_runner)
        has_varkw = any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
        )
        if has_varkw or "improvise_location_prompt_template" in sig.parameters:
            kwargs["improvise_location_prompt_template"] = tpl
    except (TypeError, ValueError):
        pass


async def run_phase5_and_shield_worker(
    ctx: TurnExecutionContext,
) -> AsyncIterator[dict[str, Any]]:
    """Run shielded Phase 5 clerk worker, restore canonical states on failure, and stream events."""
    p5_queue: asyncio.Queue[_PhaseQueueItem] = asyncio.Queue()

    async def _phase5_progress_cb(ev: Phase5ProgressEvent) -> None:
        await p5_queue.put(_StreamPacketItem(event=ev.event, data=ev.model_dump()))

    async def _run_phase5_worker() -> None:
        assert ctx.route_exec is not None
        try:
            p5_kwargs: dict[str, Any] = dict(
                repo=ctx.repo,
                campaign_id=ctx.campaign.id,
                world_id=ctx.world.id,
                character=ctx.character,
                completed_turn=ctx.saved_turn,
                active_location=ctx.active_location,
                neighbors=ctx.neighbors,
                present_characters=ctx.present_characters,
                all_participants=ctx.participants,
                profile=ctx.eff_clerk,
                dispatch_mode=ctx.eff_dispatch_mode,
                working_memory_turns=ctx.eff_wm_turns,
                max_scene_flags=ctx.eff_max_flags,
                post_turn_prompt_template=ctx.effective_prompts.get("clerk_post_turn_system"),
                character_post_turn_prompt_template=ctx.effective_prompts.get(
                    "character_post_turn_system"
                ),
                arbitration_prompt_template=ctx.effective_prompts.get(
                    "clerk_arbitration_system"
                ),
                summary_prompt_template=ctx.effective_prompts.get(
                    "clerk_episodic_summary_system"
                ),
                persona_snapshot=ctx.persona_snapshot,
                current_player_state=ctx.current_player_state,
                newly_discovered_edge_ids=ctx.newly_discovered_edge_ids,
                on_progress=_phase5_progress_cb,
                dormant_bundled_character_ids=ctx.dormant_bundled_character_ids,
                pov_actor_id=ctx.pov_actor_id,
                persona_character_id=ctx.persona_character_id,
            )
            phase5_runner = resolve_turn_attr(
                "run_phase5_post_turn_clerk", run_phase5_post_turn_clerk
            )
            _attach_optional_prompt_kwargs(phase5_runner, p5_kwargs, ctx.effective_prompts)
            try:
                sig_p5 = inspect.signature(phase5_runner)
                if not any(
                    p.kind == inspect.Parameter.VAR_KEYWORD
                    for p in sig_p5.parameters.values()
                ):
                    for opt_p5 in (
                        "dormant_bundled_character_ids",
                        "pov_actor_id",
                        "persona_character_id",
                    ):
                        if opt_p5 not in sig_p5.parameters:
                            p5_kwargs.pop(opt_p5, None)
            except (TypeError, ValueError):
                pass
            try:
                updated_turn, _chunks = await phase5_runner(**p5_kwargs)
            except ContentFilterBlockedError:
                if ctx.route_exec.decision.fallback_triggered:
                    raise
                fb_exec = resolve_fallback_rule(
                    ctx.routing_config,
                    default_actor=ctx.base_actor,
                    default_clerk=ctx.base_clerk,
                    fallback_reason="phase5_content_filter",
                    force_clerk_swap=True,
                )
                if fb_exec is None or profiles_match(fb_exec.clerk_profile, ctx.eff_clerk):
                    raise
                p5_kwargs["profile"] = fb_exec.clerk_profile
                updated_turn, _chunks = await phase5_runner(**p5_kwargs)

            if ctx.telemetry_collector is not None:
                final_telemetry = ctx.telemetry_collector.build_snapshot(phase5_pending=False)
                ctx.repo.update_turn_telemetry(ctx.saved_turn.id, final_telemetry)
                updated_turn = updated_turn.model_copy(update={"telemetry": final_telemetry})
            state_delta = ctx.repo.get_campaign_turn_delta(ctx.campaign.id)
            state_delta = attach_delta_prose_variety_summary(
                state_delta,
                branch_turns=[*ctx.branch_turns, state_delta.turn],
            )
            state_delta = project_turn_delta_for_slim(state_delta)
            complete_payload = {
                "turn": state_delta.turn.model_dump(),
                "state_delta": state_delta.model_dump(),
            }
            await p5_queue.put(_StreamPacketItem(event="phase5_complete", data=complete_payload))
        except BaseException as exc:
            if not isinstance(exc, asyncio.CancelledError):
                try:
                    failed_telemetry = (
                        ctx.telemetry_collector.build_snapshot(phase5_pending=True)
                        if ctx.telemetry_collector is not None
                        else None
                    )
                    ctx.repo.restore_turn_canonical_states(
                        turn_id=ctx.saved_turn.id,
                        character_states=[ctx.canonical_primary_state, *ctx.canonical_extra_states],
                        telemetry=failed_telemetry,
                    )
                except Exception:
                    logger.exception(
                        "Failed to restore canonical states after Phase 5 error on turn '%s'",
                        sanitize_log_value(ctx.saved_turn.id),
                    )
            await p5_queue.put(_StreamErrorItem(exception=exc))
        finally:
            await p5_queue.put(_StreamDoneSentinel())

    worker_task = asyncio.create_task(_run_phase5_worker())
    try:
        while True:
            item = await p5_queue.get()
            if isinstance(item, _StreamDoneSentinel):
                break
            if isinstance(item, _StreamErrorItem):
                raise item.exception
            yield {"event": item.event, "data": item.data}
    finally:
        # Shield worker so client disconnect cannot abort SQLite transaction mid-commit
        if not worker_task.done():
            await asyncio.shield(worker_task)


def _load_retry_participants_and_pov(
    repo: Any,
    campaign: Any,
    saved_turn: TurnNodeRecord,
    parent_turn: TurnNodeRecord | None,
    primary_character: CharacterRecord | None,
    valid_turn_ids: set[str],
) -> tuple[str | None, str | None, list[CharacterRecord]]:
    from app.routers.campaign_routes.turn_exec.context_helpers import (
        get_branch_retired_character_ids,
    )
    from app.schemas.actor_identity import is_controlled_actor, resolve_turn_pov_actor_id

    persona_char_id = getattr(campaign, "persona_character_id", None) or None
    pov_actor_id = resolve_turn_pov_actor_id(
        getattr(saved_turn, "pov_actor_id", None),
        persona_character_id=persona_char_id,
        fallback_active_pov_actor_id=getattr(campaign, "active_pov_actor_id", None),
    )
    retired_ids = get_branch_retired_character_ids(repo, campaign.id, valid_turn_ids)
    is_persona_pov = not pov_actor_id or pov_actor_id == persona_char_id
    eff_persona_ctrl_id = persona_char_id if is_persona_pov else None
    retry_state_ids = list(dict.fromkeys([
        *(saved_turn.character_states.keys() if saved_turn.character_states else ()),
        *(parent_turn.character_states.keys() if parent_turn and parent_turn.character_states else ()),
    ]))
    participant_ids = [
        cid
        for cid in (retry_state_ids or ([campaign.character_id] if campaign.character_id else []))
        if cid not in retired_ids
    ]
    participants: list[CharacterRecord] = []
    for cid in participant_ids:
        try:
            char_rec = repo.get_character(cid, campaign_id=campaign.id, valid_turn_ids=valid_turn_ids)
        except KeyError:
            continue
        if (is_persona_pov and char_rec.character_scope == "campaign_persona") or is_controlled_actor(
            char_rec.id, persona_character_id=eff_persona_ctrl_id, active_pov_actor_id=pov_actor_id
        ):
            continue
        participants.append(char_rec)
    if (
        not participants
        and primary_character is not None
        and primary_character.id not in retired_ids
        and not (is_persona_pov and primary_character.character_scope == "campaign_persona")
        and not is_controlled_actor(
            primary_character.id,
            persona_character_id=eff_persona_ctrl_id,
            active_pov_actor_id=pov_actor_id,
        )
    ):
        participants = [primary_character]
    return persona_char_id, pov_actor_id, participants


def _resolve_retry_participants_and_room(
    repo: Any,
    campaign: Any,
    saved_turn: TurnNodeRecord,
    parent_turn: TurnNodeRecord | None,
    valid_turn_ids: set[str],
) -> dict[str, Any]:
    world = repo.get_world(campaign.world_id, valid_turn_ids=valid_turn_ids, campaign_id=campaign.id)
    primary_character = (
        repo.get_character(campaign.character_id, campaign_id=campaign.id, valid_turn_ids=valid_turn_ids)
        if campaign.character_id
        else None
    )
    from app.db.repos.fog_of_war import resolve_pov_discovered_state_for_turn

    persona_char_id, pov_actor_id, participants = _load_retry_participants_and_pov(
        repo, campaign, saved_turn, parent_turn, primary_character, valid_turn_ids
    )
    participants_by_id = {c.id: c for c in participants}

    active_location = repo.get_location(
        saved_turn.world_snapshot.active_location_id,
        campaign_id=campaign.id,
    )
    all_neighbors = repo.get_neighbor_locations(
        world.id,
        active_location.id,
        valid_turn_ids=valid_turn_ids,
        campaign_id=campaign.id,
    )
    if not campaign.world_settings.unlock_lore:
        _, pov_disc, _ = resolve_pov_discovered_state_for_turn(campaign, saved_turn)
        eff_revealed_list = list(pov_disc.revealed_edge_ids)
    else:
        eff_revealed_list = list(saved_turn.world_snapshot.revealed_edge_ids or [])
    revealed_edge_id_set, revealed_edge_pairs = repo._resolve_revealed_edge_state(
        world.id,
        eff_revealed_list,
    )
    neighbors = [
        nb
        for nb in all_neighbors
        if not nb.is_secret
        or is_edge_revealed(
            nb.edge_id,
            active_location.id,
            nb.destination.id,
            revealed_edge_id_set,
            revealed_edge_pairs,
        )
    ]
    newly_discovered_edge_ids: set[str] = set()
    if parent_turn is not None:
        if not campaign.world_settings.unlock_lore:
            _, parent_pov_disc, _ = resolve_pov_discovered_state_for_turn(campaign, parent_turn)
            prior_edges = set(parent_pov_disc.revealed_edge_ids)
        else:
            prior_edges = set(parent_turn.world_snapshot.revealed_edge_ids or [])
        newly_discovered_edge_ids = set(eff_revealed_list) - prior_edges

    if saved_turn.actor_id == "__solo__":
        present_characters: list[CharacterRecord] = []
    else:
        retry_in_transit_ids = get_in_transit_character_ids(
            saved_turn.world_snapshot.parties,
            saved_turn.character_states,
        )
        present_characters = [
            c
            for c in participants
            if c.id not in retry_in_transit_ids
            and (
                saved_turn.character_states.get(c.id)
                or (parent_turn.character_states.get(c.id) if parent_turn else None)
            )
            is not None
            and (
                saved_turn.character_states.get(c.id)
                or parent_turn.character_states.get(c.id)
            ).current_location_id
            == active_location.id
        ]

    character = (
        primary_character
        if saved_turn.actor_id in ("__narrator__", "__solo__", "__arrival__", "__fast_travel__")
        else (participants_by_id.get(saved_turn.actor_id) or primary_character)
    )
    persona_snapshot: PersonaRecord | None = campaign.persona_snapshot
    state_source_turn = parent_turn if parent_turn is not None else saved_turn
    pov_actor_record = (
        repo.get_character(
            pov_actor_id,
            campaign_id=campaign.id,
            valid_turn_ids=valid_turn_ids,
        )
        if pov_actor_id and pov_actor_id not in participants_by_id
        else (participants_by_id.get(pov_actor_id) if pov_actor_id else None)
    )
    current_player_state = build_player_state_fallback(
        repo,
        turn_id=state_source_turn.id,
        parent_turn=state_source_turn,
        persona_snapshot=persona_snapshot,
        pov_actor_id=pov_actor_id,
        persona_character_id=persona_char_id,
        pov_actor_record=pov_actor_record,
    )
    return dict(
        world=world,
        character=character,
        active_location=active_location,
        neighbors=neighbors,
        present_characters=present_characters,
        participants=participants,
        persona_snapshot=persona_snapshot,
        current_player_state=current_player_state,
        newly_discovered_edge_ids=newly_discovered_edge_ids,
        pov_actor_id=pov_actor_id,
        persona_character_id=persona_char_id,
    )


def _resolve_retry_clerk_profile(
    campaign: Any,
    saved_turn: TurnNodeRecord,
    user_id: str,
) -> tuple[Any, Any, int, int]:
    _eff_actor, eff_clerk, eff_wm_turns, eff_max_flags = (
        get_effective_user_model_settings(user_id)
    )
    eff_models = resolve_turn_attr("resolve_effective_models", resolve_effective_models)(
        user_id
    )
    if saved_turn.routing and saved_turn.routing.clerk_swapped:
        routed_rule = (
            find_rule_by_id(eff_models.model_routing.rules, saved_turn.routing.rule_id)
            if eff_models.model_routing.enabled
            else None
        )
        if routed_rule is not None and routed_rule.enabled:
            try:
                _r_actor, routed_clerk, _swapped, avail_warn = resolve_turn_attr(
                    "resolve_rule_profiles", resolve_rule_profiles
                )(
                    routed_rule,
                    default_actor=eff_models.actor,
                    default_clerk=eff_clerk,
                )
                if avail_warn is None:
                    eff_clerk = routed_clerk
            except StrictRoutingUnavailableError as exc:
                logger.warning(
                    "Phase 5 retry strict routing unavailable for campaign '%s' rule '%s' (%s)",
                    sanitize_log_value(campaign.id),
                    sanitize_log_value(exc.rule_id),
                    sanitize_log_value(exc.reason_code),
                )
                raise HTTPException(
                    status_code=503,
                    detail=format_strict_routing_user_message(exc.rule_name, exc.reason_code),
                ) from exc
        else:
            logger.warning(
                "Phase 5 retry for turn '%s': routing disabled or rule '%s' missing; falling back to Primary Clerk.",
                sanitize_log_value(saved_turn.id),
                sanitize_log_value(saved_turn.routing.rule_id or ""),
            )
    return eff_models, eff_clerk, eff_wm_turns, eff_max_flags


async def execute_retry_turn_phase5(
    campaign_id: str,
    turn_id: str,
    current_user: UserProfile,
) -> CampaignStateBundle:
    """Retry Phase 5 post-turn Clerk reconciliation for a saved turn whose finalization failed."""
    repo = resolve_turn_attr("get_repo", _DEFAULT_GET_REPO)()
    try:
        await asyncio.to_thread(repo.get_campaign, campaign_id, owner_id=current_user.id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Campaign or turn not found.") from exc
    gate = resolve_turn_attr("campaign_turn_gate", _DEFAULT_CAMPAIGN_TURN_GATE)
    telemetry_tok = active_turn_telemetry.set(TurnTelemetryCollector())
    try:
        async with gate.lock_for(campaign_id):
            try:
                campaign = repo.get_campaign(campaign_id, owner_id=current_user.id)
                saved_turn = repo.get_turn_node(turn_id)
            except KeyError as exc:
                raise HTTPException(
                    status_code=404, detail="Campaign or turn not found."
                ) from exc

            if saved_turn.campaign_id != campaign.id:
                raise HTTPException(status_code=404, detail="Turn not found in campaign.")
            if campaign.active_leaf_turn_id != saved_turn.id:
                raise HTTPException(
                    status_code=409,
                    detail="State Sync can only be retried on the active leaf turn.",
                )

            is_pending = bool(saved_turn.telemetry and saved_turn.telemetry.phase5_pending)
            if saved_turn.post_turn is not None and not is_pending:
                bundle = repo.get_campaign_state_bundle(campaign_id, owner_id=current_user.id)
                return attach_prose_variety_summary(bundle)

            branch_turns = repo.get_branch_turn_chain(saved_turn.id, campaign_id=campaign.id)
            if not branch_turns:
                raise HTTPException(status_code=404, detail="Turn branch not found.")
            valid_turn_ids = {t.id for t in branch_turns}
            parent_turn = branch_turns[-2] if len(branch_turns) >= 2 else None

            resolved_room = _resolve_retry_participants_and_room(
                repo, campaign, saved_turn, parent_turn, valid_turn_ids
            )
            eff_models, eff_clerk, eff_wm_turns, eff_max_flags = _resolve_retry_clerk_profile(
                campaign, saved_turn, current_user.id
            )
            eff_dispatch_mode = get_effective_agent_dispatch_mode(current_user.id)
            effective_prompts = repo.resolve_effective_prompts(
                user_id=current_user.id, campaign_id=campaign.id
            )
            p5_retry_kwargs: dict[str, Any] = dict(
                repo=repo,
                campaign_id=campaign.id,
                world_id=resolved_room["world"].id,
                character=resolved_room["character"],
                completed_turn=saved_turn,
                active_location=resolved_room["active_location"],
                neighbors=resolved_room["neighbors"],
                present_characters=resolved_room["present_characters"],
                all_participants=resolved_room["participants"],
                profile=eff_clerk,
                dispatch_mode=eff_dispatch_mode,
                working_memory_turns=eff_wm_turns,
                max_scene_flags=eff_max_flags,
                post_turn_prompt_template=effective_prompts.get("clerk_post_turn_system"),
                character_post_turn_prompt_template=effective_prompts.get(
                    "character_post_turn_system"
                ),
                arbitration_prompt_template=effective_prompts.get("clerk_arbitration_system"),
                summary_prompt_template=effective_prompts.get(
                    "clerk_episodic_summary_system"
                ),
                persona_snapshot=resolved_room["persona_snapshot"],
                current_player_state=resolved_room["current_player_state"],
                newly_discovered_edge_ids=resolved_room["newly_discovered_edge_ids"],
                pov_actor_id=resolved_room["pov_actor_id"],
                persona_character_id=resolved_room["persona_character_id"],
                dormant_bundled_character_ids={
                    c.id
                    for c in resolved_room["present_characters"]
                    if c.character_scope == "world_bundled"
                    and c.id != saved_turn.actor_id
                    and (
                        saved_turn.cognitions.get(c.id) is None
                        or saved_turn.cognitions[c.id].skipped
                    )
                    and not saved_turn.pre_turn.character_rolls.get(c.id)
                },
            )
            phase5_runner = resolve_turn_attr(
                "run_phase5_post_turn_clerk", run_phase5_post_turn_clerk
            )
            _attach_optional_prompt_kwargs(phase5_runner, p5_retry_kwargs, effective_prompts)
            try:
                sig_p5_retry = inspect.signature(phase5_runner)
                if not any(
                    p.kind == inspect.Parameter.VAR_KEYWORD
                    for p in sig_p5_retry.parameters.values()
                ):
                    for opt_p5r in (
                        "dormant_bundled_character_ids",
                        "pov_actor_id",
                        "persona_character_id",
                    ):
                        if opt_p5r not in sig_p5_retry.parameters:
                            p5_retry_kwargs.pop(opt_p5r, None)
            except (TypeError, ValueError):
                pass
            try:
                try:
                    await phase5_runner(**p5_retry_kwargs)
                except ContentFilterBlockedError:
                    fb_exec = resolve_fallback_rule(
                        eff_models.model_routing,
                        default_actor=eff_models.actor,
                        default_clerk=eff_clerk,
                        fallback_reason="phase5_content_filter",
                        force_clerk_swap=True,
                    )
                    if fb_exec is None or profiles_match(fb_exec.clerk_profile, eff_clerk):
                        raise
                    p5_retry_kwargs["profile"] = fb_exec.clerk_profile
                    await phase5_runner(**p5_retry_kwargs)
            except Exception as exc:
                logger.warning(
                    "Phase 5 retry failed for campaign '%s' turn '%s'",
                    sanitize_log_value(campaign_id),
                    sanitize_log_value(turn_id),
                )
                raise HTTPException(
                    status_code=502,
                    detail="Post-turn state finalization failed. Please retry.",
                ) from exc

            telemetry_collector = active_turn_telemetry.get()
            if telemetry_collector is not None:
                final_telemetry = telemetry_collector.merge_retry_into(
                    saved_turn.telemetry, phase5_pending=False
                )
                repo.update_turn_telemetry(saved_turn.id, final_telemetry)

            bundle = repo.get_campaign_state_bundle(campaign_id, owner_id=current_user.id)
            return attach_prose_variety_summary(bundle)
    finally:
        active_turn_telemetry.reset(telemetry_tok)
