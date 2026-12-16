import type { CharacterScope } from "./character";
import type { PersonaAutonomousProfile } from "./persona";

export type AutonomyStance = "autonomous" | "cautious";
export type PovReplayMode = "cut" | "replay";

export interface PovHandoverBondDraft {
  target_actor_id: string;
  target_name: string;
  warmth: number;
  trust: number;
  respect: number;
  grievance: number;
  obligation: number;
  relationship_note: string;
}

export interface PovHandoverDraft {
  mood_label: string;
  valence: number;
  arousal: number;
  active_want: string;
  active_plan: string;
  bonds: PovHandoverBondDraft[];
  autonomy_stance: AutonomyStance;
}

export interface PovHandoverCacheEntry {
  campaign_id: string;
  turn_id: string;
  outgoing_actor_id: string;
  draft: PovHandoverDraft;
  source_hash: string;
  model_name: string;
  created_at: string;
}

export interface PovCandidateRecord {
  actor_id: string;
  name: string;
  tagline: string;
  portrait_url?: string | null;
  character_scope: CharacterScope;
  current_location_id: string;
  current_location_name: string;
  is_current_pov: boolean;
  is_in_transit: boolean;
  party_id?: string | null;
  party_name?: string | null;
  autonomy_stance: AutonomyStance;
}

export interface PovCandidatesResponse {
  active_pov_actor_id?: string | null;
  outgoing_actor_id?: string | null;
  outgoing_actor_name: string;
  outgoing_is_persona: boolean;
  outgoing_persona_has_minimum_profile: boolean;
  outgoing_persona_profile?: PersonaAutonomousProfile | null;
  active_leaf_turn_id?: string | null;
  pov_replay_mode: PovReplayMode;
  candidates: PovCandidateRecord[];
}

export interface PovHandoverSynthesizeRequest {
  force_refresh?: boolean;
  turn_id?: string | null;
}

export interface PovHandoverSynthesizeResponse {
  draft: PovHandoverDraft;
  cached: boolean;
  source_hash: string;
  turn_id: string;
  outgoing_actor_id: string;
}

export interface PovHandoverRefineRequest {
  draft: PovHandoverDraft;
  director_note: string;
}

export interface PovHandoverRefineResponse {
  draft: PovHandoverDraft;
}

export interface PovCampaignAutonomousProfileDraftRequest {
  director_note?: string | null;
  existing_profile?: PersonaAutonomousProfile | null;
}

export interface PovCampaignAutonomousProfileDraftResponse {
  profile: PersonaAutonomousProfile;
}

export interface PovCampaignAutonomousProfileSaveRequest {
  autonomous_profile: PersonaAutonomousProfile;
  save_to_master?: boolean;
}

export interface PovSwitchRequest {
  target_actor_id: string;
  handover_draft?: PovHandoverDraft | null;
  autonomy_stance?: AutonomyStance | null;
  skip_handover?: boolean;
  replay_mode?: PovReplayMode | null;
}
