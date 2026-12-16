import type {
  AgencyLevel,
  CopingLevel,
  FeelingTone,
  IntensityLevel,
  OrdinalImpact,
  RelationalEventSpec,
  ThreatLevel,
} from "./affective";
import type { FastTravelSummary } from "./fastTravel";
export type {
  FastMoveComposerProps,
  FastTravelReachabilityMap,
  FastTravelRouteSummary,
  FastTravelSummary,
} from "./fastTravel";
import type { CampaignChapterRecord } from "./chapter";
import type { PovReplayMode, TurnPovViewRecord } from "./pov";
import type {
  CharacterJoinEntryMode,
  CharacterObjective,
  CharacterRecord,
  CharacterStateSnapshot,
  CognitionBlock,
} from "./character";
import type {
  CharacterChoiceSet,
  ChoiceComplianceOutcome,
  DiceMode,
  PreTurnAnalysis,
} from "./mechanics";
import type {
  MovementPlanUpdatePayload,
  PartyActionSpec,
  PartyEventDelta,
  PartyRecord,
  StartingNpcPartySpec,
} from "./party";
import type { PersonaRecord, PersonaTurnStateSnapshot } from "./persona";
import type { PhysicalStance, PhysicalStateResetReason } from "./physical";
import type {
  AppliedProseHintRecord,
  DiagnosticCategory,
  ProseAutoSensitivity,
  ProseAutoSnoozeRecord,
  ProseHintSource,
  ProseVarietySummary,
} from "./proseDiagnostics";
import type { CampaignRoutingMode, TurnRoutingDecision } from "./routing";
import type { TurnTelemetry } from "./telemetry";
import type {
  DroppedItemPropRecord,
  ItemTransferRecord,
  ItemTransferSpec,
} from "./turnInventory";
export type {
  DroppedItemPropRecord,
  ItemTransferRecord,
  ItemTransferSpec,
} from "./turnInventory";
import type {
  CompassDirection,
  EdgeDistanceMode,
  LocationContainer,
  LocationEdge,
  LocationNode,
  LocationProp,
  LoreNode,
  NeighborLocationView,
} from "./world";

export interface RecalledMemoryItem {
  id: string;
  source_type:
    | "lore"
    | "location_lore"
    | "container_lore"
    | "character_shard"
    | "episodic_chunk"
    | "turn_verbatim"
    | "item_lore";
  title: string;
  content: string;
  score: number;
}

export type PropTier = "clue" | "mundane_tool" | "minor_consumable" | "improvised_aid";

export interface SpawnedLocationProp extends LocationProp {
  location_id: string;
}

export interface PropClaim {
  prop_id: string;
  holder_id: string;
}

export interface WorldStateSnapshot {
  turn_id: string;
  world_timestamp: string;
  campaign_elapsed_minutes?: number;
  active_location_id: string;
  scene_flags: string[];
  visited_location_ids?: string[];
  visited_container_ids?: string[];
  revealed_lore_ids?: string[];
  revealed_edge_ids?: string[];
  edge_block_overrides?: Record<string, boolean>;
  revealed_prop_ids?: string[];
  claimed_prop_ids?: string[];
  spawned_props?: SpawnedLocationProp[];
  location_search_last_turn_depth?: Record<string, number>;
  auto_spawned_prop_location_ids?: string[];
  parties?: PartyRecord[];
  met_character_ids?: string[];
}

export type NarrativeVoice = "first_person" | "storyteller";

export interface CampaignWorldSettings {
  describe_on_first_visit: boolean;
  unlock_lore?: boolean;
  auto_spawn_props_on_search_crit?: boolean;
  auto_extract_party_routines?: boolean;
  auto_extract_appointments?: boolean;
  remote_comms_enabled?: boolean;
  remote_comms_medium?: string;
  narrative_voice?: NarrativeVoice;
  routing_mode?: CampaignRoutingMode;
  pinned_routing_rule_id?: string | null;
  prose_auto_guidance_enabled?: boolean;
  prose_auto_sensitivity?: ProseAutoSensitivity;
  prose_auto_snoozes?: ProseAutoSnoozeRecord[];
}

export interface CampaignWorldSettingsPatch extends Partial<CampaignWorldSettings> {
  add_prose_auto_snooze?: ProseAutoSnoozeRecord;
  remove_prose_auto_snooze_hint_id?: string;
}

