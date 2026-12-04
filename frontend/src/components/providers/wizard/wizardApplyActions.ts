import type React from "react";
import { api } from "../../../api";
import {
  deleteProviderCredential,
  setProviderCredential,
} from "../../../local/credentialVault";
import { isClaudeModelId } from "../../../local/remoteProviderDriver";
import {
  DEFAULT_WEBGPU_CONTEXT_SIZE,
  DEFAULT_WEBGPU_MODEL,
  getWebGpuModelSpec,
} from "../../../local/webgpuCatalog";
import type { LocalRelayContextValue } from "../../../providers/LocalRelayContext";
import type {
  AppSettings,
  LLMProvider,
  ProfileModelSettingsResponse,
  PromptCacheTtl,
  ProviderModelInfo,
  ProviderType,
  SettingsUpdateResponse,
} from "../../../types";
import {
  DEFAULT_ACTOR_CONTEXT_SIZE,
  DEFAULT_CLERK_CONTEXT_SIZE,
} from "../../models/modelLimits";
import type { ProvidersStore } from "../ProvidersContext";
import { pickSuggestedProviderColor } from "../providerFormHelpers";
import { extractErrorMessage } from "./wizardConnectionActions";
import {
  buildAdminSettingsPatch,
  buildProfilePayloadPatch,
  computeRecommendedDispatchMode,
  isLocalContextProvider,
  normalizeUrlForMatch,
  pickUniqueProviderName,
  type WizardApplyPlan,
} from "./wizardPresets";
import type {
  AssistantMode,
  BudgetProfile,
  WizardConnectionSnapshot,
  WizardDispatchMode,
  WizardScope,
  WizardStepId,
} from "./wizardTypes";

export interface WizardReviewSummary {
  activeActorSource: WizardConnectionSnapshot | null;
  activeClerkSource: WizardConnectionSnapshot | null;
  actorType: ProviderType;
  clerkType: ProviderType;
  recommendedDispatch: WizardDispatchMode;
  budgetProfile: BudgetProfile;
  routingEnabled: boolean;
  actorContextCapLabel: string | null;
}

export function computeWizardReviewSummary(params: {
  scope: WizardScope;
  zeroInstall: boolean;
  assistantMode: AssistantMode;
  actorModel: string;
  effectiveWebGpuSnapshot: WizardConnectionSnapshot | null;
  effectiveCloudSnapshot: WizardConnectionSnapshot | null;
  effectiveLocalSnapshot: WizardConnectionSnapshot | null;
  selectedHealthyOllama: LLMProvider | null;
  healthyOllamaModels: string[];
  healthyOllamaModelsInfo: ProviderModelInfo[];
  appSettings: AppSettings | null;
  profileSettings: ProfileModelSettingsResponse | null;
}): WizardReviewSummary {
  const {
    scope,
    zeroInstall,
    assistantMode,
    actorModel,
    effectiveWebGpuSnapshot,
    effectiveCloudSnapshot,
    effectiveLocalSnapshot,
    selectedHealthyOllama,
    healthyOllamaModels,
    healthyOllamaModelsInfo,
    appSettings,
    profileSettings,
  } = params;

  const activeActorSource =
    effectiveWebGpuSnapshot ?? effectiveCloudSnapshot ?? effectiveLocalSnapshot;
  const activeClerkSource: WizardConnectionSnapshot | null = (() => {
    if (assistantMode === "mirror") return activeActorSource;
    if (assistantMode === "hybrid_local") {
      if (effectiveLocalSnapshot) return effectiveLocalSnapshot;
      if (selectedHealthyOllama) {
        return {
          providerId: selectedHealthyOllama.id,
          providerName: selectedHealthyOllama.name,
          providerType: selectedHealthyOllama.type,
          presetId: "ollama",
          baseUrl: selectedHealthyOllama.base_url ?? "http://localhost:11434",
          chatModels: healthyOllamaModels,
          modelsInfo: healthyOllamaModelsInfo,
          protocol: "ollama_native",
          reusedExisting: true,
          isLocal: true,
        };
      }
    }
    return activeActorSource;
  })();

  const actorType: ProviderType = activeActorSource?.providerType ?? "webgpu";
  const clerkType: ProviderType = activeClerkSource?.providerType ?? actorType;
  const recommendedDispatch = computeRecommendedDispatchMode({
    actorProviderType: actorType,
    actorIsLocal: Boolean(activeActorSource?.isLocal),
    clerkProviderType: clerkType,
    clerkIsLocal: Boolean(activeClerkSource?.isLocal),
    clerkMirrorsActor: assistantMode === "mirror",
  });

  const budgetProfile: BudgetProfile = zeroInstall
    ? "webgpu"
    : effectiveCloudSnapshot && !effectiveLocalSnapshot && assistantMode !== "hybrid_local"
      ? "cloud"
      : "local";

  const routingEnabled = Boolean(
    scope === "system"
      ? appSettings?.model_routing?.enabled
      : profileSettings?.effective_model_routing?.enabled
  );

  const actorContextCapLabel = (() => {
    if (actorType === "webgpu") {
      const spec = getWebGpuModelSpec(actorModel);
      return spec ? `${Math.round(spec.maxContextTokens / 1024)}k ctx cap` : "4k ctx cap";
    }
    if (actorType === "ollama" || actorType === "browser_ollama") {
      return `${Math.round(DEFAULT_ACTOR_CONTEXT_SIZE / 1024)}k ctx`;
    }
    return null;
  })();

  return {
    activeActorSource,
    activeClerkSource,
    actorType,
    clerkType,
    recommendedDispatch,
    budgetProfile,
    routingEnabled,
    actorContextCapLabel,
  };
}

