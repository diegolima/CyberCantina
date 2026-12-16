"""Live viewpoint switching, handover synthesis/refinement, and mid-campaign Persona profile routes."""

from __future__ import annotations

import asyncio

from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field

from app.auth import get_current_user
from app.dependencies import get_effective_user_model_settings
from app.engine.llm_client import ContentFilterBlockedError
from app.engine.movement import get_in_transit_character_ids
from app.engine.pov_handover import (
    _format_witnessed_turn_for_actor,
    collect_witnessed_handover_context,
    compute_handover_source_hash,
    refine_handover_draft_with_note,
    resolve_outgoing_actor_identity,
    synthesize_handover_draft,
)
from app.routers.campaign_routes.guards import (
    campaign_error_boundary,
    owned_campaign_turn_lock,
    require_owned_campaign,
)
from app.routers.campaign_routes.prose_diagnostics_routes import attach_prose_variety_summary
from app.routers.campaign_routes.schemas_and_gate import logger, router
from app.routers.campaign_routes.turn_exec.types import assert_parent_turn_finalized
from app.schemas.actor_identity import resolve_turn_pov_actor_id
from app.schemas.auth import UserProfile
from app.schemas.character import CharacterScope
from app.schemas.persona import PersonaAutonomousProfile, has_minimum_autonomous_profile
from app.schemas.pov import AutonomyStance, PovHandoverDraft, PovReplayMode
from app.schemas.turn import CampaignStateBundle
from app.security.log_sanitize import sanitize_log_value
from app.wizards.persona_profile_wizard import draft_persona_autonomous_profile


class PovSwitchCandidate(BaseModel):
    actor_id: str
    name: str
    tagline: str = ""
    portrait_url: str | None = None
    character_scope: CharacterScope = "library"
    current_location_id: str
    current_location_name: str = ""
    is_current_pov: bool = False
    is_in_transit: bool = False
    party_id: str | None = None
    party_name: str | None = None
    autonomy_stance: AutonomyStance = "autonomous"


class PovCandidatesResponse(BaseModel):
    active_pov_actor_id: str | None = None
    outgoing_actor_id: str | None = None
    outgoing_actor_name: str = "Player"
    outgoing_is_persona: bool = False
    outgoing_persona_has_minimum_profile: bool = True
    outgoing_persona_profile: PersonaAutonomousProfile | None = None
    active_leaf_turn_id: str | None = None
    pov_replay_mode: PovReplayMode = "cut"
    candidates: list[PovSwitchCandidate] = Field(default_factory=list)


class PovHandoverSynthesizeRequest(BaseModel):
    force_refresh: bool = False
    turn_id: str | None = None


class PovHandoverSynthesizeResponse(BaseModel):
    draft: PovHandoverDraft
    cached: bool
    source_hash: str
    turn_id: str
    outgoing_actor_id: str


class PovHandoverRefineRequest(BaseModel):
    draft: PovHandoverDraft
    director_note: str = Field(..., min_length=1, max_length=1000)


class PovHandoverRefineResponse(BaseModel):
    draft: PovHandoverDraft


class CampaignPersonaAutonomousProfileDraftRequest(BaseModel):
    director_note: str | None = Field(default=None, max_length=1000)
    existing_profile: PersonaAutonomousProfile | None = None


class CampaignPersonaAutonomousProfileDraftResponse(BaseModel):
    profile: PersonaAutonomousProfile


class CampaignPersonaAutonomousProfileUpdateRequest(BaseModel):
    autonomous_profile: PersonaAutonomousProfile
    save_to_master: bool = False


class PovSwitchExecuteRequest(BaseModel):
    target_actor_id: str
    handover_draft: PovHandoverDraft | None = None
    autonomy_stance: AutonomyStance | None = None
    skip_handover: bool = False
    replay_mode: PovReplayMode | None = "cut"


def _resolve_active_pov(bundle: CampaignStateBundle) -> str | None:
    leaf = bundle.active_branch_turns[-1] if bundle.active_branch_turns else None
    return resolve_turn_pov_actor_id(
        getattr(bundle.campaign, "active_pov_actor_id", None),
        persona_character_id=bundle.campaign.persona_character_id,
        fallback_active_pov_actor_id=leaf.pov_actor_id if leaf is not None else None,
    )