export interface MajorEventRecord {
  id: string;
  turn_id: string;
  scope: "world" | "location";
  date_label: string;
  title: string;
  summary: string;
  keywords: string[];
  lore_node_id?: string | null;
  location_id?: string | null;
  location_name?: string | null;
  previous_description?: string | null;
  updated_description?: string | null;
  tags_added?: string[];
  tags_removed?: string[];
  deleted?: boolean;
}

export interface CampaignMajorEventUpdatePayload {
  title: string;
  summary: string;
  keywords: string[];
  event_timestamp?: string | null;
  updated_description?: string | null;
  environmental_tags?: string[] | null;
}

export interface FirstVisitDescriptionCard {
  entity_type: "container" | "location";
  entity_id: string;
  depth: number;
  title: string;
  description: string;
}

export interface FirstVisitMediaItem {
  entity_type: "container" | "location";
  entity_id: string;
  depth: number;
  entity_name: string;
  media_id: string;
  image_url: string;
  video_url?: string | null;
  video_mime_type?: string | null;
  label: string;
}

export interface ExtractedCharacterMemory {
  character_id: string;
  title: string;
  content: string;
  significance:
    | "trauma"
    | "bonding"
    | "betrayal"
    | "revelation"
    | "vow"
    | "commitment";
  keywords: string[];
  emotional_weight: number;
  supersedes_memory_id?: string | null;
}

export type ObjectiveAction = "keep" | "set" | "refine" | "complete" | "abandon";

export interface ObjectiveTransitionRecord {
  action: ObjectiveAction;
  previous_objective?: CharacterObjective | null;
  new_objective?: CharacterObjective | null;
  disruption_triggered?: boolean;
}

export type AgentDispatchMode = "sequential" | "parallel";

export interface CharacterAgentDelta {
  mood_label: string;
  affect_tone?: FeelingTone | null;
  affect_intensity?: IntensityLevel | null;
  affect_agency?: AgencyLevel | null;
  scene_threat?: ThreatLevel;
  scene_coping?: CopingLevel;
  goal_congruence?: OrdinalImpact;
  scene_surprise?: IntensityLevel;
  relational_events?: RelationalEventSpec[];
  valence_delta: number;
  arousal_delta: number;
  updated_want?: string | null;
  objective_action?: ObjectiveAction;
  objective_summary?: string | null;
  objective_deadline_cue?: string | null;
  stance_updates: Record<string, string>;
  items_equipped: string[];
  items_unequipped: string[];
  items_obtained: string[];
  items_removed: string[];
  items_consumed?: string[];
  location_transition: "stay_here" | "follow_player" | "move_to_neighbor";
  target_location_id?: string | null;
  new_memories: ExtractedCharacterMemory[];
  physical_stance?: PhysicalStance;
  physical_context?: string;
  remote_comms_recap?: string | null;
}

export interface ImprovisedLocationSpec {
  name: string;
  summary?: string;
  description: string;
  direction_label?: string;
  entry_direction_label?: string;
  return_direction_label?: string;
  compass_direction: CompassDirection;
  distance_meters: number;
  environmental_tags: string[];
  is_exterior?: boolean;
  distance_mode?: EdgeDistanceMode;
  is_vertical?: boolean;
}

export interface ImprovisedLinkSpec {
  to_location_id: string;
  entry_direction_label: string;
  return_direction_label: string;
  compass_direction: CompassDirection;
  distance_meters: number;
  speed_modifier?: number;
  travel_mode?: string | null;
  distance_mode?: EdgeDistanceMode;
  is_vertical?: boolean;
  clamped_from_meters?: number | null;
}

export interface WorldPostTurnDelta {
  elapsed_minutes: number;
  new_world_timestamp?: string | null;
  entered_location_name?: string | null;
  transition_type: "stay" | "move_existing" | "improvise_new" | "connect_existing";
  target_location_id?: string | null;
  improvised_location?: ImprovisedLocationSpec | null;
  improvised_link?: ImprovisedLinkSpec | null;
  notable_event_summary?: string | null;
  scene_flags_updated: string[];
  scene_flags_removed: string[];
  claimed_props?: PropClaim[];
  item_transfers?: ItemTransferSpec[];
  admit_waiting_character_ids?: string[];
  player_physical_stance?: PhysicalStance;
  player_physical_context?: string;
}

