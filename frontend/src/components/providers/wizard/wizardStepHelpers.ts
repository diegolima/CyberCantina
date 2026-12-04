import type { WebGpuCapabilities } from "../../../local/types";
import { checkWebGpuAdapter } from "../../../local/webgpuCapabilities";
import { getWebGpuModelInfos } from "../../../local/webgpuCatalog";
import type {
  AppSettings,
  LLMProvider,
  ProfileModelSettingsResponse,
  PromptCacheTtl,
  ProviderModelInfo,
  ProviderType,
} from "../../../types";
import type { ProvidersStore } from "../ProvidersContext";
import { resolveCuratedSuggestions } from "./curatedModelSuggestions";
import {
  areMemoryBudgetsCustomized,
  detectMatchingExistingProvider,
} from "./wizardPresets";
import type {
  AssistantMode,
  ExistingProviderHealth,
  ProbeBannerState,
  WizardConnectionSnapshot,
  WizardScope,
  WizardStepId,
  WizardStepMeta,
} from "./wizardTypes";

export function computeInitialBudgetsCustomized(
  scope: WizardScope,
  appSettings: AppSettings | null,
  profileSettings: ProfileModelSettingsResponse | null
): boolean {
  if (scope === "system" && appSettings) {
    return areMemoryBudgetsCustomized({
      workingMemoryTurns: appSettings.memory_config.working_memory_turns,
      episodicChunkSize: appSettings.memory_config.episodic_chunk_size,
      recallBudgetProseTokens: appSettings.memory_config.recall_budget_prose_tokens,
      actorMaxTokens: appSettings.actor_profile.max_tokens,
    });
  }
  if (scope === "user" && profileSettings) {
    return areMemoryBudgetsCustomized({
      workingMemoryTurns: profileSettings.effective_working_memory_turns,
      episodicChunkSize: 6,
      recallBudgetProseTokens: profileSettings.effective_recall_budget_prose_tokens,
      actorMaxTokens: profileSettings.effective_actor_profile.max_tokens,
    });
  }
  return false;
}

export function resolveAutoModelUpdatesForModelsStep(params: {
  effectiveCloudSnapshot: WizardConnectionSnapshot | null;
  zeroInstall: boolean;
  effectiveLocalSnapshot: WizardConnectionSnapshot | null;
  actorModel: string;
  assistantMode: AssistantMode;
  clerkModel: string;
  healthyOllamaModels: string[];
  healthyOllamaModelsInfo: ProviderModelInfo[];
  selectedHealthyOllamaType: ProviderType | undefined;
}): { nextActorModel?: string; nextClerkModel?: string } {
  const {
    effectiveCloudSnapshot,
    zeroInstall,
    effectiveLocalSnapshot,
    actorModel,
    assistantMode,
    clerkModel,
    healthyOllamaModels,
    healthyOllamaModelsInfo,
    selectedHealthyOllamaType,
  } = params;
  let nextActorModel: string | undefined;
  let nextClerkModel: string | undefined;

  if (
    !effectiveCloudSnapshot &&
    !zeroInstall &&
    effectiveLocalSnapshot &&
    effectiveLocalSnapshot.chatModels.length > 0
  ) {
    if (!actorModel) {
      const sugs = resolveCuratedSuggestions({
        providerType: effectiveLocalSnapshot.providerType,
        presetId: effectiveLocalSnapshot.presetId,
        chatModels: effectiveLocalSnapshot.chatModels,
        modelsInfo: effectiveLocalSnapshot.modelsInfo,
        role: "actor",
      });
      const picked = sugs[0]?.modelId ?? effectiveLocalSnapshot.chatModels[0];
      nextActorModel = picked;
      if (assistantMode === "mirror") {
        nextClerkModel = picked;
      }
    }
    if (assistantMode === "same_provider" && !clerkModel) {
      const clerkSugs = resolveCuratedSuggestions({
        providerType: effectiveLocalSnapshot.providerType,
        presetId: effectiveLocalSnapshot.presetId,
        chatModels: effectiveLocalSnapshot.chatModels,
        modelsInfo: effectiveLocalSnapshot.modelsInfo,
        role: "clerk",
      });
      nextClerkModel = clerkSugs[0]?.modelId ?? effectiveLocalSnapshot.chatModels[0];
    }
  }

  if (assistantMode === "hybrid_local" && !clerkModel && !nextClerkModel) {
    const targetModels = effectiveLocalSnapshot
      ? effectiveLocalSnapshot.chatModels
      : healthyOllamaModels;
    const targetInfo = effectiveLocalSnapshot
      ? effectiveLocalSnapshot.modelsInfo
      : healthyOllamaModelsInfo;
    const targetType: ProviderType =
      effectiveLocalSnapshot?.providerType ?? selectedHealthyOllamaType ?? "ollama";
    if (targetModels.length > 0) {
      const sugs = resolveCuratedSuggestions({
        providerType: targetType,
        presetId: effectiveLocalSnapshot?.presetId ?? "ollama",
        chatModels: targetModels,
        modelsInfo: targetInfo,
        role: "clerk",
      });
      nextClerkModel = sugs[0]?.modelId ?? targetModels[0];
    }
  }

  return { nextActorModel, nextClerkModel };
}