def _active_participant_ids_set(repo: object, bundle: CampaignStateBundle) -> set[str]:
    conn_fn = getattr(repo, "_connect", None)
    if callable(conn_fn):
        conn = conn_fn()
        try:
            rows = conn.execute(
                """
                SELECT character_id
                FROM campaign_characters
                WHERE campaign_id = ? AND COALESCE(is_retired, 0) = 0
                """,
                (bundle.campaign.id,),
            ).fetchall()
            active = {str(r["character_id"]) for r in rows}
            if bundle.campaign.persona_character_id:
                active.add(bundle.campaign.persona_character_id)
            return active
        finally:
            conn.close()
    return set(bundle.character_records.keys())


@router.get("/api/campaigns/{campaign_id}/pov/candidates", response_model=PovCandidatesResponse)
def get_campaign_pov_candidates(
    campaign_id: str,
    current_user: UserProfile = Depends(get_current_user),
) -> PovCandidatesResponse:
    """List eligible active campaign actors and outgoing Persona readiness for viewpoint switching."""
    repo, _camp = require_owned_campaign(campaign_id, current_user.id)
    with campaign_error_boundary(not_found_detail="Campaign not found."):
        bundle = repo.get_campaign_state_bundle(campaign_id, owner_id=current_user.id)

    active_pov = _resolve_active_pov(bundle)
    persona_char_id = bundle.campaign.persona_character_id
    persona_snap = bundle.campaign.persona_snapshot
    outgoing_is_persona = bool(persona_char_id and active_pov == persona_char_id)
    outgoing_name = (
        persona_snap.name
        if outgoing_is_persona and persona_snap is not None
        else (
            bundle.character_records[active_pov].name
            if active_pov and active_pov in bundle.character_records
            else "Player"
        )
    )
    has_min = (
        True
        if not outgoing_is_persona
        else has_minimum_autonomous_profile(
            persona_snap.autonomous_profile if persona_snap is not None else None
        )
    )
    active_ids = _active_participant_ids_set(repo, bundle)
    loc_names = {loc.id: loc.name for loc in bundle.visible_locations}
    in_transit_ids = get_in_transit_character_ids(
        bundle.current_world_snapshot.parties or [],
        bundle.character_states,
        player_actor_id=active_pov,
        persona_character_id=persona_char_id,
    )
    party_by_member: dict[str, tuple[str, str]] = {}
    for p in bundle.current_world_snapshot.parties or ():
        for mid in p.member_ids:
            party_by_member[mid] = (p.id, p.name)

    candidates: list[PovSwitchCandidate] = []
    for cid, rec in bundle.character_records.items():
        if rec.pending_deletion or cid not in active_ids:
            continue
        st = bundle.character_states.get(cid)
        if st is None:
            continue
        p_info = party_by_member.get(cid)
        char_portrait = rec.portraits.get("default") or next(iter(rec.portraits.values()), None)
        portrait = (
            persona_snap.portrait_url
            if persona_char_id and cid == persona_char_id and persona_snap and persona_snap.portrait_url
            else char_portrait
        )
        candidates.append(
            PovSwitchCandidate(
                actor_id=cid,
                name=rec.name,
                tagline=rec.tagline,
                portrait_url=portrait,
                character_scope=rec.character_scope,
                current_location_id=st.current_location_id,
                current_location_name=loc_names.get(st.current_location_id, ""),
                is_current_pov=(cid == active_pov),
                is_in_transit=(cid in in_transit_ids),
                party_id=p_info[0] if p_info else None,
                party_name=p_info[1] if p_info else None,
                autonomy_stance=st.autonomy_stance,
            )
        )
    candidates.sort(key=lambda c: (not c.is_current_pov, c.name.casefold(), c.actor_id))
    return PovCandidatesResponse(
        active_pov_actor_id=active_pov,
        outgoing_actor_id=active_pov,
        outgoing_actor_name=outgoing_name,
        outgoing_is_persona=outgoing_is_persona,
        outgoing_persona_has_minimum_profile=has_min,
        outgoing_persona_profile=(
            persona_snap.autonomous_profile if persona_snap is not None else None
        ),
        active_leaf_turn_id=bundle.campaign.active_leaf_turn_id,
        pov_replay_mode=bundle.campaign.pov_replay_mode,
        candidates=candidates,
    )


