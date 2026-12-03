import type {
  AppSettings,
  LLMProvider,
  ProbeErrorCode,
  ProfileModelSettingsResponse,
  ProviderModelInfo,
  ProviderType,
  UserModelSettingsPayload,
} from "../../../types";
import {
  DEFAULT_ACTOR_CONTEXT_SIZE,
  DEFAULT_CLERK_CONTEXT_SIZE,
} from "../../models/modelLimits";
import { buildUserModelSettingsPayload, extractDraftFromProfileSettings } from "../../../utils/profilePreferences";
import type { ProviderStatus } from "../ProvidersContext";
import type {
  BudgetPresetValues,
  BudgetProfile,
  CloudPresetId,
  CloudProviderPreset,
  DispatchModeInput,
  ExistingProviderHealth,
  ExistingProviderHealthState,
  LocalDaemonId,
  LocalDaemonPreset,
  OllamaPullTier,
  ProbeBannerState,
  WizardConnectionSnapshot,
  WizardDispatchMode,
  WizardScope,
  WizardStepMeta,
} from "./wizardTypes";

export const LOCAL_DAEMON_PRESETS: readonly LocalDaemonPreset[] = [
  {
    id: "ollama",
    label: "Ollama",
    providerType: "ollama",
    defaultPort: 11434,
    defaultPath: "",
    defaultUrl: "http://localhost:11434",
    supportsBrowserRelay: true,
    description: "Native context sizing, keep-alive, CPU offload & Browser Relay support.",
  },
  {
    id: "lmstudio",
    label: "LM Studio",
    providerType: "openai_compat",
    defaultPort: 1234,
    defaultPath: "/v1",
    defaultUrl: "http://localhost:1234/v1",
    supportsBrowserRelay: false,
    description: "Local desktop server using OpenAI-compatible endpoints.",
  },
  {
    id: "koboldcpp",
    label: "KoboldCpp",
    providerType: "openai_compat",
    defaultPort: 5001,
    defaultPath: "/v1",
    defaultUrl: "http://localhost:5001/v1",
    supportsBrowserRelay: false,
    description: "Single-executable GGUF runner with OpenAI-compatible API.",
  },
  {
    id: "llamacpp",
    label: "llama.cpp server",
    providerType: "openai_compat",
    defaultPort: 8080,
    defaultPath: "/v1",
    defaultUrl: "http://localhost:8080/v1",
    supportsBrowserRelay: false,
    description: "Lightweight llama-server OpenAI-compatible endpoint.",
  },
  {
    id: "vllm",
    label: "vLLM / TabbyAPI / Custom",
    providerType: "openai_compat",
    defaultPort: 8000,
    defaultPath: "/v1",
    defaultUrl: "http://localhost:8000/v1",
    supportsBrowserRelay: false,
    description: "High-throughput local OpenAI-compatible servers or custom URL.",
  },
];