export function resolveClerkModelForAssistantMode(params: {
  nextMode: AssistantMode;
  actorModel: string;
  effectiveLocalSnapshot: WizardConnectionSnapshot | null;
  effectiveCloudSnapshot: WizardConnectionSnapshot | null;
  healthyOllamaModels: string[];
  healthyOllamaModelsInfo: ProviderModelInfo[];
  selectedHealthyOllamaType: ProviderType | undefined;
}): string | null {
  const {
    nextMode,
    actorModel,
    effectiveLocalSnapshot,
    effectiveCloudSnapshot,
    healthyOllamaModels,
    healthyOllamaModelsInfo,
    selectedHealthyOllamaType,
  } = params;
  if (nextMode === "mirror") return actorModel;
  if (nextMode === "hybrid_local") {
    const targetModels = effectiveLocalSnapshot
      ? effectiveLocalSnapshot.chatModels
      : healthyOllamaModels;
    const targetInfo = effectiveLocalSnapshot
      ? effectiveLocalSnapshot.modelsInfo
      : healthyOllamaModelsInfo;
    const targetType: ProviderType =
      effectiveLocalSnapshot?.providerType ?? selectedHealthyOllamaType ?? "ollama";
    const sugs = resolveCuratedSuggestions({
      providerType: targetType,
      presetId: effectiveLocalSnapshot?.presetId ?? "ollama",
      chatModels: targetModels,
      modelsInfo: targetInfo,
      role: "clerk",
    });
    return sugs[0]?.modelId ?? targetModels[0] ?? "";
  }
  const actorSource = effectiveCloudSnapshot ?? effectiveLocalSnapshot;
  if (actorSource) {
    const sugs = resolveCuratedSuggestions({
      providerType: actorSource.providerType,
      presetId: actorSource.presetId,
      chatModels: actorSource.chatModels,
      modelsInfo: actorSource.modelsInfo,
      role: "clerk",
    });
    return sugs[0]?.modelId ?? actorSource.chatModels[0] ?? actorModel;
  }
  return null;
}

export function computeCanAdvanceWizardStep(params: {
  step: WizardStepId;
  zeroInstall: boolean;
  probingWebGpu: boolean;
  webgpuCapabilities: WebGpuCapabilities | null;
  localSelected: boolean;
  cloudSelected: boolean;
  testingLocal: boolean;
  recheckingExistingLocal: boolean;
  localInputBlocked: boolean;
  reuseLocal: boolean;
  matchingExistingLocal: LLMProvider | null;
  localExistingHealth: ExistingProviderHealth | null;
  localUrl: string;
  testingCloud: boolean;
  recheckingExistingCloud: boolean;
  reuseCloud: boolean;
  matchingExistingCloud: LLMProvider | null;
  cloudExistingHealth: ExistingProviderHealth | null;
  cloudKeyRequired: boolean;
  cloudToken: string;
  cloudUrl: string;
  actorModel: string;
  assistantMode: AssistantMode;
  clerkModel: string;
}): boolean {
  const {
    step,
    zeroInstall,
    probingWebGpu,
    webgpuCapabilities,
    localSelected,
    cloudSelected,
    testingLocal,
    recheckingExistingLocal,
    localInputBlocked,
    reuseLocal,
    matchingExistingLocal,
    localExistingHealth,
    localUrl,
    testingCloud,
    recheckingExistingCloud,
    reuseCloud,
    matchingExistingCloud,
    cloudExistingHealth,
    cloudKeyRequired,
    cloudToken,
    cloudUrl,
    actorModel,
    assistantMode,
    clerkModel,
  } = params;
  if (step === "hosting") {
    if (zeroInstall) {
      return !probingWebGpu && Boolean(webgpuCapabilities?.supported);
    }
    return localSelected || cloudSelected;
  }
  if (step === "connect_local") {
    if (testingLocal || recheckingExistingLocal || localInputBlocked) {
      return false;
    }
    if (reuseLocal && matchingExistingLocal) {
      return localExistingHealth?.state === "healthy";
    }
    return Boolean(localUrl.trim());
  }
  if (step === "connect_cloud") {
    if (testingCloud || recheckingExistingCloud) {
      return false;
    }
    if (reuseCloud && matchingExistingCloud) {
      return cloudExistingHealth?.state === "healthy";
    }
    const missingKey = cloudKeyRequired && !cloudToken.trim();
    return Boolean(cloudUrl.trim()) && !missingKey;
  }
  if (step === "models") {
    if (!actorModel.trim()) return false;
    if (assistantMode !== "mirror" && !clerkModel.trim()) return false;
    return true;
  }
  return true;
}

