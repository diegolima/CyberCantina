export type TurnDeleteScope = "subtree" | "branch";

export interface TurnDeleteBookmarkSummary {
  turn_id: string;
  depth_index: number;
  user_note: string;
  notable_event_summary: string;
}

export interface TurnDeleteBlockingChapter {
  chapter_id: string;
  title: string;
  start_turn_depth: number;
  end_turn_depth: number;
  end_turn_id: string;
  user_edited: boolean;
  is_on_active_timeline: boolean;
}

export interface TurnDeletePreviewResponse {
  target_turn_id: string;
  effective_root_turn_id: string;
  effective_root_depth: number;
  surviving_parent_turn_id: string;
  surviving_parent_depth: number;
  scope: TurnDeleteScope;
  can_prune_whole_branch: boolean;
  prune_branch_root_turn_id: string | null;
  prune_branch_root_depth: number | null;
  can_delete: boolean;
  total_turn_count: number;
  visible_turn_count: number;
  hidden_swipe_count: number;
  active_branch_turn_count: number;
  alternate_branch_turn_count: number;
  affects_active_timeline: boolean;
  rollback_target_turn_id: string | null;
  rollback_target_depth: number | null;
  removed_tip_count: number;
  removed_alternate_tip_count: number;
  deleted_turn_ids: string[];
  bookmarked_turns: TurnDeleteBookmarkSummary[];
  blocking_chapters: TurnDeleteBlockingChapter[];
  major_event_count: number;
  improvised_location_count: number;
  improvised_lore_count: number;
  gm_message_count: number;
  episodic_chunk_count: number;
}

export interface TurnSubtreeDeleteOptions {
  scope?: TurnDeleteScope;
  include_anchored_swipes?: boolean;
  signal?: AbortSignal;
}
