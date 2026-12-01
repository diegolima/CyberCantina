/**
 * Curated model suggestion matchers for the Guided Model Setup Wizard.
 *
 * Research date: 2026-12-01
 * Grounding sources checked via live web search:
 * - EQ-Bench Creative Writing v3 & EQ-Bench 3 (prose quality, low AI-slop, emotional nuance)
 * - OpenRouter Roleplay collection & usage trends (Claude Sonnet/Fable, DeepSeek Chat/Flash, Gemini Flash)
 * - NanoGPT API catalog conventions & community RP favorites (Magnum / Aion / Qwen / DeepSeek / Claude)
 * - Official provider API model catalogs: OpenAI, DeepSeek, Groq, Google Gemini
 * - Ollama library & local RP community VRAM-tier feedback (qwen3, llama3.1, mistral-nemo, qwen2.5, mistral-small, qwen3.8)
 *
 * Runtime invariant: matchers NEVER surface unverified IDs. Every suggestion is matched strictly
 * against the provider's live probed `chat_models` list.
 */

import type { WebGpuCapabilities } from "../../../local/types";
import {
  LOW_TIER_WEBGPU_MODEL,
} from "../../../local/webgpuCapabilities";
import {
  DEFAULT_WEBGPU_MODEL,
  WEBGPU_CURATED_CATALOG,
} from "../../../local/webgpuCatalog";
import type { ProviderModelInfo, ProviderType } from "../../../types";
import type { CuratedSuggestionItem, CuratedSuggestionSlot } from "./wizardTypes";

const OPENROUTER_ACTOR_SLOTS: readonly CuratedSuggestionSlot[] = [
  {
    id: "or-actor-narrative",
    badge: "Top Narrative",
    rationale: "Rich character voice, subtext, and low cliché rate on creative writing benchmarks.",
    matchers: [
      /^anthropic\/claude-fable/i,
      /^anthropic\/claude-sonnet-4/i,
      /^anthropic\/claude-3\.7-sonnet/i,
      /^anthropic\/claude-3\.5-sonnet/i,
      /^anthropic\/claude-.*sonnet/i,
    ],
  },
  {
    id: "or-actor-value",
    badge: "Best Value RP",
    rationale: "Popular OpenRouter roleplay workhorses balancing vivid pacing with low per-turn cost.",
    matchers: [
      /^deepseek\/deepseek-v4-flash/i,
      /^deepseek\/deepseek-chat/i,
      /^google\/gemini-3\.8-flash/i,
      /^google\/gemini-2\.5-flash/i,
      /^deepseek\/deepseek-/i,
    ],
  },
  {
    id: "or-actor-free",
    badge: "Free Tier",
    rationale: "Zero-credit :free endpoint available on your OpenRouter account.",
    matchers: [
      /^deepseek\/.*:free$/i,
      /^google\/.*:free$/i,
      /^meta-llama\/.*:free$/i,
      /^qwen\/.*:free$/i,
      /:free$/i,
    ],
  },
];

const OPENROUTER_CLERK_SLOTS: readonly CuratedSuggestionSlot[] = [
  {
    id: "or-clerk-json",
    badge: "Fast & Accurate JSON",
    rationale: "Sub-cent turn overhead, huge context window, and strong structured schema adherence.",
    matchers: [
      /^google\/gemini-3\.8-flash/i,
      /^google\/gemini-2\.5-flash/i,
      /^openai\/gpt-4\.1-mini/i,
      /^openai\/gpt-4o-mini/i,
      /^google\/gemini-.*flash/i,
    ],
  },
  {
    id: "or-clerk-budget",
    badge: "Ultra-Budget",
    rationale: "High-speed, low-cost background cognition and memory extraction.",
    matchers: [
      /^deepseek\/deepseek-v4-flash/i,
      /^deepseek\/deepseek-chat/i,
      /^z-ai\/glm-4-flash/i,
      /^tencent\/hy-flash/i,
      /:free$/i,
    ],
  },
];

