import type { DisclosureDetectionMode } from "./persona";
import type { PublicAdminMessage } from "./adminMessages";
import type {
  AppSettings,
  EffectiveWarning,
  ModelProfile,
  ProviderCredentialStoreMode,
  ReasoningEffort,
} from "./providers";
import type { ModelRoutingConfig } from "./routing";
import type { AgentDispatchMode } from "./turn";

export type UserRole = "user" | "admin";

export interface PasskeyInfo {
  id: string;
  friendly_name: string;
  transports: string[];
  aaguid: string;
  created_at: string;
  last_used_at: string;
}

export interface UserProfile {
  id: string;
  username: string;
  display_name: string;
  role: UserRole;
  has_password: boolean;
  passkeys: PasskeyInfo[];
  created_at: string;
  updated_at: string;
  last_login_at?: string | null;
  last_active_at?: string | null;
  active_theme_id?: string;
  media_bytes_used?: number;
  media_quota_bytes?: number | null;
}

export interface AuthStatusResponse {
  setup_required: boolean;
  single_user_mode: boolean;
  authenticated: boolean;
  allow_self_registration?: boolean;
  inactive_user_purge_days?: number | null;
  login_messages?: PublicAdminMessage[];
  user?: UserProfile | null;
}

export interface ChloromancerJobInfo {
  job_id: string;
  description: string;
  interval_minutes: number;
  enabled: boolean;
  running: boolean;
}

export interface ChloromancerRunRecord {
  id: string;
  job_id: string;
  trigger: string;
  started_at: string;
  finished_at: string;
  status: string;
  items_affected: number;
  details: Record<string, any>;
}

export interface ChloromancerStatusResponse {
  scheduler_active: boolean;
  interval_minutes: number;
  inactive_user_purge_days: number | null;
  jobs: ChloromancerJobInfo[];
  recent_runs: ChloromancerRunRecord[];
}

export interface PurgeCandidatePreview {
  user_id: string;
  username: string;
  display_name: string;
  created_at: string;
  last_login_at: string | null;
  last_active_at: string;
  days_inactive: number;
  character_count: number;
  world_count: number;
  campaign_count: number;
  media_bytes: number;
}

export interface PurgePreviewResponse {
  days_threshold: number | null;
  cutoff_at: string | null;
  candidates: PurgeCandidatePreview[];
  total_users: number;
  total_characters: number;
  total_worlds: number;
  total_campaigns: number;
  total_media_bytes: number;
}

export interface AdminMediaPurgePreviewResponse {
  purge_images: boolean;
  purge_videos: boolean;
  images_count: number;
  images_bytes: number;
  videos_count: number;
  videos_bytes: number;
  total_bytes: number;
  cascade_videos_included: boolean;
}

export interface AdminMediaPurgeResponse {
  purge_images: boolean;
  purge_videos: boolean;
  images_deleted: number;
  videos_deleted: number;
  bytes_reclaimed: number;
}

export interface AuthSessionResponse {
  token: string;
  user: UserProfile;
  single_user_mode: boolean;
}

export interface AdminResetPasswordResponse {
  user: UserProfile;
  generated_password: string;
}

export interface RestoreDefaultsResponse {
  restored_world: boolean;
  restored_character: boolean;
  skipped_world: boolean;
  skipped_character: boolean;
  message: string;
}

export interface UserModelSettingsPayload {
  actor_profile?: ModelProfile | null;
  clerk_profile?: ModelProfile | null;
  working_memory_turns?: number | null;
  active_prompt_preset_id?: string | null;
  max_scene_flags?: number | null;
  agent_dispatch_mode?: AgentDispatchMode | null;
  persona_disclosure_mode?: DisclosureDetectionMode | null;
  clerk_mirrors_actor?: boolean | null;
  min_working_memory_turns?: number | null;
  lod_summary_chunks?: number | null;
  lod_importance_bonus?: number | null;
  zone2_budget_share_pct?: number | null;
  recall_budget_prose_tokens?: number | null;
  recall_budget_cognition_tokens?: number | null;
  gm_model_role?: "primary" | "clerk" | null;
  gm_temperature?: number | null;
  gm_max_tokens?: number | null;
  gm_tools_enabled?: boolean | null;
  gm_reasoning_effort?: ReasoningEffort | null;
  chapter_actor_profile?: ModelProfile | null;
  chapter_max_tokens?: number | null;
  chapter_context_size?: number | null;
  chapter_temperature?: number | null;
  model_routing?: ModelRoutingConfig | null;
}

