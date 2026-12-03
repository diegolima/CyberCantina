import type {
  AgentDispatchMode,
  ProbeErrorCode,
  ProviderModelInfo,
  ProviderScope,
  ProviderType,
} from "../../../types";

export interface ProbeBannerState {
  reachable: boolean;
  protocol: "ollama_native" | "openai_compat" | null;
  chatModels: string[];
  modelsInfo: ProviderModelInfo[];
  errorCode: ProbeErrorCode | null;
  error: string | null;
  needsCorsOrLnaSetup?: boolean;
  corsConfirmed?: boolean;
  dockerAutoSwitchedUrl?: string | null;
}

export type ExistingProviderHealthState =
  | "healthy"
  | "probing"
  | "unhealthy"
  | "unknown";

export interface ExistingProviderHealth {
  state: ExistingProviderHealthState;
  chatModels: string[];
  modelsInfo: ProviderModelInfo[];
  protocol: "ollama_native" | "openai_compat" | null;
  errorCode: ProbeErrorCode | null;
  error: string | null;
  needsCorsOrLnaSetup?: boolean;
  corsConfirmed?: boolean;
}

export type WizardScope = ProviderScope; // "system" | "user"

export type WizardStepId =
  | "hosting"
  | "connect_local"
  | "connect_cloud"
  | "models"
  | "review"
  | "done";

export type LocalDaemonId =
  | "ollama"
  | "lmstudio"
  | "koboldcpp"
  | "llamacpp"
  | "vllm";

export type LocalPlacement = "server" | "browser";

export type CloudPresetId =
  | "openrouter"
  | "nanogpt"
  | "aihorde"
  | "openai"
  | "deepseek"
  | "groq"
  | "gemini"
  | "custom";

export type AssistantMode = "mirror" | "same_provider" | "hybrid_local";

export type BudgetProfile = "cloud" | "local" | "webgpu";

export interface LocalDaemonPreset {
  id: LocalDaemonId;
  label: string;
  providerType: "ollama" | "openai_compat";
  defaultPort: number;
  defaultPath: string;
  defaultUrl: string;
  supportsBrowserRelay: boolean;
  description: string;
}

export interface CloudProviderPreset {
  id: CloudPresetId;
  label: string;
  tier: "native" | "direct";
  providerType: ProviderType;
  defaultUrl: string;
  description: string;
  keyHint: string;
  keyHelpUrl?: string;
  requiresKeyOnServer: boolean;
  requiresKeyInBrowser: boolean;
  supportsParallelDispatch: boolean;
}

export interface OllamaPullTier {
  id: "vram_8gb" | "vram_12_16gb" | "vram_24gb_plus";
  tierLabel: string;
  recommendations: ReadonlyArray<{
    tag: string;
    roleNote: string;
  }>;
}

export interface BudgetPresetValues {
  profile: BudgetProfile;
  label: string;
  workingMemoryTurns: number;
  episodicChunkSize: number;
  recallBudgetProseTokens: number;
  actorMaxTokens: number;
  actorTemperature: number;
  clerkTemperature: number;
}

export interface CuratedSuggestionItem {
  modelId: string;
  badge: string;
  rationale: string;
  slotId: string;
}

export interface CuratedSuggestionSlot {
  id: string;
  badge: string;
  rationale: string;
  /** Ordered matchers checked against live probed chat_models; first match wins. */
  matchers: ReadonlyArray<string | RegExp>;
}

export interface WizardConnectionSnapshot {
  providerId: string | null;
  providerName: string;
  providerType: ProviderType;
  presetId: string;
  baseUrl: string;
  chatModels: string[];
  modelsInfo: ProviderModelInfo[];
  protocol: "ollama_native" | "openai_compat" | null;
  reusedExisting: boolean;
  isLocal: boolean;
}

export interface WizardStepMeta {
  id: WizardStepId;
  label: string;
}

export interface DispatchModeInput {
  actorProviderType: ProviderType;
  actorIsLocal: boolean;
  clerkProviderType: ProviderType;
  clerkIsLocal: boolean;
  clerkMirrorsActor: boolean;
}

export type WizardDispatchMode = AgentDispatchMode;