export interface ArbitrationRulingRecord {
  item_name: string;
  reason: "multi_claim" | "unrelinquished_transfer";
  claimant_ids: string[];
  prior_holder_id?: string | null;
  winner_id: string;
  winner_label: string;
  rationale: string;
}

export interface PostTurnStateDelta {
  elapsed_minutes: number;
  new_world_timestamp?: string | null;
  entered_location_name?: string | null;
  transition_type: "stay" | "move_existing" | "improvise_new" | "connect_existing";
  target_location_id?: string | null;
  improvised_location?: ImprovisedLocationSpec | null;
  improvised_link?: ImprovisedLinkSpec | null;
  traversed_location_ids?: string[];
  notable_event_summary?: string | null;
  scene_flags_updated: string[];
  scene_flags_removed?: string[];
  inventory_added?: string[];
  inventory_removed?: string[];
  relationship_shift_note?: string | null;
  character_memories?: ExtractedCharacterMemory[];
  character_deltas?: Record<string, CharacterAgentDelta>;
  character_names?: Record<string, string>;
  arbitration_notes?: string[];
  arbitration_rulings?: ArbitrationRulingRecord[];
  compacted_character_ids?: string[];
  first_visit_cards?: FirstVisitDescriptionCard[];
  first_visit_media?: FirstVisitMediaItem[];
  party_event_delta?: PartyEventDelta | null;
  revealed_secret_lore_ids?: string[];
  claimed_props?: PropClaim[];
  item_transfers?: ItemTransferRecord[];
  dropped_item_props?: DroppedItemPropRecord[];
  major_event?: MajorEventRecord | null;
  player_physical_stance?: PhysicalStance | null;
  player_physical_context?: string | null;
  previous_player_physical_stance?: PhysicalStance | null;
  previous_player_physical_context?: string | null;
  physical_state_reset_reasons?: Record<string, PhysicalStateResetReason>;
  objective_transitions?: Record<string, ObjectiveTransitionRecord>;
  remote_comms_recaps?: Record<string, string>;
  fast_travel?: FastTravelSummary | null;
}

export type Phase5AgentKind = "world_clerk" | "character";
export type Phase4AgentKind = Phase5AgentKind;
export type Phase5AgentChannel = "local" | "remote_comms" | "threshold";

export type Phase4PillStatus =
  | "queued"
  | "running"
  | "arbitrating"
  | "completed"
  | "failed";
export type Phase5PillStatus = Phase4PillStatus;

export interface Phase5RosterEntry {
  agent_key: string;
  kind: Phase5AgentKind;
  label: string;
  channel?: Phase5AgentChannel;
}
export type Phase4RosterEntry = Phase5RosterEntry;

export interface Phase5ProgressEventPayload {
  event:
    | "phase5_start"
    | "phase5_agent_start"
    | "phase5_agent_complete"
    | "phase5_agent_error"
    | "phase5_arbitration_start"
    | "phase5_complete"
    | "phase4_start"
    | "phase4_agent_start"
    | "phase4_agent_complete"
    | "phase4_agent_error"
    | "phase4_arbitration_start"
    | "phase4_complete";
  turn_id: string;
  dispatch_mode?: AgentDispatchMode;
  roster?: Phase5RosterEntry[];
  agent_key?: string;
  kind?: Phase5AgentKind;
  label?: string;
  channel?: Phase5AgentChannel;
  world_delta?: WorldPostTurnDelta | null;
  character_delta?: CharacterAgentDelta | null;
  contested_agent_keys?: string[];
  error?: string;
}
export type Phase4ProgressEventPayload = Phase5ProgressEventPayload;

export type CharacterSpotlightRole =
  | "primary_speaker"
  | "co_present"
  | "remote_comms"
  | "threshold";

export interface Phase3RosterEntry {
  character_id: string;
  character_name: string;
  role: CharacterSpotlightRole;
}

export type Phase3PillStatus = "queued" | "thinking" | "completed" | "failed";

export interface Phase3AgentProgressItem {
  characterId: string;
  characterName: string;
  role: CharacterSpotlightRole;
  status: Phase3PillStatus;
  cognition?: CognitionBlock | null;
  usedFallback?: boolean;
  error?: string | null;
}

