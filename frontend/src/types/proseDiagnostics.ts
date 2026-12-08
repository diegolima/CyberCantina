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
}
