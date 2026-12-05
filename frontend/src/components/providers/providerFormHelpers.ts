import type {
  LLMProvider,
  ProviderColor,
  ProviderReference,
  ProviderScope,
  ProviderType,
} from "../../types";
import { PROVIDER_COLORS } from "./ProviderBadges";

export interface ProviderTypeOption {
  type: ProviderType;
  label: string;
}

export interface ProviderTypeGroup {
  id: "server_cloud" | "browser";
  label: string;
  items: ProviderTypeOption[];
}

export const DEFAULT_URL_BY_TYPE: Record<ProviderType, string> = {
  ollama: "",
  openai_compat: "",
  openrouter: "https://openrouter.ai/api/v1",
  aihorde: "https://oai.stablehorde.net/v1",
  nanogpt: "https://nano-gpt.com/api/v1",
  browser_ollama: "http://localhost:11434",
  webgpu: "webgpu://browser",
};

export const ADMIN_DEFAULT_OLLAMA_URL = "http://localhost:11434";

export const DEFAULT_NAME_BY_TYPE: Record<ProviderType, string> = {
  ollama: "",
  openai_compat: "OpenAI-Compatible",
  openrouter: "OpenRouter",
  aihorde: "AI Horde",
  nanogpt: "NanoGPT",
  browser_ollama: "Ollama (Browser Relay)",
  webgpu: "WebGPU",
};

export const PRESET_NAMES: ReadonlySet<string> = new Set([
  "Ollama",
  "OpenAI-Compatible",
  "OpenAI API",
  "OpenRouter",
  "AI Horde",
  "NanoGPT",
  "Ollama (Browser Relay)",
  "Local Ollama (Browser)",
  "WebGPU",
  "Browser WebGPU",
]);

export const PRESET_URLS: ReadonlySet<string> = new Set([
  "https://openrouter.ai/api/v1",
  "https://oai.stablehorde.net/v1",
  "https://nano-gpt.com/api/v1",
  "https://api.nano-gpt.com/api/v1",
  "http://localhost:11434",
  "webgpu://browser",
]);

/**
 * Categorized provider type groups for the Add/Edit provider picker.
 * Personal BYOP providers disallow loopback/private server addresses, so the
 * non-browser group is labeled "Remote & Cloud" for user scope and "Server & Cloud" for admins.
 */
export function getProviderTypeGroups(scope: ProviderScope): ProviderTypeGroup[] {
  return [
    {
      id: "server_cloud",
      label: scope === "user" ? "Remote & Cloud" : "Server & Cloud",
      items: [
        { type: "ollama", label: "Ollama" },
        { type: "openai_compat", label: "OpenAI-Compatible" },
        { type: "openrouter", label: "OpenRouter" },
        { type: "nanogpt", label: "NanoGPT" },
        { type: "aihorde", label: "AI Horde" },
      ],
    },
    {
      id: "browser",
      label: "Browser",
      items: [
        { type: "webgpu", label: "WebGPU" },
        { type: "browser_ollama", label: "Ollama (Browser Relay)" },
      ],
    },
  ];
}

/**
 * Resolve the initial/preset URL for a provider type and scope.
 * Admin system Ollama pre-fills http://localhost:11434 for one-click setup;
 * personal BYOP Ollama stays blank because SSRF policy rejects loopback URLs.
 */
export function getDefaultUrlForType(
  type: ProviderType,
  scope: ProviderScope
): string {
  if (type === "ollama") {
    return scope === "system" ? ADMIN_DEFAULT_OLLAMA_URL : "";
  }
  return DEFAULT_URL_BY_TYPE[type] ?? "";
}

/**
 * Pick the first accent color from PROVIDER_COLORS (excluding "neutral") not
 * currently used by any existing provider, falling back to "neutral" when all are taken.
 */
export function pickSuggestedProviderColor(
  existingProviders: Pick<LLMProvider, "color">[]
): ProviderColor {
  const used = new Set(existingProviders.map((p) => p.color));
  for (const option of PROVIDER_COLORS) {
    if (option.value !== "neutral" && !used.has(option.value)) {
      return option.value;
    }
  }
  return "neutral";
}

/** Human-readable description of a provider role/override reference blocker. */
export function describeProviderReference(ref: ProviderReference): string {
  if (ref.kind === "user_override") {
    return `${ref.user_count} user override(s) (will reset to defaults)`;
  }
  if (ref.kind === "embedding") {
    return "the embedding engine";
  }
  if (ref.role === "chapter_actor") {
    return "Chapter Novelization";
  }
  return `the ${ref.role ?? "model"} role`;
}
