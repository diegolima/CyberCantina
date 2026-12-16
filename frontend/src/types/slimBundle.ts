import type { CharacterStateSnapshot } from "./character";
import type { TurnPovViewRecord } from "./pov";
import type { MajorEventRecord, TurnNodeRecord, WorldStateSnapshot } from "./turn";

export interface TurnSpeakerDisplay {
  active_emotion: string;
  outward_demeanor: string;
  mood_label: string;
}

export interface TurnTreeNodeSummary {
  id: string;
  parent_turn_id?: string | null;
  depth_index: number;
  actor_id: string;
  pov_actor_id?: string | null;
  created_at: string;
  is_bookmarked: boolean;
  user_note?: string | null;
  user_message_preview: string;
  raw_prose_preview: string;
  swipe_group_key: string;
  active_location_id: string;
  first_visit_location_title?: string | null;
  world_timestamp: string;
  notable_event_summary?: string | null;
  has_major_event: boolean;
  is_on_active_branch: boolean;
}

export interface CampaignTurnWindowMeta {
  unchaptered_total_count: number;
  loaded_unchaptered_count: number;
  hidden_unchaptered_count: number;
  oldest_loaded_turn_id?: string | null;
  has_more_earlier: boolean;
}

export interface ActiveBranchMajorEventRecord {
  turn_id: string;
  depth_index: number;
  major_event: MajorEventRecord;
}

export interface CharacterBondHistoryPoint {
  turn_id: string;
  depth_index: number;
  warmth: number;
  trust: number;
  respect: number;
  power: number;
  grievance: number;
  obligation: number;
  episodic_note: string;
}

export interface CharacterBondHistoryResponse {
  character_id: string;
  series_by_target: Record<string, CharacterBondHistoryPoint[]>;
}

export interface ChapterTurnsResponse {
  chapter_id: string;
  turns: TurnNodeRecord[];
  pov_views_by_turn_id?: Record<string, TurnPovViewRecord>;
}

export interface UnchapteredTurnsWindowResponse {
  turns: TurnNodeRecord[];
  turn_window: CampaignTurnWindowMeta;
  pov_views_by_turn_id?: Record<string, TurnPovViewRecord>;
}

export interface TurnInspectionDetailResponse {
  turn: TurnNodeRecord;
  parent_world_snapshot?: WorldStateSnapshot | null;
  parent_character_states?: Record<string, CharacterStateSnapshot>;
  parent_character_state?: CharacterStateSnapshot | null;
}

export const MOBILE_VIEWPORT_MAX_WIDTH = 820;
export const MOBILE_UNCHAPTERED_LIMIT = 15;
export const DESKTOP_UNCHAPTERED_LIMIT = 25;