export const CLOUD_PROVIDER_PRESETS: readonly CloudProviderPreset[] = [
  {
    id: "openrouter",
    label: "OpenRouter",
    tier: "native",
    providerType: "openrouter",
    defaultUrl: "https://openrouter.ai/api/v1",
    description: "Unified key for Claude, DeepSeek, Gemini, GPT & free-tier models, with automatic prompt caching.",
    keyHint: "Create a key at openrouter.ai/settings/keys (starts with sk-or-v1-...)",
    keyHelpUrl: "https://openrouter.ai/settings/keys",
    requiresKeyOnServer: true,
    requiresKeyInBrowser: true,
    supportsParallelDispatch: true,
  },
  {
    id: "nanogpt",
    label: "NanoGPT",
    tier: "native",
    providerType: "nanogpt",
    defaultUrl: "https://nano-gpt.com/api/v1",
    description: "Pay-per-prompt or subscription access to frontier and community roleplay models.",
    keyHint: "Obtain your API key from nano-gpt.com/api",
    keyHelpUrl: "https://nano-gpt.com/api",
    requiresKeyOnServer: true,
    requiresKeyInBrowser: true,
    supportsParallelDispatch: true,
  },
  {
    id: "aihorde",
    label: "AI Horde (Free)",
    tier: "native",
    providerType: "aihorde",
    defaultUrl: "https://oai.stablehorde.net/v1",
    description: "Free volunteer GPU network. Zero account needed on server storage; slower queued turns.",
    keyHint: "Optional on server storage (uses anonymous 0000000000); register a free key at aihorde.net for browser storage.",
    keyHelpUrl: "https://aihorde.net/register",
    requiresKeyOnServer: false,
    requiresKeyInBrowser: true,
    supportsParallelDispatch: false,
  },
  {
    id: "openai",
    label: "OpenAI",
    tier: "direct",
    providerType: "openai_compat",
    defaultUrl: "https://api.openai.com/v1",
    description: "Direct OpenAI API access.",
    keyHint: "Obtain an API key from platform.openai.com/api-keys",
    keyHelpUrl: "https://platform.openai.com/api-keys",
    requiresKeyOnServer: true,
    requiresKeyInBrowser: true,
    supportsParallelDispatch: true,
  },
  {
    id: "deepseek",
    label: "DeepSeek",
    tier: "direct",
    providerType: "openai_compat",
    defaultUrl: "https://api.deepseek.com/v1",
    description: "Direct DeepSeek API with strong creative pacing and low token cost.",
    keyHint: "Obtain an API key from platform.deepseek.com",
    keyHelpUrl: "https://platform.deepseek.com/api_keys",
    requiresKeyOnServer: true,
    requiresKeyInBrowser: true,
    supportsParallelDispatch: true,
  },
  {
    id: "groq",
    label: "Groq",
    tier: "direct",
    providerType: "openai_compat",
    defaultUrl: "https://api.groq.com/openai/v1",
    description: "Ultra-fast open-weight inference.",
    keyHint: "Obtain a free or paid key at console.groq.com/keys",
    keyHelpUrl: "https://console.groq.com/keys",
    requiresKeyOnServer: true,
    requiresKeyInBrowser: true,
    supportsParallelDispatch: true,
  },
  {
    id: "gemini",
    label: "Google Gemini",
    tier: "direct",
    providerType: "openai_compat",
    defaultUrl: "https://generativelanguage.googleapis.com/v1beta/openai",
    description: "Google Gemini OpenAI-compatible API.",
    keyHint: "Obtain an API key from Google AI Studio (aistudio.google.com/apikey)",
    keyHelpUrl: "https://aistudio.google.com/apikey",
    requiresKeyOnServer: true,
    requiresKeyInBrowser: true,
    supportsParallelDispatch: true,
  },
  {
    id: "custom",
    label: "Custom OpenAI-Compatible",
    tier: "direct",
    providerType: "openai_compat",
    defaultUrl: "",
    description: "Together, Fireworks, or any custom HTTPS OpenAI-compatible endpoint.",
    keyHint: "Enter your endpoint base URL (ending in /v1) and optional API key.",
    requiresKeyOnServer: false,
    requiresKeyInBrowser: false,
    supportsParallelDispatch: true,
  },
];

/**
 * Curated Ollama pull tags informed by EQ-Bench / roleplay & JSON adherence research (2026-12-01).
 */
export const OLLAMA_PULL_RECOMMENDATIONS: readonly OllamaPullTier[] = [
  {
    id: "vram_8gb",
    tierLabel: "8 GB VRAM",
    recommendations: [
      { tag: "qwen3:8b", roleNote: "Strong all-rounder for fast local prose & structured JSON" },
      { tag: "llama3.1:8b", roleNote: "Reliable JSON/tool compliance for Assistant or lightweight turns" },
    ],
  },
  {
    id: "vram_12_16gb",
    tierLabel: "12–16 GB VRAM",
    recommendations: [
      { tag: "mistral-nemo:12b", roleNote: "Rich, natural roleplay prose sweet spot" },
      { tag: "qwen2.5:14b", roleNote: "Strong memory tracking, complex instructions & JSON reliability" },
    ],
  },
  {
    id: "vram_24gb_plus",
    tierLabel: "24 GB+ VRAM",
    recommendations: [
      { tag: "mistral-small:24b", roleNote: "Nuanced character voice and deep multi-turn roleplay" },
      { tag: "qwen3.8:27b", roleNote: "High context capacity and top-tier instruction adherence" },
    ],
  },
];

