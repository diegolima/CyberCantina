export type WorkspaceGmActiveContextKind =
  | "world"
  | "character"
  | "persona"
  | "note"
  | "settings_section";

export type WorkspaceGmMentionCategory =
  | "worlds"
  | "characters"
  | "personas"
  | "notes"
  | "settings"
  | "mechanics";

export type WorkspaceGmMentionKind =
  | "world"
  | "character"
  | "persona"
  | "note"
  | "settings_section"
  | "mechanic";

export type WorkspaceGmReasonCode =
  | "ok"
  | "no_model"
  | "no_provider"
  | "provider_disabled"
  | "provider_unusable"
  | "provider_unreachable"
  | "provider_auth_error"
  | "relay_disconnected"
  | "unknown";

export type WorkspaceGmProviderTransport = "server" | "browser_relay" | "legacy";

export interface WorkspaceGmActiveContext {
  kind: WorkspaceGmActiveContextKind;
  id: string;
  label: string;
}

export interface WorkspaceGmMentionRef {
  kind: WorkspaceGmMentionKind;
  id: string;
  label: string;
}

export interface WorkspaceGmMentionCandidate {
  kind: WorkspaceGmMentionKind;
  id: string;
  label: string;
  subtitle?: string;
}

export interface WorkspaceGmMentionsResponse {
  items: WorkspaceGmMentionCandidate[];
}

export interface WorkspaceGmSourceRef {
  kind: WorkspaceGmMentionKind;
  id: string;
  label: string;
}

export interface WorkspaceGmMessage {
  id: string;
  user_id: string;
  role: "user" | "assistant";
  content: string;
  active_context?: WorkspaceGmActiveContext | null;
  mentions: WorkspaceGmMentionRef[];
  sources: WorkspaceGmSourceRef[];
  proposals: Record<string, unknown>[];
  created_at: string;
}

export interface WorkspaceGmStatusResponse {
  available: boolean;
  reason_code: WorkspaceGmReasonCode;
  detail: string;
  gm_model_role: "primary" | "clerk";
  gm_model_name: string;
  gm_temperature: number;
  gm_max_tokens: number;
  gm_tools_enabled: boolean;
  provider_id?: string | null;
  provider_type?: string | null;
  provider_transport: WorkspaceGmProviderTransport;
  relay_connected: boolean;
}

export interface WorkspaceGmMessagesResponse {
  messages: WorkspaceGmMessage[];
  status: WorkspaceGmStatusResponse;
}

export interface WorkspaceGmAvailability {
  available: boolean;
  reasonCode: WorkspaceGmReasonCode;
  reasonDetail: string;
  actionKind: "providers" | "guided_setup" | null;
}

export interface WorkspaceGmStreamMetaEvent {
  model_role: "primary" | "clerk";
  model: string;
  temperature: number;
  max_tokens: number;
  tools_enabled: boolean;
  pinned_mentions: WorkspaceGmSourceRef[];
  sources: WorkspaceGmSourceRef[];
}

export interface WorkspaceGmStreamToolStatusEvent {
  tool_name: string;
  label: string;
  phase: "running" | "done";
}

export interface WorkspaceGmStreamDoneEvent {
  user_message: WorkspaceGmMessage;
  assistant_message: WorkspaceGmMessage;
}