@router.post(
    "/api/campaigns/{campaign_id}/pov/handover-synthesize",
    response_model=PovHandoverSynthesizeResponse,
)
async def synthesize_campaign_pov_handover(
    campaign_id: str,
    req: PovHandoverSynthesizeRequest | None = None,
    current_user: UserProfile = Depends(get_current_user),
) -> PovHandoverSynthesizeResponse:
    """Run or fetch cached target-independent CARE handover synthesis for the outgoing POV actor."""
    payload = req or PovHandoverSynthesizeRequest()
    repo, _camp = require_owned_campaign(campaign_id, current_user.id)
    with campaign_error_boundary(not_found_detail="Campaign or turn not found."):
        bundle = await asyncio.to_thread(
            repo.get_campaign_state_bundle, campaign_id, owner_id=current_user.id
        )
    outgoing_id = _resolve_active_pov(bundle)
    leaf = bundle.active_branch_turns[-1] if bundle.active_branch_turns else None
    target_turn = (
        next((t for t in bundle.active_branch_turns if t.id == payload.turn_id), None)
        if payload.turn_id
        else leaf
    )
    if not outgoing_id or target_turn is None:
        raise HTTPException(status_code=400, detail="Campaign has no active POV actor or leaf turn.")

    _, _, _, _, fp = resolve_outgoing_actor_identity(bundle, outgoing_actor_id=outgoing_id)
    witnessed, bond_targets, _ = collect_witnessed_handover_context(
        bundle, outgoing_actor_id=outgoing_id, target_turn=target_turn
    )
    expected_hash = compute_handover_source_hash(
        outgoing_actor_id=outgoing_id,
        turn_id=target_turn.id,
        profile_fingerprint=fp,
        witnessed_turns=witnessed,
        bond_target_ids=[tid for tid, _ in bond_targets],
    )
    if not payload.force_refresh:
        cached = await asyncio.to_thread(
            repo.get_pov_handover_cache,
            campaign_id,
            target_turn.id,
            outgoing_id,
            expected_source_hash=expected_hash,
        )
        if cached is not None:
            return PovHandoverSynthesizeResponse(
                draft=cached.draft,
                cached=True,
                source_hash=cached.source_hash,
                turn_id=target_turn.id,
                outgoing_actor_id=outgoing_id,
            )

    _eff_actor, eff_clerk, _, _ = get_effective_user_model_settings(current_user.id)
    try:
        draft, source_hash, model_name = await synthesize_handover_draft(
            bundle,
            outgoing_actor_id=outgoing_id,
            target_turn=target_turn,
            profile=eff_clerk,
        )
    except ContentFilterBlockedError as exc:
        raise HTTPException(
            status_code=422,
            detail="Handover synthesis was blocked by provider content filtering.",
        ) from exc
    except Exception as exc:
        logger.exception("Handover synthesis failed: %s", sanitize_log_value(str(exc)))
        raise HTTPException(
            status_code=502,
            detail="Failed to synthesize handover state. Check your model provider or use Skip / Keep Baseline.",
        ) from exc

    await asyncio.to_thread(
        repo.upsert_pov_handover_cache,
        campaign_id,
        target_turn.id,
        outgoing_id,
        draft,
        source_hash=source_hash,
        model_name=model_name,
    )
    return PovHandoverSynthesizeResponse(
        draft=draft,
        cached=False,
        source_hash=source_hash,
        turn_id=target_turn.id,
        outgoing_actor_id=outgoing_id,
    )