export const BUDGET_PRESETS: Record<BudgetProfile, BudgetPresetValues> = {
  cloud: {
    profile: "cloud",
    label: "Frontier Cloud (24 working memory turns · 2048 max tokens · 800 prose recall)",
    workingMemoryTurns: 24,
    episodicChunkSize: 10,
    recallBudgetProseTokens: 800,
    actorMaxTokens: 2048,
    actorTemperature: 0.8,
    clerkTemperature: 0.2,
  },
  local: {
    profile: "local",
    label: "Balanced Local / Community (12 working memory turns · 1024 max tokens · 450 prose recall)",
    workingMemoryTurns: 12,
    episodicChunkSize: 6,
    recallBudgetProseTokens: 450,
    actorMaxTokens: 1024,
    actorTemperature: 0.75,
    clerkTemperature: 0.2,
  },
  webgpu: {
    profile: "webgpu",
    label: "Browser WebGPU (8 working memory turns · 768 max tokens · 350 prose recall)",
    workingMemoryTurns: 8,
    episodicChunkSize: 6,
    recallBudgetProseTokens: 350,
    actorMaxTokens: 768,
    actorTemperature: 0.75,
    clerkTemperature: 0.2,
  },
};

export function getLocalDaemonPreset(id: LocalDaemonId): LocalDaemonPreset {
  return LOCAL_DAEMON_PRESETS.find((d) => d.id === id) ?? LOCAL_DAEMON_PRESETS[0];
}

export function getCloudProviderPreset(id: string): CloudProviderPreset {
  return CLOUD_PROVIDER_PRESETS.find((c) => c.id === id) ?? CLOUD_PROVIDER_PRESETS[0];
}

export function getWizardSteps(opts: {
  zeroInstall: boolean;
  localSelected: boolean;
  localSkipped: boolean;
  cloudSelected: boolean;
}): WizardStepMeta[] {
  if (opts.zeroInstall) {
    return [
      { id: "hosting", label: "1. Hosting" },
      { id: "models", label: "2. Models" },
      { id: "review", label: "3. Review" },
    ];
  }
  const steps: WizardStepMeta[] = [{ id: "hosting", label: "1. Hosting" }];
  let num = 2;
  if (opts.localSelected && !opts.localSkipped) {
    steps.push({ id: "connect_local", label: `${num++}. Connect Local` });
  }
  if (opts.cloudSelected) {
    steps.push({ id: "connect_cloud", label: `${num++}. Connect Cloud` });
  }
  steps.push({ id: "models", label: `${num++}. Models` });
  steps.push({ id: "review", label: `${num++}. Review` });
  return steps;
}

/**
 * When an Admin targets localhost/127.0.0.1 for a server-side local daemon, return both the
 * literal URL and a `host.docker.internal` fallback so Docker installs connect automatically.
 */
export function buildDockerProbeCandidates(rawUrl: string): string[] {
  const trimmed = rawUrl.trim().replace(/\/+$/, "");
  if (!trimmed) return [];
  try {
    const parsed = new URL(trimmed);
    const host = parsed.hostname.toLowerCase();
    if (host === "localhost" || host === "127.0.0.1" || host === "::1") {
      const port = parsed.port ? `:${parsed.port}` : "";
      const path = parsed.pathname.replace(/\/+$/, "");
      const dockerUrl = `${parsed.protocol}//host.docker.internal${port}${path}`;
      return dockerUrl === trimmed ? [trimmed] : [trimmed, dockerUrl];
    }
  } catch {
    return [trimmed];
  }
  return [trimmed];
}

export function normalizeUrlForMatch(raw: string | null | undefined): string {
  return (raw ?? "").trim().replace(/\/+$/, "").toLowerCase();
}

function extractHostForMatch(raw: string | null | undefined): string | null {
  const norm = normalizeUrlForMatch(raw);
  if (!norm) return null;
  try {
    return new URL(norm).host.toLowerCase();
  } catch {
    return null;
  }
}

function extractHostnameForMatch(raw: string | null | undefined): string | null {
  const norm = normalizeUrlForMatch(raw);
  if (!norm) return null;
  try {
    return new URL(norm).hostname.replace(/^\[|\]$/g, "").toLowerCase();
  } catch {
    return null;
  }
}