export async function advanceWizardStep(params: {
  step: WizardStepId;
  steps: WizardStepMeta[];
  scope: WizardScope;
  zeroInstall: boolean;
  webgpuCapabilities: WebGpuCapabilities | null;
  store: ProvidersStore;
  reuseLocal: boolean;
  matchingExistingLocal: LLMProvider | null;
  resolvedReusedLocalSnapshot: WizardConnectionSnapshot | null;
  cloudSelected: boolean;
  localSelected: boolean;
  localSkipped: boolean;
  localProbe: ProbeBannerState | null;
  localSnapshot: WizardConnectionSnapshot | null;
  effectiveLocalSnapshot: WizardConnectionSnapshot | null;
  effectiveCloudSnapshot: WizardConnectionSnapshot | null;
  effectiveWebGpuSnapshot: WizardConnectionSnapshot | null;
  reuseCloud: boolean;
  matchingExistingCloud: LLMProvider | null;
  resolvedReusedCloudSnapshot: WizardConnectionSnapshot | null;
  cloudProbe: ProbeBannerState | null;
  cloudSnapshot: WizardConnectionSnapshot | null;
  localTestReqIdRef: React.MutableRefObject<number>;
  cloudTestReqIdRef: React.MutableRefObject<number>;
  setApplyError: (err: string | null) => void;
  setWebgpuCapabilities: (caps: WebGpuCapabilities | null) => void;
  setWebgpuSnapshot: (snap: WizardConnectionSnapshot | null) => void;
  setLocalSnapshot: (snap: WizardConnectionSnapshot | null) => void;
  setCloudSnapshot: (snap: WizardConnectionSnapshot | null) => void;
  setPromptCacheTtl: (ttl: PromptCacheTtl) => void;
  setStep: (step: WizardStepId) => void;
  handleTestLocal: () => Promise<WizardConnectionSnapshot | null>;
  handleTestCloud: () => Promise<WizardConnectionSnapshot | null>;
  initializeModelsForSelection: (sel: {
    activeWebGpuSnap: WizardConnectionSnapshot | null;
    activeLocalSnap: WizardConnectionSnapshot | null;
    activeCloudSnap: WizardConnectionSnapshot | null;
  }) => void;
}): Promise<void> {
  const {
    step,
    steps,
    scope,
    zeroInstall,
    webgpuCapabilities,
    store,
    reuseLocal,
    matchingExistingLocal,
    resolvedReusedLocalSnapshot,
    cloudSelected,
    localSelected,
    localSkipped,
    localProbe,
    localSnapshot,
    effectiveLocalSnapshot,
    effectiveCloudSnapshot,
    effectiveWebGpuSnapshot,
    reuseCloud,
    matchingExistingCloud,
    resolvedReusedCloudSnapshot,
    cloudProbe,
    cloudSnapshot,
    localTestReqIdRef,
    cloudTestReqIdRef,
    setApplyError,
    setWebgpuCapabilities,
    setWebgpuSnapshot,
    setLocalSnapshot,
    setCloudSnapshot,
    setPromptCacheTtl,
    setStep,
    handleTestLocal,
    handleTestCloud,
    initializeModelsForSelection,
  } = params;

  setApplyError(null);
  if (step === "hosting" && zeroInstall && webgpuCapabilities?.supported) {
    const check = await checkWebGpuAdapter();
    setWebgpuCapabilities(check.capabilities);
    if (!check.supported) {
      setApplyError(check.reason || "WebGPU is unavailable on this browser.");
      return;
    }
    const infos = getWebGpuModelInfos();
    const chatModels = infos.map((m) => m.name);
    const existingWg = detectMatchingExistingProvider(store.providers, scope, "webgpu");
    const snap: WizardConnectionSnapshot = {
      providerId: existingWg?.id ?? null,
      providerName: existingWg?.name ?? "WebGPU",
      providerType: "webgpu",
      presetId: "webgpu",
      baseUrl: "webgpu://browser",
      chatModels,
      modelsInfo: infos,
      protocol: "openai_compat",
      reusedExisting: Boolean(existingWg),
      isLocal: true,
    };
    setWebgpuSnapshot(snap);
    initializeModelsForSelection({
      activeWebGpuSnap: snap,
      activeLocalSnap: null,
      activeCloudSnap: null,
    });
    setStep("models");
    return;
  }

  let nextLocalSnap = effectiveLocalSnapshot;
  let nextCloudSnap = effectiveCloudSnapshot;

  if (step === "connect_local") {
    if (reuseLocal && matchingExistingLocal) {
      if (!resolvedReusedLocalSnapshot) return;
      nextLocalSnap = resolvedReusedLocalSnapshot;
      setLocalSnapshot(resolvedReusedLocalSnapshot);
      if (
        (!cloudSelected || !effectiveCloudSnapshot) &&
        resolvedReusedLocalSnapshot.providerType === "openai_compat"
      ) {
        setPromptCacheTtl(matchingExistingLocal.prompt_cache_ttl ?? "off");
      }
    } else {
      let verified = localProbe?.reachable ? localSnapshot : null;
      if (!verified) {
        const expectedReqId = localTestReqIdRef.current + 1;
        verified = await handleTestLocal();
        if (!verified || localTestReqIdRef.current !== expectedReqId) return;
      }
      nextLocalSnap = localSelected && !localSkipped ? verified : null;
    }
  }

  if (step === "connect_cloud") {
    if (reuseCloud && matchingExistingCloud) {
      if (!resolvedReusedCloudSnapshot) return;
      nextCloudSnap = resolvedReusedCloudSnapshot;
      setCloudSnapshot(resolvedReusedCloudSnapshot);
      setPromptCacheTtl(matchingExistingCloud.prompt_cache_ttl ?? "off");
    } else {
      let verified = cloudProbe?.reachable ? cloudSnapshot : null;
      if (!verified) {
        const expectedReqId = cloudTestReqIdRef.current + 1;
        verified = await handleTestCloud();
        if (!verified || cloudTestReqIdRef.current !== expectedReqId) return;
      }
      nextCloudSnap = cloudSelected ? verified : null;
    }
  }

  const idx = steps.findIndex((s) => s.id === step);
  if (idx < 0 || idx + 1 >= steps.length) return;
  const nextStep = steps[idx + 1].id;
  if (nextStep === "models") {
    initializeModelsForSelection({
      activeWebGpuSnap: effectiveWebGpuSnapshot,
      activeLocalSnap: nextLocalSnap,
      activeCloudSnap: nextCloudSnap,
    });
  }
  setStep(nextStep);
}

