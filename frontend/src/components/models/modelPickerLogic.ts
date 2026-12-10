import { LLMProvider, ProviderModelInfo, ProviderProbeResponse } from "../../types";

export type ModelKind = "chat" | "embedding";

export interface RoleSelection {
  providerId: string | null;
  model: string;
}

export type PickerIssue =
  | { kind: "provider_missing"; providerId: string }
  | { kind: "provider_disabled"; providerId: string }
  | { kind: "provider_unusable"; providerId: string }
  | { kind: "provider_unreachable_cached"; providerId: string }
  | { kind: "model_not_in_provider"; model: string };

export type ModelSource = "live" | "cached" | "none";

/** Live probe results win when the provider is reachable; otherwise fall back to the cached catalog. */
export function modelsForProvider(
  provider: LLMProvider | undefined,
  live: ProviderProbeResponse | undefined
): { models: ProviderModelInfo[]; source: ModelSource } {
  if (!provider) return { models: [], source: "none" };
  if (live?.reachable) return { models: live.models, source: "live" };
  if (provider.cached_models.length > 0) return { models: provider.cached_models, source: "cached" };
  return { models: [], source: "none" };
}

export function filterByKind(
  models: ProviderModelInfo[],
  kind: ModelKind,
  showAll: boolean
): ProviderModelInfo[] {
  if (showAll) return models;
  return models.filter((m) => (kind === "embedding" ? m.is_embedding : !m.is_embedding));
}

/** Names with and without the implicit ":latest" tag are treated as the same model. */
export function sameModel(a: string, b: string): boolean {
  const norm = (n: string) => (n.includes(":") ? n : `${n}:latest`);
  return norm(a) === norm(b);
}

/**
 * A provider change keeps the model only if the new provider lists it, otherwise clears it so the
 * form is invalid until the user chooses one. A selection is never silently replaced.
 */
export function modelAfterProviderChange(currentModel: string, newProviderModels: ProviderModelInfo[]): string {
  const match = newProviderModels.find((m) => sameModel(m.name, currentModel));
  return match ? match.name : "";
}

/** Return model-level `supported_parameters` from live or cached catalog when advertised. */
export function resolveModelSupportedParameters(
  provider: LLMProvider | undefined,
  live: ProviderProbeResponse | undefined,
  model: string
): readonly string[] | null {
  if (!provider || !model.trim()) return null;
  const { models } = modelsForProvider(provider, live);
  const hit = models.find((m) => sameModel(m.name, model));
  return hit?.supported_parameters && hit.supported_parameters.length > 0
    ? hit.supported_parameters
    : null;
}

/** Return model-level `reasoning_supported_efforts` from live or cached catalog when advertised. */
export function resolveModelReasoningEfforts(
  provider: LLMProvider | undefined,
  live: ProviderProbeResponse | undefined,
  model: string
): readonly string[] | null {
  if (!provider || !model.trim()) return null;
  const { models } = modelsForProvider(provider, live);
  const hit = models.find((m) => sameModel(m.name, model));
  return hit?.reasoning_supported_efforts && hit.reasoning_supported_efforts.length > 0
    ? hit.reasoning_supported_efforts
    : null;
}

export function pickerIssues(
  value: RoleSelection,
  provider: LLMProvider | undefined,
  models: ProviderModelInfo[],
  source: ModelSource,
  providerReachable: boolean | undefined
): PickerIssue[] {
  const issues: PickerIssue[] = [];
  if (!value.providerId) return issues;
  if (!provider) {
    issues.push({ kind: "provider_missing", providerId: value.providerId });
    return issues;
  }
  if (!provider.is_enabled) issues.push({ kind: "provider_disabled", providerId: provider.id });
  else if (!provider.usable) issues.push({ kind: "provider_unusable", providerId: provider.id });
  if (source === "cached" && providerReachable === false) {
    issues.push({ kind: "provider_unreachable_cached", providerId: provider.id });
  }
  if (value.model && models.length > 0 && !models.some((m) => sameModel(m.name, value.model))) {
    issues.push({ kind: "model_not_in_provider", model: value.model });
  }
  return issues;
}

export function describeIssue(issue: PickerIssue): string {
  switch (issue.kind) {
    case "provider_missing":
      return "The saved provider no longer exists. Choose another provider.";
    case "provider_disabled":
      return "This provider is disabled.";
    case "provider_unusable":
      return "This provider is currently not usable.";
    case "provider_unreachable_cached":
      return "Provider unreachable; showing the last known model list.";
    case "model_not_in_provider":
      return `Model "${issue.model}" was not found on this provider.`;
  }
}

/**
 * Ranks models for AI Horde using Option A capacity scoring:
 * (workers * 1000) - queued.
 */
export function rankHordeModels(models: ProviderModelInfo[]): ProviderModelInfo[] {
  return [...models].sort((a, b) => {
    const scoreA = (a.workers ?? 0) * 1000 - (a.queued ?? 0);
    const scoreB = (b.workers ?? 0) * 1000 - (b.queued ?? 0);
    return scoreB - scoreA;
  });
}

/**
 * Filter AI Horde suggestions:
 * If query is empty, return top 5 pre-ranked models.
 * If query is typed, filter by relaxed substring match and return top 5.
 */
export function filterHordeSuggestions(
  models: ProviderModelInfo[],
  query: string,
  limit: number = 5
): ProviderModelInfo[] {
  const ranked = rankHordeModels(models);
  const q = query.trim().toLowerCase();
  if (!q) {
    return ranked.slice(0, limit);
  }
  return ranked
    .filter((m) => m.name.toLowerCase().includes(q) || m.family.toLowerCase().includes(q))
    .slice(0, limit);
}
