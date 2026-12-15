export const USER_PARTY_MEMBER_ID = "user" as const;
export const SECRET_ROUTINE_LOCATION_SENTINEL = "__secret__" as const;

export type TravelIntent = "default" | "stay_behind" | "follow_player" | "excuse_self";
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
  | "paused_in_npc_party"
  | "waiting_at_threshold"
  | "blocked";

export const PAUSED_IN_PARTY_STATUSES: readonly MovementPlanStatus[] = [
  "paused_in_player_party",
  "paused_in_npc_party",
];

export function isPlanPausedInParty(
  plan: Pick<MovementPlan, "status"> | null | undefined
): boolean {
  return Boolean(plan && PAUSED_IN_PARTY_STATUSES.includes(plan.status));
}
export type MovementEventKind =
  | "moved"
  | "in_transit"
  | "arrived_destination"
  | "arrived_at_player_location"
  | "excused_departure"
  | "route_departure"
  | "appointment_started"
  | "appointment_partial_started"
  | "appointment_promoted"
  | "appointment_ended_early"
  | "appointment_completed"
  | "appointment_missed"
  | "auto_extracted_routine"
  | "auto_extracted_appointment"
  | "rerouted"
  | "knocked_at_threshold"
  | "blocked";

export interface MovementLinkOverride {
  from_location_id: string;
  to_location_id: string;
  bidirectional: boolean;
}

export interface RoutineEntry {
  target_time: string;
  location_id: string;
  label?: string | null;
  days_of_week?: number[] | null;
}

export type AppointmentAttendeeKind = "player" | "character" | "party";
export type AppointmentStatus = "pending" | "ongoing_partial" | "ongoing";
export type AppointmentEndRequestReason =
  | "explicit_end"
  | "manual_end"
  | "route_override";

export interface AppointmentAttendee {
  kind: AppointmentAttendeeKind;
  id: string;
  fallback_member_ids?: string[];
}

export interface AppointmentEntry {
  id: string;
  scheduled_arrival_at: string;
  location_id: string;
  label?: string | null;
  linger_minutes?: number;
  grace_minutes?: number;
  meeting_with?: AppointmentAttendee[];
  status?: AppointmentStatus;
  group_id?: string | null;
  arrived_at?: string | null;
  started_at?: string | null;
  attended_ids?: string[];
  separated_since_at?: string | null;
  end_requested_at?: string | null;
  end_request_reason?: AppointmentEndRequestReason | null;
  meeting_with_hidden?: boolean;
}

export interface RouteStop {
  location_id: string;
  label?: string | null;
  linger_minutes: number;
}

export interface StartingRoutineSpec {
  routine_entries: RoutineEntry[];
  unit_speed_modifier?: number;
  inherit_default_link_overrides?: boolean;
}

export interface CharacterDefaultRoutineSpec {
  routine_entries: RoutineEntry[];
  unit_speed_modifier: number;
  known_secret_links: MovementLinkOverride[];
  bypass_blocked_links: MovementLinkOverride[];
}

export interface MovementPlan {
  mode?: MovementPlanMode;
  target_location_ids: string[];
  route_stops?: RouteStop[];
  loop: boolean;
  dwell_minutes: number;
  unit_speed_modifier: number;
  known_secret_links: MovementLinkOverride[];
  bypass_blocked_links: MovementLinkOverride[];
  routine_entries?: RoutineEntry[];
  appointments?: AppointmentEntry[];
  active_appointment_id?: string | null;
  route_suspended_by_appointment_id?: string | null;
  status: MovementPlanStatus;
  status_reason?: string | null;
  blocked_target_location_id?: string | null;
  target_index: number;
  waypoints: string[];
  leg_elapsed_minutes: number;
  dwell_remaining_minutes: number;
  in_transit: boolean;
  depart_next_turn?: boolean;
  scheduled_departure_at?: string | null;
  scheduled_arrival_at?: string | null;
  delayed_target_location_id?: string | null;
  delayed_target_time?: string | null;
  delayed_label?: string | null;
  intended_departure_time?: string | null;
  late_by_minutes?: number;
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
  clear_route?: boolean;
  clear_routine?: boolean;
  clear_appointments?: boolean;
  mode?: MovementPlanMode;
  target_location_ids?: string[];
  route_stops?: RouteStop[];
  routine_entries?: RoutineEntry[];
  appointments?: AppointmentEntry[];
  loop?: boolean;
  dwell_minutes?: number;
  unit_speed_modifier?: number;
  known_secret_links?: MovementLinkOverride[];
  bypass_blocked_links?: MovementLinkOverride[];
  depart_next_turn?: boolean;
  mirror_to_attendees?: boolean;
  end_appointment_id?: string | null;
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
  routine?: StartingRoutineSpec | null;
}

export interface LocationOverrideOptions {
  move_mode?: LocationOverrideMoveMode;
  accompanying_character_ids?: string[];
}

export interface MovementPlanSuggestPayload {
  unit_kind: "party" | "character";
  unit_id?: string | null;
  unit_name?: string | null;
  member_ids?: string[];
  start_location_id?: string | null;
  shared_goal?: string | null;
  preferred_mode?: MovementPlanMode | null;
  preferred_layer?: "routine" | "route" | null;
  hint?: string | null;
  character_summary?: string | null;
  known_secret_links?: MovementLinkOverride[];
  bypass_blocked_links?: MovementLinkOverride[];
}

export interface MovementPlanSuggestResponse {
  mode: MovementPlanMode;
  routine_entries: RoutineEntry[];
  route_stops?: RouteStop[];
  target_location_ids: string[];
  loop: boolean;
  dwell_minutes: number;
  unit_speed_modifier: number;
  rationale: string;
  clock_parseable: boolean;
}

export type ScheduleImportCategory = "appointments" | "routine" | "route";

export type ScheduleCopySourcePlan = Partial<
  Pick<
    MovementPlan,
    | "appointments"
    | "routine_entries"
    | "route_stops"
    | "target_location_ids"
    | "dwell_minutes"
    | "loop"
  >
>;

export interface ScheduleCopySource {
  unitKind: "solo" | "party";
  unitId: string;
  unitName: string;
  isPausedInParty?: boolean;
  plan: ScheduleCopySourcePlan | null;
}
