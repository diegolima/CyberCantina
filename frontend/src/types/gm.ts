import type { VoiceAnchor } from "./affective";
import type { CampaignChapterRecord } from "./chapter";
import type {
  CharacterJoinEntryMode,
  ItemInstance,
  MemoryShard,
} from "./character";
import type {
  AppointmentEntry,
  MovementPlanMode,
  RouteStop,
  RoutineEntry,
} from "./party";
import type { CampaignStateBundle } from "./turn";
import type { WorldLoreCategory, WorldLoreNodeDraft } from "./world";

export type GmModelRole = "primary" | "clerk";
export type GmModelOverride = "default" | "chapter";

export type GmCodexProposalStatus = "pending" | "confirmed" | "cancelled";

export type GmMentionKind =
  | "character"
  | "persona"
  | "lore"
  | "location"
  | "container"
  | "turn"
  | "chapter"
  | "mechanic";

export type GmMentionCategory =
  | "characters"
  | "lore"
  | "locations"
  | "containers"
  | "turns"
  | "chapters"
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

export type GmChapterChangeField =
  | "title"
  | "summary"
  | "prose_hunk"
  | "novel_prose_replace";

export interface GmChapterChangeItem {
  change_id: string;
  field: GmChapterChangeField;
  label: string;
  before_text: string;
  after_text: string;
  context_before?: string;
  context_after?: string;
  rationale?: string;
  applied?: boolean;
}

export interface GmChapterProposal {
  id: string;
  status: GmCodexProposalStatus;
  chapter_id: string;
  chapter_number: number;
  chapter_title: string;
  start_turn_depth: number;
  end_turn_depth: number;
  snapshot_hash: string;
  rationale?: string;
  changes: GmChapterChangeItem[];
  created_at: string;
}

export interface GmChapterProposalConfirmPayload {
  proposal_message_id?: string | null;
  selected_change_ids: string[];
  edited_values?: Record<string, string>;
}

export interface GmChapterProposalConfirmResponse {
  bundle: CampaignStateBundle;
  proposal: GmChapterProposal;
  chapter: CampaignChapterRecord;
}

export interface GmStreamChapterProposalEvent {
  message_id: string;
  proposal: GmChapterProposal;
}

export type GmSpatialAccessChangeKind =
  | "world_unblocked"
  | "world_relocked"
  | "world_lock_reset"
  | "actor_access_granted"
  | "actor_access_revoked"
  | "bind_item_key"
  | "unbind_item_key";

export type GmSpatialAccessProposalStatus = "pending" | "confirmed" | "cancelled";

export interface GmSpatialAccessChangeItem {
  id: string;
  kind: GmSpatialAccessChangeKind;
  from_location_id: string;
  to_location_id: string;
  from_location_name: string;
  to_location_name: string;
  bidirectional: boolean;
  actor_id?: string | null;
  actor_name?: string | null;
  item_id?: string | null;
  item_name?: string | null;
  include: boolean;
}

export interface GmSpatialAccessProposalDraft {
  summary: string;
  rationale: string;
  changes: GmSpatialAccessChangeItem[];
  source_turns: number[];
}

export interface GmSpatialAccessProposal {
  id: string;
  status: GmSpatialAccessProposalStatus;
  draft: GmSpatialAccessProposalDraft;
  masked_secret?: boolean;
  created_at: string;
}

export interface GmSpatialAccessProposalConfirmPayload {
  proposal_message_id?: string | null;
  draft?: GmSpatialAccessProposalDraft | null;
}

export interface GmSpatialAccessProposalConfirmResponse {
  bundle: CampaignStateBundle;
  proposal: GmSpatialAccessProposal;
}

export interface GmStreamSpatialAccessProposalEvent {
  message_id: string;
  proposal: GmSpatialAccessProposal;
}

export type GmCharacterProposalStatus = "pending" | "confirmed" | "cancelled";

export interface GmCharacterProposalDraft {
  name: string;
  tagline: string;
  address_aliases: string[];
  species: string;
  pronouns: string;
  sex: string;
  age: string;
  core_persona: string;
  voice_anchors: VoiceAnchor[];
  temperament_archetype: string;
  distinctive_features: string[];
  personality_traits: string[];
  communication_style: string[];
  equipped: ItemInstance[];
  memory_shards: MemoryShard[];
  location_id: string;
  location_name: string;
  entry_mode: CharacterJoinEntryMode;
  suppress_arrival_cue: boolean;
  arc_objective_summary?: string | null;
  arc_objective_deadline?: string | null;
  active_want?: string | null;
  active_plan?: string | null;
  source_turns: number[];
  rationale: string;
}

export interface GmCharacterProposal {
  id: string;
  status: GmCharacterProposalStatus;
  draft: GmCharacterProposalDraft;
  duplicate_name_warning?: string | null;
  created_character_id?: string | null;
  resolved_at?: string | null;
  created_at: string;
  masked_secret?: boolean;
}

export interface GmCharacterProposalConfirmPayload {
  proposal_message_id?: string | null;
  draft?: GmCharacterProposalDraft | null;
}

export interface GmCharacterProposalConfirmResponse {
  bundle: CampaignStateBundle;
  proposal: GmCharacterProposal;
}

export interface GmStreamCharacterProposalEvent {
  message_id: string;
  proposal: GmCharacterProposal;
}

export interface GmStreamChapterModelHintEvent {
  message_id?: string;
  model_name: string;
  context_size?: number | null;
}

export interface PendingGmChapterLaunch {
  chapterId: string;
  chapterNumber: number;
  title: string;
  nonce: number;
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
  chapter_proposals?: GmChapterProposal[];
  spatial_access_proposals?: GmSpatialAccessProposal[];
  character_proposals?: GmCharacterProposal[];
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
  chapter_model_available?: boolean;
  chapter_model_name?: string;
  chapter_model_context_size?: number | null;
  chapter_model_warning?: string | null;
}

export interface GmMentionsResponse {
  items: GmMentionCandidate[];
}

export interface GmStreamMetaEvent {
  unlock_lore: boolean;
  model_role: GmModelRole;
  model: string;
  model_override?: GmModelOverride;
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
  code?: string;
}

export interface GmStreamDoneEvent {
  user_message: GmChatMessage;
  assistant_message: GmChatMessage;
}
