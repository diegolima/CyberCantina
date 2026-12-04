export type PromptScope = "preset" | "system";
export type PromptPresetCategory = "storytelling" | "cognition" | "wizard";
export type SystemPromptCategory = "simulation" | "spatial_and_memory" | "fallback";

export interface PromptVariableDoc {
  name: string;
  description: string;
}

export interface PromptMetadata {
  key: string;
  title: string;
  description: string;
  scope: PromptScope;
  category: string;
  available_variables: PromptVariableDoc[];
  required_tags: string[];
}

export interface PromptEditPermissions {
  storytelling: boolean;
  cognition: boolean;
  wizard: boolean;
  can_manage_custom_presets: boolean;
}

export interface PromptPresetRecord {
  id: string;
  owner_id?: string | null;
  name: string;
  description: string;
  is_builtin: boolean;
  prompts: Record<string, string>;
  overridden_keys: string[];
  inactive_keys: string[];
  created_at: string;
  updated_at: string;
}

export interface PromptPresetCreatePayload {
  name: string;
  description?: string;
  base_preset_id?: string | null;
  prompts?: Record<string, string> | null;
}

export interface PromptPresetUpdatePayload {
  name?: string | null;
  description?: string | null;
  prompts?: Record<string, string> | null;
}

export interface PromptDefaultsResponse {
  presets: PromptPresetRecord[];
  defaults: Record<string, string>;
  metadata: PromptMetadata[];
  active_preset_id?: string | null;
  edit_permissions: PromptEditPermissions;
}

export interface SystemPromptOverrideRecord {
  prompt_key: string;
  template: string;
  updated_at: string;
  updated_by?: string | null;
}

export interface SystemPromptsAdminResponse {
  metadata: PromptMetadata[];
  defaults: Record<string, string>;
  overrides: Record<string, SystemPromptOverrideRecord>;
  effective: Record<string, string>;
}

export interface SystemPromptUpdatePayload {
  template: string;
}