export function resolveHealthyOllamaSelection(params: {
  nextId: string;
  healthyOllamaProviders: LLMProvider[];
  status: ProvidersStore["status"];
  clerkModel: string;
}): string | null {
  const { nextId, healthyOllamaProviders, status, clerkModel } = params;
  const prov = healthyOllamaProviders.find((p) => p.id === nextId);
  if (!prov) return null;
  const liveInfo = status[prov.id]?.result?.models;
  const modelsInfo = liveInfo && liveInfo.length > 0 ? liveInfo : prov.cached_models;
  const chatModels = modelsInfo.filter((m) => !m.is_embedding).map((m) => m.name);
  if (!clerkModel || !chatModels.includes(clerkModel)) {
    const sugs = resolveCuratedSuggestions({
      providerType: prov.type,
      presetId: "ollama",
      chatModels,
      modelsInfo,
      role: "clerk",
    });
    return sugs[0]?.modelId ?? chatModels[0] ?? "";
  }
  return null;
}

export async function recheckLocalModelsSelection(params: {
  providerId?: string | null;
  effectiveLocalSnapshot: WizardConnectionSnapshot | null;
  store: ProvidersStore;
  handleRecheckExistingLocal: (target: LLMProvider) => Promise<void>;
  handleTestLocal: () => Promise<WizardConnectionSnapshot | null>;
  setRecheckingLocal: (val: boolean) => void;
}): Promise<void> {
  const {
    providerId,
    effectiveLocalSnapshot,
    store,
    handleRecheckExistingLocal,
    handleTestLocal,
    setRecheckingLocal,
  } = params;
  setRecheckingLocal(true);
  try {
    if (providerId && (!effectiveLocalSnapshot || effectiveLocalSnapshot.reusedExisting)) {
      const target = store.byId(providerId);
      if (target) {
        await handleRecheckExistingLocal(target);
      } else {
        await store.probe(providerId, { force: true });
      }
    } else {
      await handleTestLocal();
    }
  } finally {
    setRecheckingLocal(false);
  }
}