function extractUrlPort(raw: string | null | undefined): number | null {
  const norm = normalizeUrlForMatch(raw);
  if (!norm) return null;
  try {
    const portStr = new URL(norm).port;
    if (!portStr) return null;
    const parsed = Number(portStr);
    return Number.isFinite(parsed) ? parsed : null;
  } catch {
    return null;
  }
}

const KNOWN_DIRECT_CLOUD_HOSTS: ReadonlySet<string> = new Set(
  CLOUD_PROVIDER_PRESETS.filter((p) => p.tier === "direct" && p.defaultUrl)
    .map((p) => extractHostForMatch(p.defaultUrl))
    .filter((h): h is string => Boolean(h))
);

const EXPLICIT_LOCAL_OPENAI_PORTS: ReadonlySet<number> = new Set([1234, 5001, 8080]);
const ALL_LOCAL_OPENAI_PORTS: ReadonlySet<number> = new Set([1234, 5001, 8080, 8000]);
const LOOPBACK_HOSTS: ReadonlySet<string> = new Set([
  "localhost",
  "127.0.0.1",
  "::1",
  "host.docker.internal",
]);

function isPrivateIpv4Hostname(hostname: string): boolean {
  const parts = hostname.split(".");
  if (parts.length !== 4) return false;
  const nums = parts.map((p) => (/^\d{1,3}$/.test(p) ? Number(p) : -1));
  if (nums.some((n) => n < 0 || n > 255)) return false;
  const [a, b] = nums;
  if (a === 10 || a === 127) return true;
  if (a === 192 && b === 168) return true;
  if (a === 172 && b >= 16 && b <= 31) return true;
  if (a === 169 && b === 254) return true;
  return false;
}

export function isLocalOrLanHostname(hostname: string | null): boolean {
  if (!hostname) return false;
  const h = hostname.toLowerCase();
  if (LOOPBACK_HOSTS.has(h)) return true;
  if (isPrivateIpv4Hostname(h)) return true;
  if (h.endsWith(".local") || h.endsWith(".lan") || h.endsWith(".internal")) return true;
  if (!h.includes(".")) return true;
  return false;
}

function inferDefaultProtocol(type: ProviderType): "ollama_native" | "openai_compat" {
  return type === "ollama" || type === "browser_ollama" ? "ollama_native" : "openai_compat";
}

function formatUnusableMessage(reason: LLMProvider["unusable_reason"]): string {
  if (reason === "disabled") return "Provider is disabled.";
  if (reason === "byop_disabled") return "Personal providers are disabled by administrator.";
  if (reason === "browser_storage_disabled") {
    return "Browser-only credential storage is disabled by administrator.";
  }
  return "Provider is currently unavailable.";
}

export function isAuthRecoveryErrorCode(code: ProbeErrorCode | null | undefined): boolean {
  return code === "unauthorized" || code === "browser_credential_missing";
}