@router.post(
    "/api/campaigns/{campaign_id}/pov/handover-refine",
    response_model=PovHandoverRefineResponse,
)
async def refine_campaign_pov_handover(
    campaign_id: str,
    req: PovHandoverRefineRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> PovHandoverRefineResponse:
    """Statelessly refine a handover draft with a director note without touching GM chat history."""
    repo, _camp = require_owned_campaign(campaign_id, current_user.id)
    bundle = await asyncio.to_thread(
        repo.get_campaign_state_bundle, campaign_id, owner_id=current_user.id
    )
    outgoing_id = _resolve_active_pov(bundle)
    if not outgoing_id:
        raise HTTPException(status_code=400, detail="Campaign has no active POV actor.")
    _eff_actor, eff_clerk, _, _ = get_effective_user_model_settings(current_user.id)
    try:
        refined = await refine_handover_draft_with_note(
            bundle,
            outgoing_actor_id=outgoing_id,
            current_draft=req.draft,
            director_note=req.director_note,
            profile=eff_clerk,
        )
        return PovHandoverRefineResponse(draft=refined)
    except ContentFilterBlockedError as exc:
        raise HTTPException(
            status_code=422,
            detail="Handover refinement was blocked by provider content filtering.",
        ) from exc
    except Exception as exc:
        logger.exception("Handover refine failed: %s", sanitize_log_value(str(exc)))
        raise HTTPException(
            status_code=502,
            detail="Failed to refine handover draft. Check your model provider and try again.",
        ) from exc


@router.post(
    "/api/campaigns/{campaign_id}/pov/persona-autonomous-profile/draft",
    response_model=CampaignPersonaAutonomousProfileDraftResponse,
)
async def draft_campaign_persona_autonomous_profile_endpoint(
    campaign_id: str,
    req: CampaignPersonaAutonomousProfileDraftRequest | None = None,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignPersonaAutonomousProfileDraftResponse:
    """Draft or note-refine the campaign Persona's Autonomous Profile from persona_bio and witnessed turns."""
    payload = req or CampaignPersonaAutonomousProfileDraftRequest()
    repo, camp = require_owned_campaign(campaign_id, current_user.id)
    persona_snap = camp.persona_snapshot
    if not camp.persona_character_id or persona_snap is None:
        raise HTTPException(
            status_code=400,
            detail="Character-start campaigns have no bound player Persona to configure.",
        )
    bundle = await asyncio.to_thread(
        repo.get_campaign_state_bundle, campaign_id, owner_id=current_user.id
    )
    witnessed, _, _ = collect_witnessed_handover_context(
        bundle, outgoing_actor_id=camp.persona_character_id
    )
    all_characters = list(bundle.character_records.values())
    excerpts = [
        _format_witnessed_turn_for_actor(t, camp.persona_character_id or "", all_characters)
        for t in witnessed[-8:]
    ]
    world = await asyncio.to_thread(repo.get_world, camp.world_id, owner_id=current_user.id)
    eff_actor, *_ = get_effective_user_model_settings(current_user.id)
    try:
        profile_out = await draft_persona_autonomous_profile(
            name=persona_snap.name,
            tagline=persona_snap.tagline,
            species=persona_snap.species,
            pronouns=persona_snap.pronouns,
            persona_bio=persona_snap.persona_bio,
            tags=persona_snap.tags,
            lore_entries=persona_snap.lore_entries,
            world=world,
            existing_profile=payload.existing_profile or persona_snap.autonomous_profile,
            director_note=payload.director_note,
            witnessed_turn_excerpts=excerpts,
            profile=eff_actor,
        )
        return CampaignPersonaAutonomousProfileDraftResponse(profile=profile_out)
    except ContentFilterBlockedError as exc:
        raise HTTPException(
            status_code=422,
            detail="Autonomous profile generation was blocked by provider content filtering.",
        ) from exc
    except Exception as exc:
        logger.exception("Campaign autonomous profile draft failed: %s", sanitize_log_value(str(exc)))
        raise HTTPException(
            status_code=502,
            detail="Failed to draft autonomous profile. Check your model provider and try again.",
        ) from exc


@router.put(
    "/api/campaigns/{campaign_id}/pov/persona-autonomous-profile",
    response_model=CampaignStateBundle,
)
async def save_campaign_persona_autonomous_profile_endpoint(
    campaign_id: str,
    req: CampaignPersonaAutonomousProfileUpdateRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Save the campaign Persona's Autonomous Profile (with optional update back to master Persona)."""
    async with owned_campaign_turn_lock(campaign_id, current_user.id) as (repo, _camp):
        with campaign_error_boundary(
            not_found_detail="Campaign not found.",
            bad_request_detail="Invalid autonomous profile update.",
            conflict_detail="Autonomous Profile requires Core Demeanor, >=1 Communication Style, and CARE baseline.",
        ):
            bundle = await asyncio.to_thread(
                repo.save_campaign_persona_autonomous_profile,
                campaign_id,
                req.autonomous_profile,
                save_to_master=req.save_to_master,
                owner_id=current_user.id,
            )
            return attach_prose_variety_summary(bundle)


@router.post("/api/campaigns/{campaign_id}/pov/switch", response_model=CampaignStateBundle)
async def switch_campaign_pov_endpoint(
    campaign_id: str,
    req: PovSwitchExecuteRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Atomically switch active viewpoint to target_actor_id and seed outgoing handover state."""
    async with owned_campaign_turn_lock(campaign_id, current_user.id) as (repo, camp):
        if camp.active_leaf_turn_id:
            leaf_turn = await asyncio.to_thread(repo.get_turn_node, camp.active_leaf_turn_id)
            assert_parent_turn_finalized(leaf_turn)
        with campaign_error_boundary(
            not_found_detail="Campaign or target character not found.",
            bad_request_detail="Invalid viewpoint switch request.",
        ):
            switched = await asyncio.to_thread(
                repo.switch_campaign_pov,
                campaign_id,
                req.target_actor_id,
                handover_draft=req.handover_draft,
                autonomy_stance=req.autonomy_stance,
                skip_handover=req.skip_handover,
                replay_mode=req.replay_mode,
                owner_id=current_user.id,
            )
            return attach_prose_variety_summary(switched)