export interface Phase3TurnProgress {
  dispatchMode: AgentDispatchMode;
  isComplete: boolean;
  orderedCharacterIds: string[];
  agents: Record<string, Phase3AgentProgressItem>;
}

export interface Phase3ProgressEventPayload {
  event:
    | "phase3_start"
    | "phase3_agent_start"
    | "phase3_agent_complete"
    | "phase3_agent_error"
    | "phase3_complete";
  dispatch_mode?: AgentDispatchMode;
  roster?: Phase3RosterEntry[];
  character_id?: string;
  character_name?: string;
  role?: CharacterSpotlightRole;
  cognition?: CognitionBlock;
  cognitions?: Record<string, CognitionBlock>;
  character_names?: Record<string, string>;
  selected_choice?: string | null;
  choice_compliance?: ChoiceComplianceOutcome | null;
  choice_compliance_note?: string | null;
  used_fallback?: boolean;
  error?: string;
}

export interface Phase4AgentProgressItem {
  agentKey: string; // "clerk" | character_id
  kind: Phase4AgentKind;
  label: string; // "clerk" | character_name
  channel?: Phase5AgentChannel;
  status: Phase4PillStatus;
  reconciled: boolean;
  provisionalWorldDelta?: WorldPostTurnDelta | null;
  provisionalCharacterDelta?: CharacterAgentDelta | null;
  error?: string | null;
}

export interface Phase4TurnProgress {
  turnId: string;
  dispatchMode: AgentDispatchMode;
  isComplete: boolean;
  orderedAgentKeys: string[];
  agents: Record<string, Phase4AgentProgressItem>;
}
export type Phase5TurnProgress = Phase4TurnProgress;

export type NarrativeMode =
  | "standard"
  | "describe"
  | "advance"
  | "complication"
  | "custom";

export type ComposerPopoverId = "none" | "narrator" | "exits";
export type ComposerTrayId =
  | "none"
  | "pass_time"
  | "custom_directive"
  | "choices"
  | "prose_guidance"
  | "slash_help";

export interface ProseGuidanceEntry {
  id: string;
  text: string;
  source?: ProseHintSource;
  diagnosticHintId?: string;
  category?: DiagnosticCategory;
  targetTerm?: string;
  label?: string;
  triggerReason?: string;
  scopedActorIds?: string[];
  isCharacterCardTerm?: boolean;
}

export type SlashCommandId =
  | "choice"
  | "event"
  | "gm"
  | "help"
  | "knock"
  | "look"
  | "narrate"
  | "party"
  | "search"
  | "travel"
  | "wait";

export type PartySubcommandId = "disband" | "invite" | "kick" | "leave";

export type SlashCommandIconKey =
  | "list_checks" | "zap" | "compass" | "help_circle" | "door_closed"
  | "eye" | "sparkles" | "users" | "search" | "signpost" | "clock";

export type SlashCommandAccent = "emerald" | "amber" | "cyan" | "violet";

export interface ActiveSlashCommand {
  command: SlashCommandId;
  subcommand: PartySubcommandId | null;
  targetLocationId?: string | null;
  targetLocationLabel?: string | null;
  targetLocationBreadcrumb?: string | null;
}

export type {
  EnrichFieldRole,
  EnrichInstruction,
  MagicContextRef,
  MagicWandStatus,
  PromptEnrichRequest,
  PromptEnrichResponse,
  UseMagicWandReturn,
  WorldPromptContext,
} from "./magicWand";

export interface TurnSubmitOptions {
  user_message: string;
  parent_turn_id?: string | null;
  dice_mode?: DiceMode;
  manual_dice_override?: number | null;
  override_location_id?: string | null;
  narrative_mode?: NarrativeMode;
  narrator_directive?: string | null;
  duration_minutes?: number | null;
  target_world_timestamp?: string | null;
  character_choices?: Record<string, CharacterChoiceSet>;
  whispers?: CharacterWhisper[];
  party_action?: PartyActionSpec | null;
  search_action?: boolean;
  search_focus?: string | null;
  route_override_rule_id?: string | null;
  release_sticky_route?: boolean;
  prose_guidance?: string | null;
  applied_prose_hints?: AppliedProseHintRecord[];
  fast_travel_edge_id?: string | null;
  fast_travel_target_location_id?: string | null;
  threshold_target_location_id?: string | null;
}