export function evaluateExistingProviderHealth(
  provider: LLMProvider,
  status: Record<string, ProviderStatus>,
  overrideProbe?: ProbeBannerState | null
): ExistingProviderHealth {
  if (overrideProbe) {
    if (overrideProbe.reachable) {
      const modelsInfo: ProviderModelInfo[] =
        overrideProbe.modelsInfo.length > 0 ? overrideProbe.modelsInfo : provider.cached_models;
      const chatModels =
        overrideProbe.chatModels.length > 0
          ? overrideProbe.chatModels
          : modelsInfo.filter((m) => !m.is_embedding).map((m) => m.name);
      return {
        state: "healthy",
        chatModels,
        modelsInfo,
        protocol: overrideProbe.protocol ?? inferDefaultProtocol(provider.type),
        errorCode: null,
        error: null,
      };
    }
    return {
      state: "unhealthy",
      chatModels: [],
      modelsInfo: [],
      protocol: null,
      errorCode: overrideProbe.errorCode ?? "unknown",
      error: overrideProbe.error ?? null,
      needsCorsOrLnaSetup: overrideProbe.needsCorsOrLnaSetup,
      corsConfirmed: overrideProbe.corsConfirmed,
    };
  }

  if (!provider.usable) {
    return {
      state: "unhealthy",
      chatModels: [],
      modelsInfo: [],
      protocol: null,
      errorCode: "blocked_by_policy",
      error: formatUnusableMessage(provider.unusable_reason),
    };
  }

  const st = status[provider.id];
  if (st?.state === "probing") {
    return {
      state: "probing",
      chatModels: [],
      modelsInfo: [],
      protocol: null,
      errorCode: null,
      error: null,
    };
  }

  const versionMatches = st && st.forVersion === provider.version;
  if (versionMatches && st.state === "connected" && st.result?.reachable === true) {
    const modelsInfo =
      st.result.models.length > 0 ? st.result.models : provider.cached_models;
    const chatModels =
      st.result.chat_models.length > 0
        ? st.result.chat_models
        : modelsInfo.filter((m) => !m.is_embedding).map((m) => m.name);
    return {
      state: "healthy",
      chatModels,
      modelsInfo,
      protocol: st.result.protocol ?? inferDefaultProtocol(provider.type),
      errorCode: null,
      error: null,
    };
  }

  if (versionMatches && st.state === "unreachable") {
    return {
      state: "unhealthy",
      chatModels: [],
      modelsInfo: [],
      protocol: null,
      errorCode: st.result?.error_code ?? provider.last_error_code ?? "unknown",
      error: st.result?.error ?? null,
    };
  }

  if (provider.last_error_code) {
    return {
      state: "unhealthy",
      chatModels: [],
      modelsInfo: [],
      protocol: null,
      errorCode: provider.last_error_code,
      error: null,
    };
  }

  if (provider.last_probed_at) {
    const modelsInfo = provider.cached_models;
    const chatModels = modelsInfo.filter((m) => !m.is_embedding).map((m) => m.name);
    return {
      state: "healthy",
      chatModels,
      modelsInfo,
      protocol: inferDefaultProtocol(provider.type),
      errorCode: null,
      error: null,
    };
  }

  return {
    state: "unknown",
    chatModels: [],
    modelsInfo: [],
    protocol: null,
    errorCode: null,
    error: null,
  };
}

const HEALTH_SORT_RANK: Record<ExistingProviderHealthState, number> = {
  healthy: 0,
  probing: 1,
  unknown: 2,
  unhealthy: 3,
};

function sortExistingByHealth(
  matches: LLMProvider[],
  status: Record<string, ProviderStatus>
): LLMProvider[] {
  return [...matches].sort((a, b) => {
    const rankA = HEALTH_SORT_RANK[evaluateExistingProviderHealth(a, status).state];
    const rankB = HEALTH_SORT_RANK[evaluateExistingProviderHealth(b, status).state];
    if (rankA !== rankB) return rankA - rankB;
    return (b.updated_at || "").localeCompare(a.updated_at || "");
  });
}

export function findMatchingExistingLocalProviders(
  providers: readonly LLMProvider[],
  status: Record<string, ProviderStatus>,
  scope: WizardScope,
  daemonId: LocalDaemonId,
  effectiveLocalType: ProviderType
): LLMProvider[] {
  const inScope = providers.filter((p) => p.scope === scope && p.is_enabled);
  if (effectiveLocalType === "ollama" || effectiveLocalType === "browser_ollama") {
    return sortExistingByHealth(
      inScope.filter((p) => p.type === effectiveLocalType),
      status
    );
  }
  const daemon = getLocalDaemonPreset(daemonId);
  const matches = inScope.filter((p) => {
    if (p.type !== "openai_compat") return false;
    const host = extractHostForMatch(p.base_url);
    if (host && KNOWN_DIRECT_CLOUD_HOSTS.has(host)) return false;
    const hostname = extractHostnameForMatch(p.base_url);
    const port = extractUrlPort(p.base_url);
    if (daemonId === "vllm") {
      if (scope === "system") {
        return (
          (port !== null &&
            port !== 80 &&
            port !== 443 &&
            !EXPLICIT_LOCAL_OPENAI_PORTS.has(port)) ||
          (port === null && isLocalOrLanHostname(hostname))
        );
      }
      return port === null || !EXPLICIT_LOCAL_OPENAI_PORTS.has(port);
    }
    return port === daemon.defaultPort;
  });
  return sortExistingByHealth(matches, status);
}