export async function ensurePersistedWizardProvider(params: {
  kind: "local" | "cloud" | "webgpu";
  snap: WizardConnectionSnapshot;
  options?: { token?: string; storeInBrowser?: boolean; applyPromptCache?: boolean };
  promptCacheTtl: PromptCacheTtl;
  scope: WizardScope;
  store: ProvidersStore;
  relay: LocalRelayContextValue | null;
  createdProviderIdsRef: React.MutableRefObject<Record<string, string>>;
}): Promise<string> {
  const {
    kind,
    snap,
    options,
    promptCacheTtl,
    scope,
    store,
    relay,
    createdProviderIdsRef,
  } = params;
  const useBrowserVault =
    Boolean(options?.storeInBrowser) &&
    snap.providerType !== "webgpu" &&
    snap.providerType !== "browser_ollama";
  const isBrowserExecuted =
    snap.providerType === "webgpu" ||
    snap.providerType === "browser_ollama" ||
    useBrowserVault;
  const supportsPromptCache =
    snap.providerType === "openrouter" || snap.providerType === "openai_compat";
  const shouldApplyPromptCache = Boolean(options?.applyPromptCache) && supportsPromptCache;

  if (snap.reusedExisting && snap.providerId) {
    const existing = store.byId(snap.providerId);
    if (existing) {
      const baseUrlChanged =
        snap.providerType !== "webgpu" &&
        Boolean(snap.baseUrl.trim()) &&
        normalizeUrlForMatch(snap.baseUrl) !== normalizeUrlForMatch(existing.base_url);
      const desiredStorage = useBrowserVault ? "browser" : "server";
      const storageChanged =
        existing.scope === "user" && existing.credential_storage !== desiredStorage;
      const promptCacheTtlChanged =
        shouldApplyPromptCache && (existing.prompt_cache_ttl ?? "off") !== promptCacheTtl;
      const trimmedToken = options?.token?.trim() || "";

      if (useBrowserVault) {
        if (storageChanged || baseUrlChanged || promptCacheTtlChanged) {
          await store.update(existing.id, {
            expected_version: existing.version,
            base_url: baseUrlChanged ? snap.baseUrl : undefined,
            credential_storage: storageChanged ? "browser" : undefined,
            clear_bearer_token:
              storageChanged && existing.has_bearer_token ? true : undefined,
            prompt_cache_ttl: promptCacheTtlChanged ? promptCacheTtl : undefined,
          });
        }
        if (trimmedToken) {
          relay?.ensureConnected();
          setProviderCredential(relay?.currentUserId, existing.id, trimmedToken);
          void relay?.refreshProviders();
        }
        await api.reportClientProbe(existing.id, {
          reachable: true,
          protocol: snap.protocol,
          models: snap.modelsInfo,
          error_code: null,
          error: null,
        });
        await store.probe(existing.id, { force: true });
      } else {
        if (
          storageChanged ||
          baseUrlChanged ||
          promptCacheTtlChanged ||
          (kind === "cloud" && trimmedToken)
        ) {
          await store.update(existing.id, {
            expected_version: existing.version,
            base_url: baseUrlChanged ? snap.baseUrl : undefined,
            bearer_token: kind === "cloud" && trimmedToken ? trimmedToken : undefined,
            credential_storage: storageChanged ? "server" : undefined,
            prompt_cache_ttl: promptCacheTtlChanged ? promptCacheTtl : undefined,
          });
        }
        if (storageChanged && existing.credential_storage === "browser") {
          deleteProviderCredential(relay?.currentUserId, existing.id);
          void relay?.refreshProviders();
        }
        if (snap.providerType === "browser_ollama" || snap.providerType === "webgpu") {
          await api.reportClientProbe(existing.id, {
            reachable: true,
            protocol: snap.protocol,
            models: snap.modelsInfo,
            error_code: null,
            error: null,
          });
        }
        await store.probe(existing.id, { force: true });
      }
    }
    return snap.providerId;
  }

  const fingerprint = `${kind}|${snap.providerType}|${normalizeUrlForMatch(snap.baseUrl)}|${useBrowserVault ? "browser" : "server"}`;
  const cachedCreatedId = createdProviderIdsRef.current[fingerprint];
  const cachedExisting = cachedCreatedId ? store.byId(cachedCreatedId) : undefined;
  if (cachedCreatedId && cachedExisting) {
    if (
      shouldApplyPromptCache &&
      (cachedExisting.prompt_cache_ttl ?? "off") !== promptCacheTtl
    ) {
      await store.update(cachedExisting.id, {
        expected_version: cachedExisting.version,
        prompt_cache_ttl: promptCacheTtl,
      });
    }
    return cachedCreatedId;
  }

  const rawBaseName = snap.providerType === "aihorde" ? "AI Horde" : snap.providerName;
  const uniqueName = pickUniqueProviderName(rawBaseName, store.providers, scope);
  const created = await store.create(
    {
      name: uniqueName,
      type: snap.providerType,
      scope,
      color: pickSuggestedProviderColor(store.providers),
      is_enabled: true,
      credential_storage: useBrowserVault ? "browser" : "server",
      settings: {
        base_url: snap.baseUrl,
        bearer_token:
          snap.providerType === "webgpu" ||
          snap.providerType === "browser_ollama" ||
          useBrowserVault
            ? null
            : options?.token?.trim() || null,
        prompt_cache_ttl: shouldApplyPromptCache ? promptCacheTtl : "off",
      },
    },
    { skipAutoProbe: true }
  );
  createdProviderIdsRef.current[fingerprint] = created.id;

  if (useBrowserVault && options?.token?.trim()) {
    relay?.ensureConnected();
    setProviderCredential(relay?.currentUserId, created.id, options.token.trim());
    void relay?.refreshProviders();
  }

  if (isBrowserExecuted) {
    await api.reportClientProbe(created.id, {
      reachable: true,
      protocol: snap.protocol,
      models: snap.modelsInfo,
      error_code: null,
      error: null,
    });
  }
  await store.probe(created.id, { force: true });

  return created.id;
}

