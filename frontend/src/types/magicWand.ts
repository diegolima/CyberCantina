export interface WorldPromptContext {
  worldId?: string;
  worldName?: string;
  genre?: string;
  tone?: string;
  settingOverview?: string;
}

export type EnrichFieldRole =
  | "player_turn_prompt"
  | "narrator_directive"
  | "location_summary"
  | "location_description"
  | "location_tags"
  | "character_persona"
  | "lore_content";

export type EnrichInstruction = "auto" | "polish" | "expand" | "concise";

export type MagicContextRef =
  | {
      scope: "campaign_turn";
      campaign_id: string;
      parent_turn_id?: string | null;
      override_location_id?: string | null;
    }
  | {
      scope: "world_location";
      entity_kind?: "location" | "container";
      world_id?: string | null;
      location_id?: string | null;
      world_name?: string | null;
      genre?: string | null;
      tone?: string | null;
      setting_overview?: string | null;
      location_name?: string | null;
      location_summary?: string | null;
      location_description?: string | null;
      existing_tags?: string[] | null;
      child_names?: string[] | null;
      parent_container_name?: string | null;
      lore_title?: string | null;
      lore_category?: string | null;
      lore_tags?: string[] | null;
    }
  | {
      scope: "character_field";
      character_id: string;
      world_id?: string | null;
    };

export interface PromptEnrichRequest {
  field_role: EnrichFieldRole;
  current_text: string;
  instruction?: EnrichInstruction;
  context_ref: MagicContextRef;
  single_line?: boolean;
  max_words?: number;
}

export interface PromptEnrichResponse {
  enriched_text: string;
  mode_applied: "generated" | "enriched";
  model_used: string;
}

export type MagicWandStatus = "idle" | "enriching" | "applied" | "error";

export interface UseMagicWandReturn {
  status: MagicWandStatus;
  error: string | null;
  canEnrich: boolean;
  canRevert: boolean;
  isDirtyAfterApply: boolean;
  triggerEnrich: (instruction?: EnrichInstruction) => Promise<void>;
  cancelEnrich: () => void;
  revert: () => void;
  dismissUndo: () => void;
  reset: () => void;
}