export function findMatchingExistingCloudProviders(
  providers: readonly LLMProvider[],
  status: Record<string, ProviderStatus>,
  scope: WizardScope,
  presetId: CloudPresetId
): LLMProvider[] {
  const inScope = providers.filter((p) => p.scope === scope && p.is_enabled);
  const preset = getCloudProviderPreset(presetId);
  if (
    preset.providerType === "openrouter" ||
    preset.providerType === "nanogpt" ||
    preset.providerType === "aihorde"
  ) {
    return sortExistingByHealth(
      inScope.filter((p) => p.type === preset.providerType),
      status
    );
  }
  if (preset.id === "custom") {
    const matches = inScope.filter((p) => {
      if (p.type !== "openai_compat") return false;
      const host = extractHostForMatch(p.base_url);
      if (host && KNOWN_DIRECT_CLOUD_HOSTS.has(host)) return false;
      const hostname = extractHostnameForMatch(p.base_url);
      if (isLocalOrLanHostname(hostname)) return false;
      const port = extractUrlPort(p.base_url);
      if (port !== null && ALL_LOCAL_OPENAI_PORTS.has(port)) return false;
      return true;
    });
    return sortExistingByHealth(matches, status);
  }
  const targetHost = extractHostForMatch(preset.defaultUrl);
  const matches = inScope.filter(
    (p) => p.type === "openai_compat" && targetHost !== null && extractHostForMatch(p.base_url) === targetHost
  );
  return sortExistingByHealth(matches, status);
}

export function buildSnapshotFromExistingProvider(
  provider: LLMProvider,
  health: ExistingProviderHealth,
  opts: { presetId: string; isLocal: boolean }
): WizardConnectionSnapshot {
  return {
    providerId: provider.id,
    providerName: provider.name,
    providerType: provider.type,
    presetId: opts.presetId,
    baseUrl: provider.base_url ?? "",
    chatModels: health.chatModels,
    modelsInfo: health.modelsInfo,
    protocol: health.protocol ?? inferDefaultProtocol(provider.type),
    reusedExisting: true,
    isLocal: opts.isLocal,
  };
}

export function pickUniqueProviderName(
  baseName: string,
  providers: readonly LLMProvider[],
  scope: WizardScope
): string {
  const base = baseName.trim() || "Provider";
  const taken = new Set(
    providers
      .filter((p) => p.scope === scope)
      .map((p) => p.name.trim().toLowerCase())
  );
  if (!taken.has(base.toLowerCase())) {
    return base;
  }
  let suffix = 2;
  while (taken.has(`${base} ${suffix}`.toLowerCase())) {
    suffix += 1;
  }
  return `${base} ${suffix}`;
}

export function detectMatchingExistingProvider(
  providers: readonly LLMProvider[],
  scope: WizardScope,
  targetType: ProviderType,
  normalizedUrl?: string | null
): LLMProvider | null {
  const inScope = providers.filter((p) => p.scope === scope && p.is_enabled);
  if (targetType === "webgpu" || targetType === "aihorde") {
    return inScope.find((p) => p.type === targetType) ?? null;
  }
  if (targetType === "openrouter" || targetType === "nanogpt") {
    const targetHost = extractHostForMatch(normalizedUrl);
    if (!targetHost) {
      return inScope.find((p) => p.type === targetType) ?? null;
    }
    return (
      inScope.find((p) => {
        if (p.type !== targetType) return false;
        const pHost = extractHostForMatch(p.base_url);
        return !pHost || pHost === targetHost;
      }) ?? null
    );
  }
  const targetNorm = normalizeUrlForMatch(normalizedUrl);
  if (targetType === "browser_ollama") {
    return (
      inScope.find(
        (p) =>
          p.type === "browser_ollama" &&
          (!targetNorm || normalizeUrlForMatch(p.base_url) === targetNorm)
      ) ??
      inScope.find((p) => p.type === "browser_ollama") ??
      null
    );
  }
  if (!targetNorm) {
    return inScope.find((p) => p.type === targetType) ?? null;
  }
  const exact = inScope.find(
    (p) => p.type === targetType && normalizeUrlForMatch(p.base_url) === targetNorm
  );
  if (exact) return exact;
  if (targetType === "ollama") {
    // Also match host.docker.internal <-> localhost equivalents if already configured in Admin
    const altDocker = targetNorm.replace("://localhost", "://host.docker.internal");
    const altLocal = targetNorm.replace("://host.docker.internal", "://localhost");
    return (
      inScope.find(
        (p) =>
          p.type === "ollama" &&
          (normalizeUrlForMatch(p.base_url) === altDocker ||
            normalizeUrlForMatch(p.base_url) === altLocal)
      ) ?? null
    );
  }
  return null;
}

