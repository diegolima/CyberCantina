import type { ProseVarietySummary } from "./proseDiagnostics";

export type ProseReplaceScope = "working_memory" | "all_unchaptered";

export interface TurnProsePatchRecord {
  turn_id: string;
  campaign_id: string;
  depth_index: number;
  raw_prose: string;
  original_raw_prose?: string | null;
  raw_prose_preview: string;
}

export interface TurnProseUpdateRequest {
  raw_prose: string;
}

export interface TurnProseEditResponse {
  turn: TurnProsePatchRecord;
  prose_variety_summary?: ProseVarietySummary | null;
  shared_branch_warning?: string | null;
  verbatim_reindexed: boolean;
}

export interface ProseReplacePreviewRequest {
  search_text: string;
  replace_text?: string;
  scope?: ProseReplaceScope;
  leaf_turn_id?: string | null;
  whole_word?: boolean;
  case_sensitive?: boolean;
  preserve_case?: boolean;
}

export interface ProseReplaceDiffSnippet {
  before_prefix: string;
  before_match: string;
  before_suffix: string;
  after_match: string;
}

export interface ProseReplacePreviewTurn {
  turn_id: string;
  depth_index: number;
  actor_name: string;
  match_count: number;
  current_raw_prose: string;
  proposed_raw_prose: string;
  snippets: ProseReplaceDiffSnippet[];
  would_become_empty: boolean;
  shared_branch_warning?: string | null;
  already_edited: boolean;
}

export interface ProseReplacePreviewResponse {
  scope: ProseReplaceScope;
  working_memory_turns_limit: number;
  scanned_turn_count: number;
  skipped_closed_chapter_count: number;
  skipped_synthetic_count: number;
  skipped_pending_count: number;
  total_match_count: number;
  matches: ProseReplacePreviewTurn[];
}

export interface ProseReplaceTurnEditItem {
  turn_id: string;
  expected_current_prose: string;
  new_prose: string;
}

export interface ProseReplaceApplyRequest {
  edits: ProseReplaceTurnEditItem[];
}

export interface ProseReplaceUndoItem {
  turn_id: string;
  previous_raw_prose: string;
  previous_original_raw_prose?: string | null;
}

export interface ProseReplaceApplyResponse {
  updated_turns: TurnProsePatchRecord[];
  undo_snapshot: ProseReplaceUndoItem[];
  applied_count: number;
  verbatim_reindexed: boolean;
  prose_variety_summary?: ProseVarietySummary | null;
}

export interface ProseReplaceUndoRequest {
  items: ProseReplaceUndoItem[];
}

export interface ProseReplaceUndoResponse {
  updated_turns: TurnProsePatchRecord[];
  restored_count: number;
  verbatim_reindexed: boolean;
  prose_variety_summary?: ProseVarietySummary | null;
}

export interface ProseReplaceModalConfig {
  lastUndoSnapshot: ProseReplaceUndoItem[] | null;
  isUndoing: boolean;
  undoError: string | null;
  onApply: (edits: ProseReplaceTurnEditItem[]) => Promise<ProseReplaceApplyResponse>;
  onUndoLast: () => Promise<void>;
  onDismissUndo?: () => void;
}

export interface TurnFeedProseEditConfig {
  tweakingTurnId: string | null;
  isSavingProse: boolean;
  proseEditError: string | null;
  revertingTurnId: string | null;
  onStartTweak: (turnId: string) => void;
  onCancelTweak: () => void;
  onSaveTweak: (turnId: string, rawProse: string) => Promise<void>;
  onRevertTweak: (turnId: string) => Promise<void>;
}
