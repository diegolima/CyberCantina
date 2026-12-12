import type { TurnRoutingDecision } from "./routing";
import type { CampaignStateBundle } from "./turn";

export type ChapterStatus = "draft" | "generating" | "ready" | "error";
export type ChapterPovMode = "third_person" | "first_person" | "second_person";
export type ChapterLengthPreset = "concise" | "standard" | "detailed";
export type ChapterMergeDirection = "prev" | "next";
export type ChapterRoutingMode = "auto" | "chapter_default" | "primary" | "rule";

export interface CampaignChapterRecord {
  id: string;
  campaign_id: string;
  start_turn_id: string;
  end_turn_id: string;
  title: string;
  summary: string;
  novel_prose: string;
  status: ChapterStatus;
  error_message?: string | null;
  user_edited: boolean;
  pov_mode: ChapterPovMode;
  length_preset: ChapterLengthPreset;
  steering_note: string;
  prose_model_name?: string | null;
  created_at: string;
  updated_at: string;
  chapter_number: number;
  start_turn_depth: number;
  end_turn_depth: number;
  turn_count: number;
  is_latest_on_branch: boolean;
  prose_loaded?: boolean;
  has_prose?: boolean;
}

export interface ChapterEstimatePayload {
  end_turn_id: string;
  pov_mode?: ChapterPovMode;
  length_preset?: ChapterLengthPreset;
  steering_note?: string;
  routing_mode?: ChapterRoutingMode;
  routing_rule_id?: string | null;
}

export interface ChapterEstimateResponse {
  start_turn_id: string;
  end_turn_id: string;
  start_turn_depth: number;
  end_turn_depth: number;
  turn_count: number;
  estimated_input_tokens: number;
  input_budget_tokens: number;
  will_chunk: boolean;
  chunk_count: number;
  effective_context_size: number;
  chapter_max_tokens: number;
  routing_decision?: TurnRoutingDecision | null;
  classification_deferred?: boolean;
}

export interface ChapterCreatePayload {
  end_turn_id: string;
  title?: string | null;
  summary?: string | null;
  novel_prose?: string | null;
  pov_mode?: ChapterPovMode;
  length_preset?: ChapterLengthPreset;
  steering_note?: string;
  generate?: boolean;
}

export interface ChapterCreateResponse {
  chapter: CampaignChapterRecord;
  bundle: CampaignStateBundle;
}

export interface ChapterGeneratePayload {
  pov_mode?: ChapterPovMode;
  length_preset?: ChapterLengthPreset;
  steering_note?: string;
  keep_existing_title?: boolean;
  overwrite_user_edits?: boolean;
  routing_mode?: ChapterRoutingMode;
  routing_rule_id?: string | null;
}

export interface ChapterUpdatePayload {
  title?: string | null;
  summary?: string | null;
  novel_prose?: string | null;
}

export interface ChapterMarkdownExportResponse {
  filename: string;
  markdown: string;
}
