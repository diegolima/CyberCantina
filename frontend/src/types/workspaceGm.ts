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

export type WorkspaceGmProposalDomain = "asset" | "note" | "config";

export type WorkspaceGmProposalTargetKind =
  | "world"
  | "character"
  | "persona"
  | "note"
  | "settings_section";

export type WorkspaceGmProposalOperation = "update" | "create";

export type WorkspaceGmProposalStatus =
  | "pending"
  | "applied"
  | "partially_applied"
  | "dismissed";

export type WorkspaceGmChangeOp =
  | "set"
  | "add_item"
  | "update_item"
  | "remove_item";

export type WorkspaceGmChangeValueKind =
  | "string"
  | "multiline"
  | "number"
  | "boolean"
  | "string_list"
  | "object";

export type WorkspaceGmChangeItemStatus = "pending" | "applied" | "skipped";

export interface WorkspaceGmChangeItem {
  change_id: string;
  field_path: string;
  op: WorkspaceGmChangeOp;
  label: string;
  target_id?: string | null;
  parent_id?: string | null;
  value_kind: WorkspaceGmChangeValueKind;
  before: unknown;
  after: unknown;
  editable_inline: boolean;
  allowed_values?: string[] | null;
  min_value?: number | null;
  max_value?: number | null;
  nullable?: boolean;
  rationale: string;
  item_status: WorkspaceGmChangeItemStatus;
}

export interface WorkspaceGmProposal {
  proposal_id: string;
  domain: WorkspaceGmProposalDomain;
  target_kind: WorkspaceGmProposalTargetKind;
  operation: WorkspaceGmProposalOperation;
  target_id?: string | null;
  target_label: string;
  target_scope?: "library" | "world_bundled" | null;
  target_world_id?: string | null;
  target_world_name?: string | null;
  summary: string;
  will_fork_cow: boolean;
  campaigns_using: number;
  base_snapshot_hash: string;
  base_version?: number | null;
  base_updated_at?: string | null;
  status: WorkspaceGmProposalStatus;
  changes: WorkspaceGmChangeItem[];
  applied_at?: string | null;
  applied_target_id?: string | null;
  applied_change_ids: string[];
}

export interface WorkspaceGmProposalApplyRequest {
  selected_change_ids: string[];
  edited_values: Record<string, unknown>;
}

export interface WorkspaceGmProposalApplyResponse {
  message_id: string;
  proposal: WorkspaceGmProposal;
  forked: boolean;
  target_kind: WorkspaceGmProposalTargetKind;
  target_id: string;
  updated_asset: Record<string, unknown>;
}

export interface WorkspaceGmProposalActionResponse {
  message_id: string;
  proposal: WorkspaceGmProposal;
}

export interface WorkspaceGmActiveContext {
  kind: WorkspaceGmActiveContextKind;
  id: string;
  label: string;
  world_id?: string | null;
  world_name?: string | null;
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
  badge?: string | null;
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
  proposals: WorkspaceGmProposal[];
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
