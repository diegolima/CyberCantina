export const USER_PARTY_MEMBER_ID = "user" as const;

export type TravelIntent = "default" | "stay_behind" | "follow_player";
export type PartyInviteDecision = "accept" | "refuse";
export type PartyActionKind = "invite" | "leave" | "kick" | "disband";
export type PartyActionSource = "slash_command" | "party_modal";
export type LocationOverrideMoveMode = "party" | "alone" | "subset";
export type MovementPlanMode = "manual" | "routine";
export type MovementPlanStatus =
  | "moving"
  | "dwelling"
  | "arrived"
  | "paused_on_scene"
  | "paused_in_player_party"
  | "blocked";
export type MovementEventKind =
  | "moved"
  | "in_transit"
  | "arrived_destination"
  | "arrived_at_player_location"
  | "rerouted"
  | "blocked";

export interface MovementLinkOverride {
  from_location_id: string;
  to_location_id: string;
  bidirectional: boolean;
}

export interface MovementPlan {
  mode?: MovementPlanMode;
  target_location_ids: string[];
  loop: boolean;
  dwell_minutes: number;
  unit_speed_modifier: number;
  known_secret_links: MovementLinkOverride[];
  bypass_blocked_links: MovementLinkOverride[];
  status: MovementPlanStatus;
  status_reason?: string | null;
  target_index: number;
  waypoints: string[];
  leg_elapsed_minutes: number;
  dwell_remaining_minutes: number;
  in_transit: boolean;
}

export interface MovementEvent {
  unit_kind: "party" | "solo";
  unit_id: string;
  unit_name: string;
  party_id?: string | null;
  character_id?: string | null;
  kind: MovementEventKind;
  from_location_id: string;
  to_location_id: string;
  next_waypoint_id?: string | null;
  progress_ratio?: number | null;
  note?: string;
}

export interface MovementPlanUpdatePayload {
  clear?: boolean;
  target_location_ids?: string[];
  loop?: boolean;
  dwell_minutes?: number;
  unit_speed_modifier?: number;
  known_secret_links?: MovementLinkOverride[];
  bypass_blocked_links?: MovementLinkOverride[];
}

export interface PartyRecord {
  id: string;
  name: string;
  member_ids: string[];
  leader_id: string;
  location_id: string;
  shared_goal?: string | null;
  formed_at_turn_id?: string | null;
  movement_plan?: MovementPlan | null;
}

export interface PartyActionSpec {
  kind: PartyActionKind;
  target_character_ids: string[];
  message?: string | null;
  source?: PartyActionSource;
}

export interface PartyInviteOutcome {
  character_id: string;
  character_name: string;
  decision: PartyInviteDecision;
  reason: string;
  joined_party_id?: string | null;
}

export interface PartyEventDelta {
  action_kind?: PartyActionKind | null;
  invite_outcomes: PartyInviteOutcome[];
  formed_party_ids: string[];
  updated_party_ids: string[];
  disbanded_party_ids: string[];
  departed_member_ids: string[];
  stayed_behind_ids: string[];
  followed_player_ids: string[];
  notes: string[];
  movement_events?: MovementEvent[];
}

export interface CreateNpcPartyPayload {
  member_ids: string[];
  name?: string | null;
  shared_goal?: string | null;
  movement_plan?: MovementPlanUpdatePayload | null;
  inherit_leader_movement_plan?: boolean;
}

export interface StartingNpcPartySpec {
  member_ids: string[];
  location_id?: string | null;
  leader_id?: string | null;
  name?: string | null;
  shared_goal?: string | null;
}

export interface LocationOverrideOptions {
  move_mode?: LocationOverrideMoveMode;
  accompanying_character_ids?: string[];
}