export type MentionTargetScope = "local" | "remote";

export interface CharacterWhisper {
  character_id: string;
  character_name: string;
  target_scope: MentionTargetScope;
  raw_lines: string[];
  speech_parts: string[];
  sensory_parts: string[];
}

export interface DecomposedUserMessage {
  raw_message: string;
  public_text: string;
  whispers: CharacterWhisper[];
  whispers_by_character_id: Record<string, CharacterWhisper>;
  remote_whispers: CharacterWhisper[];
  prose_guidance?: string | null;
  narrator_lines?: string[];
}

export interface MentionSuggestion {
  character_id: string;
  character_name: string;
  tagline?: string;
  is_present: boolean;
  avatar_url?: string;
}

export interface EpisodicChunkRecord {
  id: string;
  campaign_id: string;
  start_turn_depth: number;
  end_turn_depth: number;
  leaf_turn_id: string;
  title?: string;
  synopsis_text?: string;
  summary_text: string;
  keywords?: string[];
  witness_character_ids?: string[];
  salience_score?: number;
  created_at: string;
}

import type {
  ActiveBranchMajorEventRecord,
  CampaignTurnWindowMeta,
  TurnSpeakerDisplay,
  TurnTreeNodeSummary,
} from "./slimBundle";

export interface TurnNodeRecord {
  id: string;
  campaign_id: string;
  parent_turn_id?: string | null;
  depth_index: number;
  user_message: string;
  actor_id: string;
  pov_actor_id?: string | null;
  raw_prose: string;
  cognition: CognitionBlock;
  cognitions?: Record<string, CognitionBlock>;
  cognition_character_names?: Record<string, string>;
  pre_turn: PreTurnAnalysis;
  post_turn?: PostTurnStateDelta | null;
  world_snapshot: WorldStateSnapshot;
  character_state?: CharacterStateSnapshot | null;
  character_states?: Record<string, CharacterStateSnapshot>;
  is_slim?: boolean;
  speaker_display?: TurnSpeakerDisplay | null;
  recalled_items_count?: number | null;
  whispers?: CharacterWhisper[];
  recalled_items: RecalledMemoryItem[];
  telemetry?: TurnTelemetry | null;
  routing?: TurnRoutingDecision | null;
  is_bookmarked?: boolean;
  user_note?: string | null;
  created_at: string;
}

export interface TurnBookmarkUpdatePayload {
  is_bookmarked?: boolean;
  user_note?: string | null;
}

export interface TurnBookmarkSummaryResponse {
  summary: string;
}

export interface CampaignRecord {
  id: string;
  name: string;
  world_id: string;
  character_id: string | null;
  world_name?: string | null;
  character_name?: string | null;
  character_portrait_url?: string | null;
  participant_character_ids?: string[];
  active_leaf_turn_id?: string | null;
  prompt_preset_id?: string | null;
  world_settings?: CampaignWorldSettings;
  created_at: string;
  persona_id?: string | null;
  persona_character_id?: string | null;
  active_pov_actor_id?: string | null;
  pov_replay_mode?: PovReplayMode;
  pov_cut_anchor_turn_id?: string | null;
  persona_snapshot?: PersonaRecord | null;
}

export interface CreateCampaignPayload {
  name: string;
  world_id: string;
  character_id?: string;
  character_ids?: string[];
  persona_id?: string | null;
  initial_pov_character_id?: string | null;
  opening_prose?: string;
  start_focus?: "world" | "character";
  focus_character_id?: string | null;
  character_locations?: Record<string, string>;
  start_in_party_character_ids?: string[];
  starting_npc_parties?: StartingNpcPartySpec[];
  character_routines?: Record<string, import("./party").StartingRoutineSpec>;
  narrative_voice?: NarrativeVoice;
  include_world_cast?: boolean;
}