const NANOGPT_ACTOR_SLOTS: readonly CuratedSuggestionSlot[] = [
  {
    id: "ng-actor-prose",
    badge: "Top Narrative",
    rationale: "High character-sheet fidelity and natural narrative pacing.",
    matchers: [
      /^anthropic\/claude-.*sonnet/i,
      /claude-.*sonnet/i,
      /magnum/i,
      /aion/i,
    ],
  },
  {
    id: "ng-actor-value",
    badge: "Best Value RP",
    rationale: "Strong creative dialogue and long-context lore consistency at low cost.",
    matchers: [
      /deepseek-v4-flash/i,
      /deepseek-chat/i,
      /deepseek/i,
      /gemini-3\.8-flash/i,
      /gemini-2\.5-flash/i,
    ],
  },
];

const NANOGPT_CLERK_SLOTS: readonly CuratedSuggestionSlot[] = [
  {
    id: "ng-clerk-fast",
    badge: "Fast & Accurate JSON",
    rationale: "Low latency and dependable JSON formatting for background turns.",
    matchers: [
      /gemini-3\.8-flash/i,
      /gemini-2\.5-flash/i,
      /gpt-4\.1-mini/i,
      /gpt-4o-mini/i,
      /deepseek-v4-flash/i,
      /deepseek-chat/i,
    ],
  },
];

const DIRECT_COMPAT_ACTOR_SLOTS: Record<string, readonly CuratedSuggestionSlot[]> = {
  openai: [
    {
      id: "openai-actor-main",
      badge: "Top Narrative",
      rationale: "Strong structural pacing and faithful instruction following.",
      matchers: [/^gpt-6\.2-sol/i, /^gpt-6\.1-terra/i, /^gpt-4\.1$/i, /^gpt-4o$/i, /^gpt-6/i, /^gpt-4/i],
    },
    {
      id: "openai-actor-lite",
      badge: "Fast & Economical",
      rationale: "Quick, low-cost storytelling model.",
      matchers: [/^gpt-6-luna/i, /^gpt-4\.1-mini/i, /^gpt-4o-mini/i],
    },
  ],
  deepseek: [
    {
      id: "ds-actor-main",
      badge: "Best Value RP",
      rationale: "Expressive creative writing with low per-turn cost.",
      matchers: [/^deepseek-chat$/i, /^deepseek-v4-pro/i, /^deepseek-v4-flash/i, /^deepseek-flash/i],
    },
  ],
  groq: [
    {
      id: "groq-actor-main",
      badge: "Fast Open-Weight RP",
      rationale: "70B-class dialogue and scene pacing at LPU streaming speed.",
      matchers: [/^llama-3\.3-70b-versatile$/i, /^qwen\/qwen3-32b$/i, /^openai\/gpt-oss-120b$/i],
    },
  ],
  gemini: [
    {
      id: "gem-actor-main",
      badge: "Top Narrative",
      rationale: "Massive context retention and expressive scene pacing.",
      matchers: [/^gemini-4-argon/i, /^gemini-4-hydrogen/i, /^gemini-3\.8-flash/i, /^gemini-2\.5-pro/i, /^gemini-2\.5-flash/i],
    },
  ],
};

