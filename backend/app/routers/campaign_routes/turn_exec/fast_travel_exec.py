"""Fast-track exit execution stage inside the campaign turn SSE/sync pipeline."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any
import uuid

from app.engine.fast_travel import simulate_fast_travel_turn
from app.routers.campaign_routes.prose_diagnostics_routes import (
    attach_delta_prose_variety_summary,
)
from app.routers.campaign_routes.slim_context import project_turn_delta_for_slim
from app.routers.campaign_routes.turn_exec.types import TurnExecutionContext


async def try_execute_fast_travel_stage(
    ctx: TurnExecutionContext,
) -> AsyncIterator[dict[str, Any]]:
    """Attempt zero-LLM fast-track exit travel; fall back silently when ineligible."""
    if not (ctx.req.fast_travel_edge_id and ctx.req.fast_travel_edge_id.strip()):
        return

    def _safe_load_char(cid: str):
        try:
            return ctx.repo.get_character(
                cid, campaign_id=ctx.campaign.id, valid_turn_ids=ctx.valid_turn_ids
            )
        except KeyError:
            return None

    turn_id = f"turn_{uuid.uuid4().hex[:10]}"
    res = simulate_fast_travel_turn(
        req=ctx.req,
        effective_prose_guidance=ctx.effective_prose_guidance,
        turn_id=turn_id,
        next_depth=ctx.next_depth,
        parent_turn=ctx.parent_turn,
        world=ctx.world,
        active_location=ctx.active_location,
        participants=ctx.participants,
        persona_snapshot=ctx.persona_snapshot,
        player_state=ctx.current_player_state,
        gm_unlocked_spatial=bool(ctx.campaign.world_settings.unlock_lore),
        has_whispers=bool(ctx.req.whispers or (ctx.decomposed_msg and ctx.decomposed_msg.whispers)),
        is_search_action=bool(ctx.req.search_action or ctx.is_search_action),
        is_narrator=bool(ctx.req.narrative_mode != "standard" or ctx.is_narrator),
        load_raw_shards_fn=lambda cid: ctx.repo.get_raw_campaign_character_memories(
            ctx.campaign.id, cid
        ),
        load_char_fn=_safe_load_char,
    )
    if not res.eligible or res.plan is None:
        return

    plan = res.plan
    user_message = (ctx.req.user_message or "").strip() or (
        f"I head through the {plan.edge.direction_label.lower()} into {plan.destination.name}."
    )
    saved_turn = ctx.repo.save_fast_travel_turn(
        turn_id=turn_id,
        campaign_id=ctx.campaign.id,
        parent_turn_id=ctx.parent_turn.id,
        depth_index=ctx.next_depth,
        user_message=user_message,
        pre_turn=plan.pre_turn,
        post_turn=plan.post_turn,
        world_snapshot=plan.world_snapshot,
        extra_character_states=plan.updated_character_states,
        updated_persona_turn_state=plan.updated_persona_turn_state,
        appointment_history_rows=plan.appointment_history_rows,
    )
    for cid in sorted(plan.modified_memory_char_ids):
        shards = plan.updated_raw_shards_by_char.get(cid)
        if shards is not None:
            await ctx.repo.aupdate_campaign_character_memories(
                ctx.campaign.id,
                cid,
                list(shards),
                owner_id=ctx.owner_id,
            )

    state_delta = ctx.repo.get_campaign_turn_delta(
        ctx.campaign.id, owner_id=ctx.owner_id
    )
    state_delta = attach_delta_prose_variety_summary(
        state_delta,
        branch_turns=[*ctx.branch_turns, state_delta.turn],
    )
    state_delta = project_turn_delta_for_slim(state_delta)
    masked_saved_turn = ctx.repo.mask_turn_node_for_player(
        ctx.campaign,
        saved_turn,
        branch_turns=[*ctx.branch_turns, saved_turn],
    )

    ctx.saved_turn = masked_saved_turn
    ctx.fast_travel_completed = True
    yield {"event": "turn_saved", "data": masked_saved_turn.model_dump()}
    yield {
        "event": "phase5_complete",
        "data": {
            "turn": state_delta.turn.model_dump(),
            "state_delta": state_delta.model_dump(),
        },
    }
