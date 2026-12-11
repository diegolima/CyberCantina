"""Campaign prose slop diagnostics endpoint and router-layer summary/snooze helpers."""

from __future__ import annotations

from collections.abc import Sequence

from fastapi import Depends, HTTPException, Query

from app.auth import get_current_user
from app.dependencies import get_repo
from app.routers.campaign_routes.schemas_and_gate import (
    CampaignWorldSettingsPatchRequest,
    _resolve_facade_attr,
    router,
)
from app.schemas.auth import UserProfile
from app.schemas.prose_diagnostics import (
    ProseAutoSnoozeRecord,
    ProseDiagnosticsResponse,
)
from app.schemas.turn import (
    CampaignStateBundle,
    CampaignTurnDelta,
    CampaignWorldSettings,
    TurnNodeRecord,
)
from app.services.prose_auto_guidance import (
    build_prose_variety_summary,
    build_prose_variety_summary_from_turns,
)
from app.services.prose_diagnostics import analyze_campaign_prose
from app.services.prose_diagnostics_core import normalize_prose_hint_id


def attach_prose_variety_summary(bundle: CampaignStateBundle) -> CampaignStateBundle:
    """Attach computed ProseVarietySummary to a CampaignStateBundle at the router layer."""
    if not isinstance(bundle, CampaignStateBundle):
        return bundle
    summary = build_prose_variety_summary(bundle)
    return bundle.model_copy(update={"prose_variety_summary": summary})


def attach_delta_prose_variety_summary(
    delta: CampaignTurnDelta,
    *,
    branch_turns: Sequence[TurnNodeRecord],
) -> CampaignTurnDelta:
    """Attach computed ProseVarietySummary to a slim CampaignTurnDelta using in-memory turns."""
    if not isinstance(delta, CampaignTurnDelta):
        return delta
    summary = build_prose_variety_summary_from_turns(
        campaign=delta.campaign,
        branch_turns=branch_turns,
        character_records=delta.character_records,
        visible_locations=delta.visible_locations,
        present_character_ids=delta.present_character_ids,
        active_location=delta.active_location,
    )
    return delta.model_copy(update={"prose_variety_summary": summary})


def merge_prose_auto_snoozes(
    existing: Sequence[ProseAutoSnoozeRecord],
    req: CampaignWorldSettingsPatchRequest,
) -> list[ProseAutoSnoozeRecord]:
    """Merge full-replace, upsert, and unmute snooze patch directives safely (capped at 30)."""
    snoozes = (
        list(req.prose_auto_snoozes)
        if req.prose_auto_snoozes is not None
        else list(existing)
    )
    if req.remove_prose_auto_snooze_hint_id:
        target_id = normalize_prose_hint_id(req.remove_prose_auto_snooze_hint_id.strip())
        snoozes = [s for s in snoozes if normalize_prose_hint_id(s.hint_id) != target_id]
    if req.add_prose_auto_snooze is not None:
        added = req.add_prose_auto_snooze
        added_norm = normalize_prose_hint_id(added.hint_id)
        snoozes = [s for s in snoozes if normalize_prose_hint_id(s.hint_id) != added_norm]
        snoozes.append(added)
    return snoozes[-30:]


def apply_campaign_world_settings_patch(
    existing: CampaignWorldSettings,
    req: CampaignWorldSettingsPatchRequest,
) -> CampaignWorldSettings:
    """Construct forward-only updated CampaignWorldSettings preserving omitted fields."""
    next_routing_mode = (
        req.routing_mode if req.routing_mode is not None else existing.routing_mode
    )
    if next_routing_mode in ("auto", "off"):
        next_pinned_rule_id = None
    elif req.pinned_routing_rule_id is not None:
        next_pinned_rule_id = req.pinned_routing_rule_id.strip() or None
    else:
        next_pinned_rule_id = existing.pinned_routing_rule_id

    return CampaignWorldSettings(
        describe_on_first_visit=(
            req.describe_on_first_visit
            if req.describe_on_first_visit is not None
            else existing.describe_on_first_visit
        ),
        unlock_lore=(
            req.unlock_lore if req.unlock_lore is not None else existing.unlock_lore
        ),
        auto_spawn_props_on_search_crit=(
            req.auto_spawn_props_on_search_crit
            if req.auto_spawn_props_on_search_crit is not None
            else existing.auto_spawn_props_on_search_crit
        ),
        auto_extract_party_routines=(
            req.auto_extract_party_routines
            if req.auto_extract_party_routines is not None
            else existing.auto_extract_party_routines
        ),
        auto_extract_appointments=(
            req.auto_extract_appointments
            if req.auto_extract_appointments is not None
            else existing.auto_extract_appointments
        ),
        remote_comms_enabled=(
            req.remote_comms_enabled
            if req.remote_comms_enabled is not None
            else existing.remote_comms_enabled
        ),
        remote_comms_medium=(
            req.remote_comms_medium
            if req.remote_comms_medium is not None
            else existing.remote_comms_medium
        ),
        narrative_voice=existing.narrative_voice,
        routing_mode=next_routing_mode,
        pinned_routing_rule_id=next_pinned_rule_id,
        prose_auto_guidance_enabled=(
            req.prose_auto_guidance_enabled
            if req.prose_auto_guidance_enabled is not None
            else existing.prose_auto_guidance_enabled
        ),
        prose_auto_sensitivity=(
            req.prose_auto_sensitivity
            if req.prose_auto_sensitivity is not None
            else existing.prose_auto_sensitivity
        ),
        prose_auto_snoozes=merge_prose_auto_snoozes(
            existing.prose_auto_snoozes or [], req
        ),
    )


@router.get(
    "/api/campaigns/{campaign_id}/prose-diagnostics",
    response_model=ProseDiagnosticsResponse,
)
def get_campaign_prose_diagnostics(
    campaign_id: str,
    window: int = Query(default=20, ge=5, le=50),
    leaf_turn_id: str | None = Query(default=None),
    current_user: UserProfile = Depends(get_current_user),
) -> ProseDiagnosticsResponse:
    """Return clean-room statistical prose repetition diagnostics for a campaign branch window."""
    repo = _resolve_facade_attr("get_repo", get_repo)()
    try:
        bundle = repo.get_campaign_state_bundle(campaign_id, owner_id=current_user.id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Campaign not found.") from exc
    except RuntimeError as exc:
        if leaf_turn_id is not None:
            raise HTTPException(status_code=404, detail="Turn not found in campaign.") from exc
        return ProseDiagnosticsResponse(
            campaign_id=campaign_id,
            leaf_turn_id=None,
            window_requested=window,
            analyzed_turn_count=0,
            total_words=0,
            total_sentences=0,
            lexical_diversity_mattr=0.0,
            overall_status="insufficient_data",
        )

    try:
        return analyze_campaign_prose(
            bundle,
            window=window,
            leaf_turn_id=leaf_turn_id,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Turn not found in campaign.") from exc