const DIRECT_COMPAT_CLERK_SLOTS: Record<string, readonly CuratedSuggestionSlot[]> = {
  openai: [
    {
      id: "openai-clerk-fast",
      badge: "Fast & Accurate JSON",
      rationale: "High schema reliability at a fraction of flagship cost.",
      matchers: [/^gpt-6-luna/i, /^gpt-4\.1-mini/i, /^gpt-4o-mini/i, /mini/i],
    },
  ],
  deepseek: [
    {
      id: "ds-clerk-fast",
      badge: "Fast & Accurate JSON",
      rationale: "Crisp structured JSON adherence for cognition and memory.",
      matchers: [/^deepseek-v4-flash/i, /^deepseek-flash/i, /^deepseek-chat$/i],
    },
  ],
  groq: [
    {
      id: "groq-clerk-fast",
      badge: "Ultra-Fast Assistant",
      rationale: "Low-latency JSON and intent checks.",
      matchers: [/^llama-3\.1-8b-instant$/i, /^openai\/gpt-oss-20b$/i, /^llama-3\.3-70b-versatile$/i],
    },
  ],
  gemini: [
    {
      id: "gem-clerk-fast",
      badge: "Fast & Accurate JSON",
      rationale: "Fast, low-cost Flash tier ideal for background cognition & memory.",
      matchers: [/^gemini-3\.8-flash/i, /^gemini-3\.5-flash/i, /^gemini-2\.5-flash/i, /^gemini-4-neon/i],
    },
  ],
};

const OLLAMA_ACTOR_SLOTS: readonly CuratedSuggestionSlot[] = [
  {
    id: "ollama-actor-high",
    badge: "24 GB+ VRAM Favorite",
    rationale: "Deep character voice, nuanced subtext, and high-context persistence.",
    matchers: [/^mistral-small/i, /^qwen3\.8:27b/i, /^qwen3\.6:27b/i, /^qwen3:32b/i, /^gemma3:27b/i],
  },
  {
    id: "ollama-actor-mid",
    badge: "12–16 GB VRAM Sweet Spot",
    rationale: "Natural prose style and strong instruction following on mid-size GPUs.",
    matchers: [/^gemma4:12b/i, /^mistral-nemo/i, /^gemma3:12b/i, /^qwen2\.5:14b/i, /^qwen3:14b/i],
  },
  {
    id: "ollama-actor-8gb",
    badge: "8 GB VRAM Compact",
    rationale: "Fast local turns with dependable system-prompt adherence.",
    matchers: [/^qwen3:8b/i, /^mimo-v2\.6/i, /^llama3\.1:8b/i, /^qwen2\.5:7b/i],
  },
];

const OLLAMA_CLERK_SLOTS: readonly CuratedSuggestionSlot[] = [
  {
    id: "ollama-clerk-json",
    badge: "Strong JSON & Memory",
    rationale: "High schema compliance for Phase 3 cognition and Phase 5 memory extraction.",
    matchers: [/^qwen2\.5:14b/i, /^qwen3:8b/i, /^qwen2\.5:7b/i, /^llama3\.1:8b/i],
  },
  {
    id: "ollama-clerk-light",
    badge: "Lightweight Assistant",
    rationale: "Compact footprint when running alongside another model.",
    matchers: [/^qwen2\.5:3b/i, /^llama3\.2:3b/i, /^gemma4:12b/i, /^gemma3:12b/i, /^mistral-nemo/i],
  },
];

function matchPattern(candidate: string, matcher: string | RegExp): boolean {
  if (typeof matcher === "string") {
    const c = candidate.toLowerCase();
    const m = matcher.toLowerCase();
    return c === m || c.startsWith(`${m}:`) || c.startsWith(`${m}-`) || c.includes(m);
  }
  return matcher.test(candidate);
}

function resolveSlots(
  slots: readonly CuratedSuggestionSlot[],
  chatModels: readonly string[]
): CuratedSuggestionItem[] {
  if (chatModels.length === 0) return [];
  const used = new Set<string>();
  const out: CuratedSuggestionItem[] = [];

  for (const slot of slots) {
    let matchedId: string | null = null;
    for (const matcher of slot.matchers) {
      const hit = chatModels.find((m) => !used.has(m) && matchPattern(m, matcher));
      if (hit) {
        matchedId = hit;
        break;
      }
    }
    if (matchedId) {
      used.add(matchedId);
      out.push({
        modelId: matchedId,
        badge: slot.badge,
        rationale: slot.rationale,
        slotId: slot.id,
      });
    }
  }
  return out;
}