/**
 * Discover enabled, healthy Ollama providers accessible in the active scope with >= 1 chat model
 * so Cloud-only wizard runs can include them automatically in Step 3 without extra clicks.
 */
export function findHealthyOllamaProviders(
  providers: readonly LLMProvider[],
  status: Record<string, ProviderStatus>,
  scope: WizardScope
): LLMProvider[] {
  return providers.filter((p) => {
    if (!p.is_enabled || !p.usable) return false;
    if (p.type !== "ollama" && p.type !== "browser_ollama") return false;
    if (scope === "system" && p.scope !== "system") return false;
    // Personal BYOP users can use their own personal browser_ollama or shared system ollama
    const st = status[p.id];
    const probeOk = st?.result?.reachable === true;
    const chatCount =
      st?.result?.chat_models?.length ??
      p.cached_models.filter((m) => !m.is_embedding).length;
    if (probeOk && chatCount > 0) return true;
    // Allow cached healthy probe when status is absent or still probing without an explicit unreachable error
    if ((!st || (st.state !== "unreachable" && !st.result)) && !p.last_error_code && p.last_probed_at && chatCount > 0) {
      return true;
    }
    return false;
  });
}

export function areMemoryBudgetsCustomized(values: {
  workingMemoryTurns?: number | null;
  episodicChunkSize?: number | null;
  recallBudgetProseTokens?: number | null;
  actorMaxTokens?: number | null;
}): boolean {
  const wm = values.workingMemoryTurns ?? 12;
  const chunk = values.episodicChunkSize ?? 6;
  const recall = values.recallBudgetProseTokens ?? 450;
  const maxTok = values.actorMaxTokens ?? 1024;
  return wm !== 12 || chunk !== 6 || recall !== 450 || maxTok !== 1024;
}

/**
 * Pure Cloud (both Actor and Clerk on non-AI-Horde cloud endpoints) unlocks parallel dispatch;
 * any local server, WebGPU, AI Horde, or Hybrid Cloud + Local setup stays sequential to prevent
 * single-GPU queue timeouts.
 */
export function computeRecommendedDispatchMode(input: DispatchModeInput): WizardDispatchMode {
  const isSequentialType = (t: ProviderType, isLocal: boolean) =>
    isLocal || t === "ollama" || t === "browser_ollama" || t === "webgpu" || t === "aihorde";

  if (isSequentialType(input.actorProviderType, input.actorIsLocal)) {
    return "sequential";
  }
  if (!input.clerkMirrorsActor && isSequentialType(input.clerkProviderType, input.clerkIsLocal)) {
    return "sequential";
  }
  return "parallel";
}

export function isLocalContextProvider(type: ProviderType): boolean {
  return type === "ollama" || type === "browser_ollama" || type === "webgpu";
}

export interface WizardApplyPlan {
  actorProviderId: string;
  actorProviderType: ProviderType;
  actorModel: string;
  actorContextSize: number | null;
  clerkProviderId: string;
  clerkProviderType: ProviderType;
  clerkModel: string;
  clerkContextSize: number | null;
  clerkMirrorsActor: boolean;
  clerkRunOnCpu: boolean;
  dispatchMode: WizardDispatchMode;
  budgetProfile: BudgetProfile;
  applyBudgets: boolean;
  pauseRouting: boolean;
}

