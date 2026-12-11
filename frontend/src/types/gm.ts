import type {
  AppointmentEntry,
  MovementPlanMode,
  RouteStop,
  RoutineEntry,
} from "./party";
import type { CampaignStateBundle } from "./turn";
import type { WorldLoreCategory, WorldLoreNodeDraft } from "./world";

export type GmModelRole = "primary" | "clerk";

export type GmCodexProposalStatus = "pending" | "confirmed" | "cancelled";

export type GmMentionKind =
  | "character"
  | "persona"
  | "lore"
  | "location"
  | "container"
  | "turn"
  | "mechanic";

export type GmMentionCategory =
  | "characters"
  | "lore"
  | "locations"
  | "containers"
  | "turns"
  | "mechanics";

export interface GmMentionRef {
  kind: GmMentionKind;
  id: string;
  label: string;
}

export interface GmMentionCandidate {
  kind: GmMentionKind;
  category: GmMentionCategory;
  id: string;
  label: string;
  subtitle: string;
  badge: string;
}

export interface GmSourceRef {
  kind: string;
  id: string;
  label: string;
}

export interface GmCodexDuplicateMatch {
  id: string;
  title: string;
  category: WorldLoreCategory;
  is_base_world: boolean;
  match_reason: string;
}

export interface GmCodexProposal {
  id: string;
  status: GmCodexProposalStatus;
  draft: WorldLoreNodeDraft;
  source_turns: number[];
  duplicate_matches: GmCodexDuplicateMatch[];
  replace_lore_id?: string | null;
  saved_lore_id?: string | null;
  created_at: string;
}

export interface GmCodexDraftResponse {
  message_id: string;
  proposal: GmCodexProposal;
}

export interface GmStreamCodexProposalEvent {
  message_id: string;
  proposal: GmCodexProposal;
}

export type GmMovementPlanAction =
  | "set"
  | "clear"
  | "clear_route"
  | "clear_routine"
  | "clear_appointments";

export interface GmMovementPlanProposalDraft {
  unit_kind: "party" | "character";
  unit_id: string;
  unit_name: string;
  action: GmMovementPlanAction;
  mode: MovementPlanMode;
  target_location_ids: string[];
  route_stops?: RouteStop[];
  routine_entries: RoutineEntry[];
  appointments?: AppointmentEntry[];
  loop: boolean;
  dwell_minutes: number;
  depart_next_turn?: boolean;
  mirror_to_attendees?: boolean;
  unit_speed_modifier: number;
  rationale: string;
}

export interface GmMovementProposal {
  id: string;
  status: GmCodexProposalStatus;
  draft: GmMovementPlanProposalDraft;
  has_hidden_secret_stops?: boolean;
  validation_warning?: string | null;
  created_at: string;
}

export interface GmMovementProposalConfirmPayload {
  proposal_message_id?: string | null;
  draft?: GmMovementPlanProposalDraft | null;
}

export interface GmMovementProposalConfirmResponse {
  bundle: CampaignStateBundle;
  proposal: GmMovementProposal;
}

export interface GmStreamMovementProposalEvent {
  message_id: string;
  proposal: GmMovementProposal;
}

export interface CampaignWorldLoreEntryUpsertResponse {
  bundle: CampaignStateBundle;
  saved_lore_id: string;
  proposal?: GmCodexProposal | null;
}

export interface GmChatMessage {
  id: string;
  campaign_id: string;
  anchor_turn_id: string | null;
  role: "user" | "assistant";
  content: string;
  mentions: GmMentionRef[];
  sources: GmSourceRef[];
  proposals?: GmCodexProposal[];
  movement_proposals?: GmMovementProposal[];
  created_at: string;
}

export interface GmMessagesResponse {
  messages: GmChatMessage[];
  unlock_lore: boolean;
  gm_model_role: GmModelRole;
  gm_model_name: string;
  gm_temperature: number;
  gm_max_tokens: number;
  gm_tools_enabled?: boolean;
}

export interface GmMentionsResponse {
  items: GmMentionCandidate[];
}

export interface GmStreamMetaEvent {
  unlock_lore: boolean;
  model_role: GmModelRole;
  model: string;
  temperature: number;
  max_tokens: number;
  tools_enabled?: boolean;
  pinned_mentions: GmSourceRef[];
  retrieved_sources: GmSourceRef[];
}

export interface GmStreamToolStatusEvent {
  tool_name: string;
  label: string;
  phase: "running" | "done";
}

export interface GmStreamNoticeEvent {
  detail: string;
}

export interface GmStreamDoneEvent {
  user_message: GmChatMessage;
  assistant_message: GmChatMessage;
}