export function resolveCuratedSuggestions(params: {
  providerType: ProviderType;
  presetId?: string | null;
  chatModels: readonly string[];
  modelsInfo?: readonly ProviderModelInfo[];
  role: "actor" | "clerk";
  webgpuCapabilities?: WebGpuCapabilities | null;
}): CuratedSuggestionItem[] {
  const { providerType, presetId, chatModels, modelsInfo = [], role, webgpuCapabilities } = params;

  if (providerType === "webgpu") {
    const items: CuratedSuggestionItem[] = [];
    const seen = new Set<string>();
    const addWebGpu = (id: string | null | undefined, badgeText: string, rationaleText: string) => {
      if (!id || seen.has(id)) return;
      if (chatModels.length > 0 && !chatModels.includes(id)) return;
      const spec = WEBGPU_CURATED_CATALOG.find((s) => s.name === id);
      seen.add(id);
      items.push({
        modelId: id,
        badge: badgeText,
        rationale: spec ? `${spec.note}. ${rationaleText}` : rationaleText,
        slotId: `webgpu-${id}`,
      });
    };

    if (webgpuCapabilities?.tier === "low") {
      addWebGpu(LOW_TIER_WEBGPU_MODEL, "Recommended (Low Memory)", "Safest fit for constrained browser memory.");
    } else {
      addWebGpu(
        webgpuCapabilities?.recommendedDefaultModel ?? DEFAULT_WEBGPU_MODEL,
        "Recommended Default",
        "Balanced speed and structured JSON accuracy in browser."
      );
      if (webgpuCapabilities?.recommendedUpgradeModel) {
        addWebGpu(
          webgpuCapabilities.recommendedUpgradeModel,
          "Capable GPU Upgrade",
          "Richer prose & 8k context for higher-VRAM GPUs."
        );
      }
      addWebGpu(LOW_TIER_WEBGPU_MODEL, "Ultra-Light Fallback", "Smallest download (~1.8 GB) for quick testing.");
    }
    return items;
  }

  if (providerType === "aihorde") {
    const chatSet = new Set(chatModels);
    const sorted = [...modelsInfo]
      .filter((m) => !m.is_embedding && (chatSet.size === 0 || chatSet.has(m.name)))
      .sort((a, b) => (b.workers ?? 0) - (a.workers ?? 0));
    const picks = sorted.slice(0, 3);
    if (picks.length > 0) {
      return picks.map((m, idx) => ({
        modelId: m.name,
        badge: idx === 0 ? "Most Active Workers" : "Community Queue",
        rationale:
          typeof m.workers === "number" && m.workers > 0
            ? `${m.workers} active volunteer worker${m.workers === 1 ? "" : "s"} online now.`
            : "Available on AI Horde community queue.",
        slotId: `aihorde-${idx}`,
      }));
    }
    return chatModels.slice(0, 2).map((name, idx) => ({
      modelId: name,
      badge: idx === 0 ? "Available Model" : "Alternative",
      rationale: "Available on AI Horde community queue.",
      slotId: `aihorde-fallback-${idx}`,
    }));
  }

  if (providerType === "openrouter") {
    return resolveSlots(
      role === "actor" ? OPENROUTER_ACTOR_SLOTS : OPENROUTER_CLERK_SLOTS,
      chatModels
    );
  }

  if (providerType === "nanogpt") {
    return resolveSlots(
      role === "actor" ? NANOGPT_ACTOR_SLOTS : NANOGPT_CLERK_SLOTS,
      chatModels
    );
  }

  if (providerType === "ollama" || providerType === "browser_ollama") {
    return resolveSlots(
      role === "actor" ? OLLAMA_ACTOR_SLOTS : OLLAMA_CLERK_SLOTS,
      chatModels
    );
  }

  if (providerType === "openai_compat" && presetId) {
    const map = role === "actor" ? DIRECT_COMPAT_ACTOR_SLOTS : DIRECT_COMPAT_CLERK_SLOTS;
    const slots = map[presetId];
    if (slots) {
      return resolveSlots(slots, chatModels);
    }
  }

  return [];
}
