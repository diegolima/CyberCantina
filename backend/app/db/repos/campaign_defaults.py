"""Initial campaign defaults derived from base WorldGlobalRules."""

from __future__ import annotations

from app.schemas.turn import CampaignWorldSettings, NarrativeVoice
from app.schemas.world import WorldGlobalRules


def build_initial_campaign_world_settings(
    rules: WorldGlobalRules,
    narrative_voice: NarrativeVoice,
) -> CampaignWorldSettings:
    """Build initial per-campaign world settings copied from WorldGlobalRules defaults."""
    return CampaignWorldSettings(
        describe_on_first_visit=getattr(rules, "describe_on_first_visit", True),
        auto_spawn_props_on_search_crit=getattr(
            rules, "auto_spawn_props_on_search_crit", False
        ),
        auto_extract_party_routines=getattr(
            rules, "auto_extract_party_routines", False
        ),
        auto_extract_appointments=getattr(
            rules, "auto_extract_appointments", False
        ),
        remote_comms_enabled=getattr(rules, "remote_comms_enabled", True),
        remote_comms_medium=str(getattr(rules, "remote_comms_medium", "") or "").strip()[:60],
        narrative_voice=narrative_voice,
        prose_auto_guidance_enabled=True,
        prose_auto_sensitivity="gentle",
    )