export interface ProfileModelSettingsResponse {
  allow_user_model_overrides: boolean;
  allow_user_providers?: boolean;
  provider_credential_store?: ProviderCredentialStoreMode;
  warnings?: EffectiveWarning[];
  effective_clerk_mirrors_actor?: boolean;
  user_clerk_mirrors_actor?: boolean | null;
  default_clerk_mirrors_actor?: boolean;
  has_override: boolean;
  effective_actor_profile: ModelProfile;
  effective_clerk_profile: ModelProfile;
  effective_working_memory_turns: number;
  effective_max_scene_flags?: number;
  effective_agent_dispatch_mode?: AgentDispatchMode;
  effective_persona_disclosure_mode?: DisclosureDetectionMode;
  effective_min_working_memory_turns?: number;
  effective_lod_summary_chunks?: number;
  effective_lod_importance_bonus?: number;
  effective_zone2_budget_share_pct?: number;
  effective_recall_budget_prose_tokens?: number;
  effective_recall_budget_cognition_tokens?: number;
  effective_gm_model_role?: "primary" | "clerk";
  effective_gm_temperature?: number;
  effective_gm_max_tokens?: number;
  effective_gm_tools_enabled?: boolean;
  effective_gm_reasoning_effort?: ReasoningEffort;
  effective_chapter_actor_profile?: ModelProfile | null;
  effective_chapter_max_tokens?: number;
  effective_chapter_context_size?: number | null;
  effective_chapter_temperature?: number;
  effective_model_routing?: ModelRoutingConfig;
  user_actor_profile?: ModelProfile | null;
  user_clerk_profile?: ModelProfile | null;
  user_working_memory_turns?: number | null;
  user_max_scene_flags?: number | null;
  user_agent_dispatch_mode?: AgentDispatchMode | null;
  user_persona_disclosure_mode?: DisclosureDetectionMode | null;
  user_min_working_memory_turns?: number | null;
  user_lod_summary_chunks?: number | null;
  user_lod_importance_bonus?: number | null;
  user_zone2_budget_share_pct?: number | null;
  user_recall_budget_prose_tokens?: number | null;
  user_recall_budget_cognition_tokens?: number | null;
  user_gm_model_role?: "primary" | "clerk" | null;
  user_gm_temperature?: number | null;
  user_gm_max_tokens?: number | null;
  user_gm_tools_enabled?: boolean | null;
  user_gm_reasoning_effort?: ReasoningEffort | null;
  user_chapter_actor_profile?: ModelProfile | null;
  user_chapter_max_tokens?: number | null;
  user_chapter_context_size?: number | null;
  user_chapter_temperature?: number | null;
  user_model_routing?: ModelRoutingConfig | null;
  active_prompt_preset_id?: string | null;
  default_actor_profile: ModelProfile;
  default_clerk_profile: ModelProfile;
  default_working_memory_turns: number;
  default_max_scene_flags?: number;
  default_agent_dispatch_mode?: AgentDispatchMode;
  default_persona_disclosure_mode?: DisclosureDetectionMode;
  default_min_working_memory_turns?: number;
  default_lod_summary_chunks?: number;
  default_lod_importance_bonus?: number;
  default_zone2_budget_share_pct?: number;
  default_recall_budget_prose_tokens?: number;
  default_recall_budget_cognition_tokens?: number;
  default_gm_model_role?: "primary" | "clerk";
  default_gm_temperature?: number;
  default_gm_max_tokens?: number;
  default_gm_tools_enabled?: boolean;
  default_gm_reasoning_effort?: ReasoningEffort;
  default_chapter_actor_profile?: ModelProfile | null;
  default_chapter_max_tokens?: number;
  default_chapter_context_size?: number | null;
  default_chapter_temperature?: number;
  default_model_routing?: ModelRoutingConfig;
  default_embedding_profile?: AppSettings["embedding_profile"];
}