export async function applyWizardConfiguration(params: {
  summary: WizardReviewSummary;
  scope: WizardScope;
  zeroInstall: boolean;
  actorModel: string;
  clerkModel: string;
  assistantMode: AssistantMode;
  clerkRunOnCpu: boolean;
  applyBudgets: boolean;
  pauseRouting: boolean;
  promptCacheTtl: PromptCacheTtl;
  cloudToken: string;
  effectiveCloudStoreInBrowser: boolean;
  effectiveCloudSnapshot: WizardConnectionSnapshot | null;
  effectiveLocalSnapshot: WizardConnectionSnapshot | null;
  matchingExistingCloud: LLMProvider | null;
  appSettings: AppSettings | null;
  profileSettings: ProfileModelSettingsResponse | null;
  store: ProvidersStore;
  relay: LocalRelayContextValue | null;
  createdProviderIdsRef: React.MutableRefObject<Record<string, string>>;
  onAdminApplied?: (updated: SettingsUpdateResponse) => void;
  onProfileApplied?: (updated: ProfileModelSettingsResponse) => void;
  setApplying: (val: boolean) => void;
  setApplyError: (val: string | null) => void;
  setStep: (step: WizardStepId) => void;
}): Promise<void> {
  const {
    summary,
    scope,
    zeroInstall,
    actorModel,
    clerkModel,
    assistantMode,
    clerkRunOnCpu,
    applyBudgets,
    pauseRouting,
    promptCacheTtl,
    cloudToken,
    effectiveCloudStoreInBrowser,
    effectiveCloudSnapshot,
    effectiveLocalSnapshot,
    matchingExistingCloud,
    appSettings,
    profileSettings,
    store,
    relay,
    createdProviderIdsRef,
    onAdminApplied,
    onProfileApplied,
    setApplying,
    setApplyError,
    setStep,
  } = params;
  const {
    activeActorSource,
    activeClerkSource,
    actorType,
    clerkType,
    recommendedDispatch,
    budgetProfile,
  } = summary;
  if (!activeActorSource || !activeClerkSource) return;

  setApplying(true);
  setApplyError(null);
  try {
    const applyActorPromptCache =
      (actorType === "openrouter" || actorType === "openai_compat") &&
      isClaudeModelId(actorModel);
    let actorProviderId: string;
    if (zeroInstall) {
      actorProviderId = await ensurePersistedWizardProvider({
        kind: "webgpu",
        snap: activeActorSource,
        promptCacheTtl,
        scope,
        store,
        relay,
        createdProviderIdsRef,
      });
    } else if (effectiveCloudSnapshot && activeActorSource === effectiveCloudSnapshot) {
      const cloudStoreInBrowserForApply =
        effectiveCloudSnapshot.reusedExisting &&
        matchingExistingCloud?.id === effectiveCloudSnapshot.providerId
          ? matchingExistingCloud.credential_storage === "browser"
          : effectiveCloudStoreInBrowser;
      actorProviderId = await ensurePersistedWizardProvider({
        kind: "cloud",
        snap: effectiveCloudSnapshot,
        options: {
          token: cloudToken,
          storeInBrowser: cloudStoreInBrowserForApply,
          applyPromptCache: applyActorPromptCache,
        },
        promptCacheTtl,
        scope,
        store,
        relay,
        createdProviderIdsRef,
      });
    } else {
      actorProviderId = await ensurePersistedWizardProvider({
        kind: "local",
        snap: activeActorSource,
        options: {
          applyPromptCache: applyActorPromptCache,
        },
        promptCacheTtl,
        scope,
        store,
        relay,
        createdProviderIdsRef,
      });
    }

    let clerkProviderId = actorProviderId;
    if (assistantMode !== "mirror") {
      if (activeClerkSource === effectiveLocalSnapshot && effectiveLocalSnapshot) {
        clerkProviderId = await ensurePersistedWizardProvider({
          kind: "local",
          snap: effectiveLocalSnapshot,
          promptCacheTtl,
          scope,
          store,
          relay,
          createdProviderIdsRef,
        });
      } else if (activeClerkSource.providerId) {
        clerkProviderId = activeClerkSource.providerId;
      }
    }

    const actorWgSpec = actorType === "webgpu" ? getWebGpuModelSpec(actorModel) : undefined;
    const actorContextSize =
      actorType === "webgpu"
        ? actorWgSpec?.maxContextTokens ?? DEFAULT_WEBGPU_CONTEXT_SIZE
        : isLocalContextProvider(actorType)
          ? DEFAULT_ACTOR_CONTEXT_SIZE
          : null;
    const clerkContextSize =
      clerkType === "webgpu"
        ? actorContextSize
        : isLocalContextProvider(clerkType)
          ? DEFAULT_CLERK_CONTEXT_SIZE
          : null;

    const plan: WizardApplyPlan = {
      actorProviderId,
      actorProviderType: actorType,
      actorModel,
      actorContextSize,
      clerkProviderId,
      clerkProviderType: clerkType,
      clerkModel: assistantMode === "mirror" ? actorModel : clerkModel,
      clerkContextSize,
      clerkMirrorsActor: assistantMode === "mirror",
      clerkRunOnCpu:
        assistantMode !== "mirror" &&
        (clerkType === "ollama" || clerkType === "browser_ollama") &&
        clerkRunOnCpu,
      dispatchMode: recommendedDispatch,
      budgetProfile,
      applyBudgets,
      pauseRouting,
    };

    if (scope === "system") {
      const baseSettings = appSettings ?? (await api.getSettings());
      const nextSettings = buildAdminSettingsPatch(baseSettings, plan);
      const saved = await api.updateSettings(nextSettings);
      onAdminApplied?.(saved);
    } else {
      const baseProfile = profileSettings ?? (await api.getProfileModels());
      const payload = buildProfilePayloadPatch(baseProfile, plan);
      const saved = await api.updateProfileModels(payload);
      onProfileApplied?.(saved);
    }

    await store.refresh();
    setStep("done");
  } catch (err: unknown) {
    const message = extractErrorMessage(err);
    setApplyError(message || "Failed to apply wizard configuration.");
  } finally {
    setApplying(false);
  }
}

export async function preloadWebGpuWizardModel(params: {
  relay: LocalRelayContextValue | null;
  actorModel: string;
  setPreloadingWebGpu: (val: boolean) => void;
  setPreloadError: (val: string | null) => void;
}): Promise<void> {
  const { relay, actorModel, setPreloadingWebGpu, setPreloadError } = params;
  if (!relay || !actorModel) return;
  setPreloadingWebGpu(true);
  setPreloadError(null);
  try {
    const spec = getWebGpuModelSpec(actorModel);
    await relay.preloadWebGpu(
      actorModel || DEFAULT_WEBGPU_MODEL,
      spec?.maxContextTokens ?? DEFAULT_WEBGPU_CONTEXT_SIZE
    );
  } catch (err: unknown) {
    const message = extractErrorMessage(err);
    setPreloadError(message || "Failed to pre-download WebGPU model.");
  } finally {
    setPreloadingWebGpu(false);
  }
}