export interface CampaignStateBundle {
  campaign: CampaignRecord;
  bundle_mode?: "full" | "slim";
  active_branch_turns: TurnNodeRecord[];
  all_turn_nodes: TurnNodeRecord[];
  turn_tree?: TurnTreeNodeSummary[];
  active_branch_major_events?: ActiveBranchMajorEventRecord[];
  turn_window?: CampaignTurnWindowMeta | null;
  previous_turn_character_states?: Record<string, CharacterStateSnapshot>;
  current_world_snapshot: WorldStateSnapshot;
  current_character_state: CharacterStateSnapshot | null;
  current_persona_turn_state?: PersonaTurnStateSnapshot | null;
  character_states?: Record<string, CharacterStateSnapshot>;
  character_records?: Record<string, CharacterRecord>;
  present_character_ids?: string[];
  active_location: LocationNode;
  neighbor_locations: NeighborLocationView[];
  visible_locations: LocationNode[];
  visible_edges?: LocationEdge[];
  containers?: LocationContainer[];
  world_lore_nodes?: LoreNode[];
  episodic_chunks: EpisodicChunkRecord[];
  all_episodic_chunks?: EpisodicChunkRecord[];
  chapters?: CampaignChapterRecord[];
  pov_views_by_turn_id?: Record<string, TurnPovViewRecord>;
  prose_variety_summary?: ProseVarietySummary | null;
}

export interface CampaignTurnDelta {
  campaign: CampaignRecord;
  turn: TurnNodeRecord;
  current_world_snapshot: WorldStateSnapshot;
  current_character_state: CharacterStateSnapshot | null;
  current_persona_turn_state?: PersonaTurnStateSnapshot | null;
  character_states?: Record<string, CharacterStateSnapshot>;
  character_records?: Record<string, CharacterRecord>;
  present_character_ids?: string[];
  active_location: LocationNode;
  neighbor_locations: NeighborLocationView[];
  visible_locations: LocationNode[];
  visible_edges?: LocationEdge[];
  containers?: LocationContainer[];
  world_lore_nodes?: LoreNode[];
  episodic_chunks: EpisodicChunkRecord[];
  all_episodic_chunks?: EpisodicChunkRecord[];
  chapters?: CampaignChapterRecord[];
  pov_views_by_turn_id?: Record<string, TurnPovViewRecord>;
  prose_variety_summary?: ProseVarietySummary | null;
}

export interface Phase5CompletePayload {
  turn: TurnNodeRecord;
  state_delta?: CampaignTurnDelta;
  state_bundle?: CampaignStateBundle;
}

export interface LiveStreamState {
  userMessage: string;
  proseGuidance?: string | null;
  appliedProseHints?: AppliedProseHintRecord[];
  preTurn: PreTurnAnalysis | null;
  routingDecision?: TurnRoutingDecision | null;
  recalledItems: RecalledMemoryItem[];
  cognitionRaw: string;
  cognitionParsed: CognitionBlock | null;
  proseText: string;
  phaseStatus: string;
  isNarrator?: boolean;
  isSolo?: boolean;
  isFastTravelPending?: boolean;
}

export type CampaignStreamErrorKind = "turn_pre_save" | "turn_post_save" | "action";

export type CampaignTurnSendOutcome =
  | "completed" | "aborted" | "failed_pre_save" | "failed_post_save";

export interface CampaignTurnSendOptions {
  userMessage: string;
  parentTurnId?: string | null;
  diceMode?: DiceMode;
  manualDiceOverride?: number | null;
  narrativeMode?: NarrativeMode;
  narratorDirective?: string | null;
  durationMinutes?: number | null;
  targetWorldTimestamp?: string | null;
  characterChoices?: Record<string, CharacterChoiceSet>;
  partyAction?: PartyActionSpec | null;
  searchAction?: boolean;
  searchFocus?: string | null;
  routeOverrideRuleId?: string | null;
  releaseStickyRoute?: boolean;
  proseGuidance?: string | null;
  appliedProseHints?: AppliedProseHintRecord[];
  fastTravelEdgeId?: string | null;
  fastTravelTargetLocationId?: string | null;
  thresholdTargetLocationId?: string | null;
}

export interface AddCampaignCharacterPayload {
  character_id: string;
  location_id: string;
  entry_mode?: CharacterJoinEntryMode;
  arc_objective_summary?: string | null;
  arc_objective_deadline?: string | null;
  active_want?: string | null;
  active_plan?: string | null;
  movement_plan?: MovementPlanUpdatePayload | null;
  apply_default_routine?: boolean;
}

export interface CampaignStreamError {
  kind: CampaignStreamErrorKind;
  message: string;
  retryable: boolean;
  failedTurnOpts?: CampaignTurnSendOptions | null;
  failedTurnId?: string | null;
}
