export type ProseDiagnosticSeverity = "low" | "medium" | "high";

export type ProseDiagnosticsStatus =
  | "insufficient_data"
  | "clean"
  | "mild"
  | "elevated";

export type DiagnosticCategory =
  | "phrase"
  | "mannerism"
  | "opener"
  | "diversity";

export type ProseAutoSensitivity = "gentle" | "balanced" | "strict";
export type ProseHintSource = "manual" | "auto";
export type ProseImpactVerdict =
  | "effective"
  | "improving"
  | "low_effect"
  | "evaluating";
export type ProseImpactStatus =
  | "active"
  | "resolved"
  | "cooldown"
  | "snoozed";

export interface RepeatedPhraseItem {
  phrase: string;
  ngram_size: number;
  count: number;
  turn_count: number;
  turn_depths: number[];
  sample_snippet: string;
  severity: ProseDiagnosticSeverity;
  hint_text: string;
}

export interface MannerismHitItem {
  family_id: string;
  family_label: string;
  matched_variants: string[];
  count: number;
  turn_count: number;
  turn_depths: number[];
  speaker_names: string[];
  severity: ProseDiagnosticSeverity;
  hint_text: string;
}

export interface SentenceOpenerItem {
  opener: string;
  count: number;
  turn_count: number;
  share_pct: number;
  turn_depths: number[];
  severity: ProseDiagnosticSeverity;
  hint_text: string;
}

export interface CorrectiveHintItem {
  id: string;
  category: DiagnosticCategory;
  label: string;
  hint_text: string;
  severity: ProseDiagnosticSeverity;
  target_term: string;
}

export interface ProseAutoSnoozeRecord {
  hint_id: string;
  label: string;
  snoozed_at_depth: number;
  snooze_turns: number;
}

export interface AppliedProseHintRecord {
  hint_id: string;
  category: DiagnosticCategory;
  target_term: string;
  label: string;
  hint_text: string;
  source: ProseHintSource;
  avoided_on_turn?: boolean | null;
  scoped_actor_ids?: string[];
}

export interface AutoStagedProseHint {
  hint_id: string;
  category: "mannerism" | "phrase" | "opener";
  label: string;
  target_term: string;
  hint_text: string;
  severity: ProseDiagnosticSeverity;
  trigger_reason: string;
  guided_streak: number;
  scoped_actor_ids?: string[];
  is_character_card_term?: boolean;
}

export interface ProseTurnTrendPoint {
  turn_id: string;
  depth_index: number;
  hit_count: number;
  rolling_mattr: number;
  has_manual_guidance: boolean;
  has_auto_guidance: boolean;
  applied_hint_ids: string[];
  avoided_hint_ids: string[];
}

export interface ProseFindingImpactItem {
  hint_id: string;
  category: DiagnosticCategory;
  label: string;
  target_term: string;
  source: ProseHintSource;
  status: ProseImpactStatus;
  verdict: ProseImpactVerdict;
  before_hits: number;
  before_turns: number;
  after_hits: number;
  after_turns: number;
  guided_turn_depths: number[];
  hit_while_guided_depths: number[];
  cooldown_remaining_turns: number;
}

export interface ProseVarietySummary {
  overall_status: ProseDiagnosticsStatus;
  finding_count: number;
  analyzed_turn_count: number;
  lexical_diversity_mattr: number;
  auto_mode_enabled: boolean;
  auto_sensitivity: ProseAutoSensitivity;
  active_auto_hints: AutoStagedProseHint[];
  cooldown_hint_ids: string[];
  snoozed_hint_ids: string[];
}

export interface ProseDiagnosticsResponse {
  campaign_id: string;
  leaf_turn_id: string | null;
  window_requested: number;
  analyzed_turn_count: number;
  total_words: number;
  total_sentences: number;
  lexical_diversity_mattr: number;
  overall_status: ProseDiagnosticsStatus;
  repeated_phrases: RepeatedPhraseItem[];
  mannerism_hits: MannerismHitItem[];
  sentence_openers: SentenceOpenerItem[];
  corrective_hints: CorrectiveHintItem[];
  window_turn_depths?: number[];
  auto_mode_enabled?: boolean;
  auto_sensitivity?: ProseAutoSensitivity;
  active_auto_hints?: AutoStagedProseHint[];
  snoozed_hints?: ProseAutoSnoozeRecord[];
  cooldown_hint_ids?: string[];
  turn_trend?: ProseTurnTrendPoint[];
  guidance_impacts?: ProseFindingImpactItem[];
}