export function buildAdminSettingsPatch(
  current: AppSettings,
  plan: WizardApplyPlan
): AppSettings {
  const preset = BUDGET_PRESETS[plan.budgetProfile];
  const actorIsOllamaOrWebGpu = isLocalContextProvider(plan.actorProviderType);
  const clerkIsOllama =
    plan.clerkProviderType === "ollama" || plan.clerkProviderType === "browser_ollama";
  const clerkIsOllamaOrWebGpu = isLocalContextProvider(plan.clerkProviderType);

  const nextActorProfile = {
    ...current.actor_profile,
    provider_id: plan.actorProviderId,
    model: plan.actorModel,
    context_size: actorIsOllamaOrWebGpu
      ? plan.actorContextSize ?? current.actor_profile.context_size ?? DEFAULT_ACTOR_CONTEXT_SIZE
      : current.actor_profile.context_size ?? DEFAULT_ACTOR_CONTEXT_SIZE,
    ...(plan.applyBudgets
      ? {
          max_tokens: preset.actorMaxTokens,
          temperature: preset.actorTemperature,
        }
      : {}),
  };

  const nextClerkProfile = plan.clerkMirrorsActor
    ? {
        ...current.clerk_profile,
        provider_id: plan.actorProviderId,
        model: plan.actorModel,
        run_on_cpu: false,
        context_size: nextActorProfile.context_size,
        ...(plan.applyBudgets ? { temperature: preset.clerkTemperature } : {}),
      }
    : {
        ...current.clerk_profile,
        provider_id: plan.clerkProviderId,
        model: plan.clerkModel,
        run_on_cpu: clerkIsOllama ? plan.clerkRunOnCpu : false,
        context_size: clerkIsOllamaOrWebGpu
          ? plan.clerkContextSize ?? current.clerk_profile.context_size ?? DEFAULT_CLERK_CONTEXT_SIZE
          : current.clerk_profile.context_size ?? DEFAULT_CLERK_CONTEXT_SIZE,
        ...(plan.applyBudgets ? { temperature: preset.clerkTemperature } : {}),
      };

  const nextMemory = plan.applyBudgets
    ? {
        ...current.memory_config,
        working_memory_turns: preset.workingMemoryTurns,
        episodic_chunk_size: preset.episodicChunkSize,
        recall_budget_prose_tokens: preset.recallBudgetProseTokens,
      }
    : current.memory_config;

  const nextRouting =
    plan.pauseRouting && current.model_routing
      ? { ...current.model_routing, enabled: false }
      : current.model_routing;

  return {
    ...current,
    actor_profile: nextActorProfile,
    clerk_profile: nextClerkProfile,
    clerk_mirrors_actor: plan.clerkMirrorsActor,
    agent_dispatch_mode: plan.dispatchMode,
    memory_config: nextMemory,
    model_routing: nextRouting,
  };
}

export function buildProfilePayloadPatch(
  current: ProfileModelSettingsResponse,
  plan: WizardApplyPlan
): UserModelSettingsPayload {
  const draft = extractDraftFromProfileSettings(current);
  const preset = BUDGET_PRESETS[plan.budgetProfile];
  const actorIsOllamaOrWebGpu = isLocalContextProvider(plan.actorProviderType);
  const clerkIsOllama =
    plan.clerkProviderType === "ollama" || plan.clerkProviderType === "browser_ollama";
  const clerkIsOllamaOrWebGpu = isLocalContextProvider(plan.clerkProviderType);

  draft.actorProviderId = plan.actorProviderId;
  draft.actorModel = plan.actorModel;
  if (actorIsOllamaOrWebGpu && plan.actorContextSize != null) {
    draft.actorContextSize = plan.actorContextSize;
  }

  draft.clerkMirrorsActor = plan.clerkMirrorsActor;
  if (plan.clerkMirrorsActor) {
    draft.clerkProviderId = plan.actorProviderId;
    draft.clerkModel = plan.actorModel;
    draft.clerkRunOnCpu = false;
    draft.clerkContextSize = draft.actorContextSize;
  } else {
    draft.clerkProviderId = plan.clerkProviderId;
    draft.clerkModel = plan.clerkModel;
    draft.clerkRunOnCpu = clerkIsOllama ? plan.clerkRunOnCpu : false;
    if (clerkIsOllamaOrWebGpu && plan.clerkContextSize != null) {
      draft.clerkContextSize = plan.clerkContextSize;
    }
  }

  if (plan.applyBudgets) {
    draft.actorTokens = preset.actorMaxTokens;
    draft.actorTemp = preset.actorTemperature;
    draft.clerkTemp = preset.clerkTemperature;
    draft.workingMemoryTurns = preset.workingMemoryTurns;
    draft.recallBudgetProseTokens = preset.recallBudgetProseTokens;
  }

  if (plan.pauseRouting && draft.modelRouting) {
    draft.modelRouting = { ...draft.modelRouting, enabled: false };
  }

  return buildUserModelSettingsPayload(draft, current);
}
