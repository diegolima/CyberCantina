import React, { useEffect, useId, useMemo, useRef, useState } from "react";
import { AlertTriangle, Check, Sparkles, X } from "lucide-react";
import { api } from "../../../api";
import { useModalDialog } from "../../../hooks/useModalDialog";
import { useOverlayBackHandler } from "../../../hooks/useOverlayBackHandler";
import {
  getProviderCredential,
  setProviderCredential,
} from "../../../local/credentialVault";
import { probeBrowserOllama } from "../../../local/ollamaDriver";
import {
  probeRemoteProvider,
  RemoteProviderDriverType,
} from "../../../local/remoteProviderDriver";
import type { WebGpuCapabilities } from "../../../local/types";
import {
  checkWebGpuAdapter,
  probeWebGpuCapabilities,
} from "../../../local/webgpuCapabilities";
import {
  DEFAULT_WEBGPU_CONTEXT_SIZE,
  DEFAULT_WEBGPU_MODEL,
  getWebGpuModelInfos,
  getWebGpuModelSpec,
} from "../../../local/webgpuCatalog";
import { useOptionalLocalRelay } from "../../../providers/LocalRelayContext";
import type {
  AppSettings,
  ProfileModelSettingsResponse,
  ProviderCredentialStoreMode,
  ProviderModelInfo,
  ProviderType,
  SettingsUpdateResponse,
} from "../../../types";
import {
  DEFAULT_ACTOR_CONTEXT_SIZE,
  DEFAULT_CLERK_CONTEXT_SIZE,
} from "../../models/modelLimits";
import { useProviders } from "../ProvidersContext";
import { pickSuggestedProviderColor } from "../providerFormHelpers";
import { resolveCuratedSuggestions } from "./curatedModelSuggestions";
import {
  WizardConnectStep,
  type ProbeBannerState,
} from "./WizardConnectStep";
import { WizardHostingStep } from "./WizardHostingStep";
import { WizardModelsStep } from "./WizardModelsStep";
import {
  BUDGET_PRESETS,
  areMemoryBudgetsCustomized,
  buildAdminSettingsPatch,
  buildDockerProbeCandidates,
  buildProfilePayloadPatch,
  computeRecommendedDispatchMode,
  detectMatchingExistingProvider,
  findHealthyOllamaProviders,
  getCloudProviderPreset,
  getLocalDaemonPreset,
  getWizardSteps,
  isLocalContextProvider,
  type WizardApplyPlan,
} from "./wizardPresets";
import { WizardReviewStep } from "./WizardReviewStep";
import type {
  AssistantMode,
  BudgetProfile,
  CloudPresetId,
  LocalDaemonId,
  LocalPlacement,
  WizardConnectionSnapshot,
  WizardScope,
  WizardStepId,
} from "./wizardTypes";

export interface ModelConfigWizardModalProps {
  scope: WizardScope;
  singleUserMode?: boolean;
  credentialStoreMode?: ProviderCredentialStoreMode;
  appSettings?: AppSettings | null;
  profileSettings?: ProfileModelSettingsResponse | null;
  onAdminApplied?: (updated: SettingsUpdateResponse) => void;
  onProfileApplied?: (updated: ProfileModelSettingsResponse) => void;
  onFineTuneModels?: () => void;
  onClose: () => void;
}

export const ModelConfigWizardModal: React.FC<ModelConfigWizardModalProps> = ({
  scope,
  singleUserMode = false,
  credentialStoreMode = "prefer_server",
  appSettings = null,
  profileSettings = null,
  onAdminApplied,
  onProfileApplied,
  onFineTuneModels,
  onClose,
}) => {
  const store = useProviders();
  const relay = useOptionalLocalRelay();
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const titleId = useId();

  useModalDialog({
    isOpen: true,
    onClose,
    dialogRef,
  });
  useOverlayBackHandler({
    id: "model-config-wizard",
    isOpen: true,
    priority: 20,
    onClose,
  });

  // Step & hosting state
  const [step, setStep] = useState<WizardStepId>("hosting");
  const [zeroInstall, setZeroInstall] = useState(false);
  const [localSelected, setLocalSelected] = useState(false);
  const [cloudSelected, setCloudSelected] = useState(false);
  const [localSkipped, setLocalSkipped] = useState(false);

  // WebGPU probe
  const [probingWebGpu, setProbingWebGpu] = useState(false);
  const [webgpuCapabilities, setWebgpuCapabilities] = useState<WebGpuCapabilities | null>(
    () => relay?.webgpuCapabilities ?? null
  );
  const [webgpuSnapshot, setWebgpuSnapshot] = useState<WizardConnectionSnapshot | null>(null);

  // Local connection state
  const [daemonId, setDaemonId] = useState<LocalDaemonId>("ollama");
  const [localPlacement, setLocalPlacement] = useState<LocalPlacement>(
    scope === "system" ? "server" : "browser"
  );
  const [localUrl, setLocalUrl] = useState("http://localhost:11434");
  const [reuseLocal, setReuseLocal] = useState(true);
  const [testingLocal, setTestingLocal] = useState(false);
  const [localProbe, setLocalProbe] = useState<ProbeBannerState | null>(null);
  const [localSnapshot, setLocalSnapshot] = useState<WizardConnectionSnapshot | null>(null);

  // Cloud connection state
  const [cloudPresetId, setCloudPresetId] = useState<CloudPresetId>("openrouter");
  const [cloudUrl, setCloudUrl] = useState("https://openrouter.ai/api/v1");
  const [cloudToken, setCloudToken] = useState("");
  const [cloudStoreInBrowser, setCloudStoreInBrowser] = useState(
    scope === "user" &&
      (credentialStoreMode === "browser_only" || credentialStoreMode === "prefer_browser")
  );
  const [reuseCloud, setReuseCloud] = useState(true);
  const [testingCloud, setTestingCloud] = useState(false);
  const [cloudProbe, setCloudProbe] = useState<ProbeBannerState | null>(null);
  const [cloudSnapshot, setCloudSnapshot] = useState<WizardConnectionSnapshot | null>(null);

  // Models & Review state
  const [actorModel, setActorModel] = useState("");
  const [clerkModel, setClerkModel] = useState("");
  const [assistantMode, setAssistantMode] = useState<AssistantMode>("mirror");
  const [selectedHealthyOllamaId, setSelectedHealthyOllamaId] = useState<string | null>(null);
  const [clerkRunOnCpu, setClerkRunOnCpu] = useState(false);
  const [recheckingLocal, setRecheckingLocal] = useState(false);

  const initialBudgetsCustomized = useMemo(() => {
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
  }, [scope, appSettings, profileSettings]);

  const [applyBudgets, setApplyBudgets] = useState(!initialBudgetsCustomized);
  const [pauseRouting, setPauseRouting] = useState(false);
  const [applying, setApplying] = useState(false);
  const [applyError, setApplyError] = useState<string | null>(null);

  // Post-apply WebGPU preload state
  const [preloadingWebGpu, setPreloadingWebGpu] = useState(false);
  const [preloadError, setPreloadError] = useState<string | null>(null);

  // Retry-safe created provider cache across failed partial applies
  const createdProviderIdsRef = useRef<{ local?: string; cloud?: string; webgpu?: string }>({});

  const steps = useMemo(
    () =>
      getWizardSteps({
        zeroInstall,
        localSelected,
        localSkipped,
        cloudSelected,
      }),
    [zeroInstall, localSelected, localSkipped, cloudSelected]
  );

  // Matching existing providers for reuse
  const effectiveLocalType: ProviderType = useMemo(() => {
    const daemon = getLocalDaemonPreset(daemonId);
    const isBrowser = scope === "user" || localPlacement === "browser";
    return daemonId === "ollama" && isBrowser ? "browser_ollama" : daemon.providerType;
  }, [daemonId, scope, localPlacement]);

  const matchingExistingLocal = useMemo(
    () => detectMatchingExistingProvider(store.providers, scope, effectiveLocalType, localUrl),
    [store.providers, scope, effectiveLocalType, localUrl]
  );

  const cloudPreset = useMemo(() => getCloudProviderPreset(cloudPresetId), [cloudPresetId]);

  const matchingExistingCloud = useMemo(
    () =>
      detectMatchingExistingProvider(
        store.providers,
        scope,
        cloudPreset.providerType,
        cloudUrl
      ),
    [store.providers, scope, cloudPreset.providerType, cloudUrl]
  );

  const healthyOllamaProviders = useMemo(
    () => findHealthyOllamaProviders(store.providers, store.status, scope),
    [store.providers, store.status, scope]
  );

  useEffect(() => {
    if (healthyOllamaProviders.length > 0 && !selectedHealthyOllamaId) {
      setSelectedHealthyOllamaId(healthyOllamaProviders[0].id);
    }
  }, [healthyOllamaProviders, selectedHealthyOllamaId]);

  const selectedHealthyOllama = useMemo(
    () =>
      healthyOllamaProviders.find((p) => p.id === selectedHealthyOllamaId) ??
      healthyOllamaProviders[0] ??
      null,
    [healthyOllamaProviders, selectedHealthyOllamaId]
  );

  const healthyOllamaModelsInfo: ProviderModelInfo[] = useMemo(() => {
    if (!selectedHealthyOllama) return [];
    const live = store.status[selectedHealthyOllama.id]?.result?.models;
    return live && live.length > 0 ? live : selectedHealthyOllama.cached_models;
  }, [selectedHealthyOllama, store.status]);

  const healthyOllamaModels: string[] = useMemo(
    () => healthyOllamaModelsInfo.filter((m) => !m.is_embedding).map((m) => m.name),
    [healthyOllamaModelsInfo]
  );

  const triggerWebGpuCheck = async () => {
    setProbingWebGpu(true);
    try {
      const caps = await probeWebGpuCapabilities();
      setWebgpuCapabilities(caps);
    } finally {
      setProbingWebGpu(false);
    }
  };

  const handleSelectZeroInstall = () => {
    setZeroInstall(true);
    setLocalSelected(false);
    setCloudSelected(false);
    setLocalSkipped(false);
    setApplyError(null);
    void triggerWebGpuCheck();
  };

  const handleToggleLocal = () => {
    setZeroInstall(false);
    setLocalSkipped(false);
    setLocalSelected((prev) => !prev);
    setApplyError(null);
  };

  const handleToggleCloud = () => {
    setZeroInstall(false);
    setCloudSelected((prev) => !prev);
    setApplyError(null);
  };

  const handleSelectDaemon = (id: LocalDaemonId) => {
    const preset = getLocalDaemonPreset(id);
    setDaemonId(id);
    setLocalUrl(preset.defaultUrl);
    setLocalProbe(null);
    setLocalSnapshot(null);
  };

  const handleChangePlacement = (next: LocalPlacement) => {
    setLocalPlacement(next);
    setLocalProbe(null);
    setLocalSnapshot(null);
  };

  const handleTestLocal = async () => {
    const daemon = getLocalDaemonPreset(daemonId);
    const trimmedUrl = localUrl.trim() || daemon.defaultUrl;
    setTestingLocal(true);
    setLocalProbe(null);
    setApplyError(null);

    try {
      if (effectiveLocalType === "browser_ollama") {
        relay?.ensureConnected();
        const res = await probeBrowserOllama(trimmedUrl);
        const chatModels = res.models.filter((m) => !m.is_embedding).map((m) => m.name);
        setLocalProbe({
          reachable: res.reachable,
          protocol: res.protocol,
          chatModels,
          modelsInfo: res.models,
          errorCode: res.error_code,
          error: res.error,
          needsCorsOrLnaSetup: res.needsCorsOrLnaSetup,
          corsConfirmed: res.corsConfirmed,
        });
        if (res.reachable) {
          const reused = Boolean(matchingExistingLocal && reuseLocal);
          setLocalSnapshot({
            providerId: reused ? matchingExistingLocal!.id : null,
            providerName: reused ? matchingExistingLocal!.name : "Ollama (Browser Relay)",
            providerType: "browser_ollama",
            presetId: daemonId,
            baseUrl: trimmedUrl,
            chatModels,
            modelsInfo: res.models,
            protocol: res.protocol,
            reusedExisting: reused,
            isLocal: true,
          });
        }
        return;
      }

      if (scope === "system") {
        const candidates = buildDockerProbeCandidates(trimmedUrl);
        let lastProbe: ProbeBannerState | null = null;
        for (const cand of candidates) {
          const res = await api.probeProviderDraft({
            provider_id: reuseLocal ? matchingExistingLocal?.id ?? null : null,
            type: effectiveLocalType,
            base_url: cand,
            bearer_token: null,
          });
          const banner: ProbeBannerState = {
            reachable: res.reachable,
            protocol: res.protocol,
            chatModels: res.chat_models,
            modelsInfo: res.models,
            errorCode: res.error_code,
            error: res.error,
            dockerAutoSwitchedUrl: res.reachable && cand !== candidates[0] ? cand : null,
          };
          lastProbe = banner;
          if (res.reachable) {
            if (cand !== trimmedUrl) {
              setLocalUrl(cand);
            }
            setLocalProbe(banner);
            const reused = Boolean(matchingExistingLocal && reuseLocal);
            setLocalSnapshot({
              providerId: reused ? matchingExistingLocal!.id : null,
              providerName: reused ? matchingExistingLocal!.name : daemon.label,
              providerType: effectiveLocalType,
              presetId: daemonId,
              baseUrl: cand,
              chatModels: res.chat_models,
              modelsInfo: res.models,
              protocol: res.protocol,
              reusedExisting: reused,
              isLocal: true,
            });
            return;
          }
        }
        if (lastProbe) {
          setLocalProbe(lastProbe);
        }
        return;
      }

      // Profile BYOP remote OpenAI-compat URL
      const res = await api.probeProviderDraft({
        provider_id: reuseLocal ? matchingExistingLocal?.id ?? null : null,
        type: effectiveLocalType,
        base_url: trimmedUrl,
        bearer_token: null,
      });
      setLocalProbe({
        reachable: res.reachable,
        protocol: res.protocol,
        chatModels: res.chat_models,
        modelsInfo: res.models,
        errorCode: res.error_code,
        error: res.error,
      });
      if (res.reachable) {
        const reused = Boolean(matchingExistingLocal && reuseLocal);
        setLocalSnapshot({
          providerId: reused ? matchingExistingLocal!.id : null,
          providerName: reused ? matchingExistingLocal!.name : daemon.label,
          providerType: effectiveLocalType,
          presetId: daemonId,
          baseUrl: trimmedUrl,
          chatModels: res.chat_models,
          modelsInfo: res.models,
          protocol: res.protocol,
          reusedExisting: reused,
          isLocal: true,
        });
      }
    } catch (err: any) {
      setLocalProbe({
        reachable: false,
        protocol: null,
        chatModels: [],
        modelsInfo: [],
        errorCode: "unknown",
        error: err?.message || "Connection test failed.",
      });
    } finally {
      setTestingLocal(false);
    }
  };

  const effectiveCloudStoreInBrowser =
    scope === "user" &&
    (credentialStoreMode === "browser_only" ||
      (credentialStoreMode !== "server_only" && cloudStoreInBrowser));

  const handleTestCloud = async () => {
    const trimmedUrl = cloudUrl.trim() || cloudPreset.defaultUrl;
    setTestingCloud(true);
    setCloudProbe(null);
    setApplyError(null);
    try {
      const reused = Boolean(matchingExistingCloud && reuseCloud);
      let res;
      if (effectiveCloudStoreInBrowser) {
        relay?.ensureConnected();
        const vaultToken =
          reused && matchingExistingCloud
            ? getProviderCredential(relay?.currentUserId, matchingExistingCloud.id)
            : null;
        const candidateToken = cloudToken.trim() || vaultToken;
        res = await probeRemoteProvider({
          type: cloudPreset.providerType as RemoteProviderDriverType,
          baseUrl: trimmedUrl,
          token: candidateToken,
          requireToken:
            cloudPreset.providerType === "openrouter" ||
            cloudPreset.providerType === "aihorde",
          providerId: reused ? matchingExistingCloud?.id ?? null : null,
          configVersion: reused ? matchingExistingCloud?.version ?? 0 : 0,
        });
      } else {
        res = await api.probeProviderDraft({
          provider_id: reused ? matchingExistingCloud?.id ?? null : null,
          type: cloudPreset.providerType,
          base_url: trimmedUrl,
          bearer_token: cloudToken.trim() || null,
        });
      }

      setCloudProbe({
        reachable: res.reachable,
        protocol: res.protocol,
        chatModels: res.chat_models,
        modelsInfo: res.models,
        errorCode: res.error_code,
        error: res.error,
      });

      if (res.reachable) {
        setCloudSnapshot({
          providerId: reused ? matchingExistingCloud!.id : null,
          providerName: reused ? matchingExistingCloud!.name : cloudPreset.label,
          providerType: cloudPreset.providerType,
          presetId: cloudPresetId,
          baseUrl: trimmedUrl,
          chatModels: res.chat_models,
          modelsInfo: res.models,
          protocol: res.protocol,
          reusedExisting: reused,
          isLocal: false,
        });
      }
    } catch (err: any) {
      setCloudProbe({
        reachable: false,
        protocol: null,
        chatModels: [],
        modelsInfo: [],
        errorCode: "unknown",
        error: err?.message || "Connection test failed.",
      });
    } finally {
      setTestingCloud(false);
    }
  };

  const initializeModelsForSelection = (params: {
    activeWebGpuSnap: WizardConnectionSnapshot | null;
    activeLocalSnap: WizardConnectionSnapshot | null;
    activeCloudSnap: WizardConnectionSnapshot | null;
  }) => {
    const { activeWebGpuSnap, activeLocalSnap, activeCloudSnap } = params;
    const actorSource = activeCloudSnap ?? activeLocalSnap ?? activeWebGpuSnap;
    if (!actorSource) return;

    const actorSugs = resolveCuratedSuggestions({
      providerType: actorSource.providerType,
      presetId: actorSource.presetId,
      chatModels: actorSource.chatModels,
      modelsInfo: actorSource.modelsInfo,
      role: "actor",
      webgpuCapabilities,
    });
    const pickedActor =
      actorSugs[0]?.modelId ?? actorSource.chatModels[0] ?? "";
    setActorModel(pickedActor);

    if (activeWebGpuSnap) {
      setAssistantMode("mirror");
      setClerkModel(pickedActor);
      return;
    }

    if (activeCloudSnap && activeLocalSnap) {
      // Explicit Dual Local + Cloud defaults to Hybrid
      setAssistantMode("hybrid_local");
      const clerkSugs = resolveCuratedSuggestions({
        providerType: activeLocalSnap.providerType,
        presetId: activeLocalSnap.presetId,
        chatModels: activeLocalSnap.chatModels,
        modelsInfo: activeLocalSnap.modelsInfo,
        role: "clerk",
      });
      setClerkModel(clerkSugs[0]?.modelId ?? activeLocalSnap.chatModels[0] ?? "");
      return;
    }

    if (activeCloudSnap) {
      if (activeCloudSnap.providerType === "aihorde") {
        setAssistantMode("mirror");
        setClerkModel(pickedActor);
      } else {
        setAssistantMode("same_provider");
        const clerkSugs = resolveCuratedSuggestions({
          providerType: activeCloudSnap.providerType,
          presetId: activeCloudSnap.presetId,
          chatModels: activeCloudSnap.chatModels,
          modelsInfo: activeCloudSnap.modelsInfo,
          role: "clerk",
        });
        setClerkModel(clerkSugs[0]?.modelId ?? pickedActor);
      }
      return;
    }

    // Local only defaults to mirror to avoid single-GPU VRAM swaps
    setAssistantMode("mirror");
    setClerkModel(pickedActor);
  };

  const handleRecheckLocalModels = async (providerId?: string | null) => {
    setRecheckingLocal(true);
    try {
      if (providerId && !localSnapshot) {
        await store.probe(providerId, { force: true });
      } else {
        await handleTestLocal();
      }
    } finally {
      setRecheckingLocal(false);
    }
  };

  useEffect(() => {
    if (step !== "models") return;
    if (!cloudSnapshot && !zeroInstall && localSnapshot && !actorModel && localSnapshot.chatModels.length > 0) {
      const sugs = resolveCuratedSuggestions({
        providerType: localSnapshot.providerType,
        presetId: localSnapshot.presetId,
        chatModels: localSnapshot.chatModels,
        modelsInfo: localSnapshot.modelsInfo,
        role: "actor",
      });
      const picked = sugs[0]?.modelId ?? localSnapshot.chatModels[0];
      setActorModel(picked);
      if (assistantMode === "mirror") {
        setClerkModel(picked);
      }
    }
    if (assistantMode === "hybrid_local" && !clerkModel) {
      const targetModels = localSnapshot ? localSnapshot.chatModels : healthyOllamaModels;
      const targetInfo = localSnapshot ? localSnapshot.modelsInfo : healthyOllamaModelsInfo;
      const targetType: ProviderType =
        localSnapshot?.providerType ?? selectedHealthyOllama?.type ?? "ollama";
      if (targetModels.length > 0) {
        const sugs = resolveCuratedSuggestions({
          providerType: targetType,
          presetId: localSnapshot?.presetId ?? "ollama",
          chatModels: targetModels,
          modelsInfo: targetInfo,
          role: "clerk",
        });
        setClerkModel(sugs[0]?.modelId ?? targetModels[0]);
      }
    }
  }, [
    step,
    cloudSnapshot,
    zeroInstall,
    localSnapshot,
    actorModel,
    assistantMode,
    clerkModel,
    healthyOllamaModels,
    healthyOllamaModelsInfo,
    selectedHealthyOllama?.type,
  ]);

  const canAdvanceCurrentStep = (() => {
    if (step === "hosting") {
      if (zeroInstall) {
        return !probingWebGpu && Boolean(webgpuCapabilities?.supported);
      }
      return localSelected || cloudSelected;
    }
    if (step === "connect_local") {
      return Boolean(localProbe?.reachable && localSnapshot);
    }
    if (step === "connect_cloud") {
      return Boolean(cloudProbe?.reachable && cloudSnapshot);
    }
    if (step === "models") {
      if (!actorModel.trim()) return false;
      if (assistantMode !== "mirror" && !clerkModel.trim()) return false;
      return true;
    }
    return true;
  })();

  const handleNext = async () => {
    setApplyError(null);
    if (step === "hosting" && zeroInstall && webgpuCapabilities?.supported) {
      const check = await checkWebGpuAdapter();
      setWebgpuCapabilities(check.capabilities);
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

    const idx = steps.findIndex((s) => s.id === step);
    if (idx < 0 || idx + 1 >= steps.length) return;
    const nextStep = steps[idx + 1].id;
    if (nextStep === "models") {
      initializeModelsForSelection({
        activeWebGpuSnap: zeroInstall ? webgpuSnapshot : null,
        activeLocalSnap: localSelected && !localSkipped ? localSnapshot : null,
        activeCloudSnap: cloudSelected ? cloudSnapshot : null,
      });
    }
    setStep(nextStep);
  };

  const handleBack = () => {
    setApplyError(null);
    const idx = steps.findIndex((s) => s.id === step);
    if (idx > 0) {
      setStep(steps[idx - 1].id);
    } else {
      onClose();
    }
  };

  const handleSelectAssistantMode = (nextMode: AssistantMode) => {
    setAssistantMode(nextMode);
    if (nextMode === "mirror") {
      setClerkModel(actorModel);
      return;
    }
    if (nextMode === "hybrid_local") {
      const targetModels = localSnapshot ? localSnapshot.chatModels : healthyOllamaModels;
      const targetInfo = localSnapshot ? localSnapshot.modelsInfo : healthyOllamaModelsInfo;
      const targetType: ProviderType =
        localSnapshot?.providerType ?? selectedHealthyOllama?.type ?? "ollama";
      const sugs = resolveCuratedSuggestions({
        providerType: targetType,
        presetId: localSnapshot?.presetId ?? "ollama",
        chatModels: targetModels,
        modelsInfo: targetInfo,
        role: "clerk",
      });
      setClerkModel(sugs[0]?.modelId ?? targetModels[0] ?? "");
      return;
    }
    const actorSource = cloudSnapshot ?? localSnapshot;
    if (actorSource) {
      const sugs = resolveCuratedSuggestions({
        providerType: actorSource.providerType,
        presetId: actorSource.presetId,
        chatModels: actorSource.chatModels,
        modelsInfo: actorSource.modelsInfo,
        role: "clerk",
      });
      setClerkModel(sugs[0]?.modelId ?? actorSource.chatModels[0] ?? actorModel);
    }
  };

  const ensurePersistedProvider = async (
    kind: "local" | "cloud" | "webgpu",
    snap: WizardConnectionSnapshot,
    options?: { token?: string; storeInBrowser?: boolean }
  ): Promise<string> => {
    if (snap.reusedExisting && snap.providerId) {
      if (kind === "cloud" && options?.token?.trim()) {
        const existing = store.byId(snap.providerId);
        if (existing) {
          if (options.storeInBrowser) {
            setProviderCredential(relay?.currentUserId, existing.id, options.token.trim());
            void relay?.refreshProviders();
          } else {
            await store.update(existing.id, {
              expected_version: existing.version,
              bearer_token: options.token.trim(),
              credential_storage: "server",
            });
          }
        }
      }
      return snap.providerId;
    }

    const cachedCreatedId = createdProviderIdsRef.current[kind];
    if (cachedCreatedId && store.byId(cachedCreatedId)) {
      return cachedCreatedId;
    }

    const useBrowserVault =
      Boolean(options?.storeInBrowser) &&
      snap.providerType !== "webgpu" &&
      snap.providerType !== "browser_ollama";
    const created = await store.create({
      name: snap.providerName || null,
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
      },
    });
    createdProviderIdsRef.current[kind] = created.id;

    if (useBrowserVault && options?.token?.trim()) {
      relay?.ensureConnected();
      setProviderCredential(relay?.currentUserId, created.id, options.token.trim());
      void relay?.refreshProviders();
    }

    if (
      snap.providerType === "webgpu" ||
      snap.providerType === "browser_ollama" ||
      useBrowserVault
    ) {
      await api.reportClientProbe(created.id, {
        reachable: true,
        protocol: snap.protocol,
        models: snap.modelsInfo,
        error_code: null,
        error: null,
      });
    } else {
      await store.probe(created.id, { force: true });
    }

    return created.id;
  };

  // Compute summary metadata for Step 4
  const activeActorSource = zeroInstall
    ? webgpuSnapshot
    : cloudSnapshot ?? localSnapshot;
  const activeClerkSource: WizardConnectionSnapshot | null = (() => {
    if (assistantMode === "mirror") return activeActorSource;
    if (assistantMode === "hybrid_local") {
      if (localSnapshot) return localSnapshot;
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
    : cloudSnapshot && !localSnapshot && assistantMode !== "hybrid_local"
      ? "cloud"
      : "local";

  const routingEnabled = Boolean(
    scope === "system"
      ? appSettings?.model_routing?.enabled
      : profileSettings?.effective_model_routing?.enabled
  );

  const handleApply = async () => {
    if (!activeActorSource || !activeClerkSource) return;
    setApplying(true);
    setApplyError(null);
    try {
      let actorProviderId: string;
      if (zeroInstall) {
        actorProviderId = await ensurePersistedProvider("webgpu", activeActorSource);
      } else if (cloudSnapshot && activeActorSource === cloudSnapshot) {
        actorProviderId = await ensurePersistedProvider("cloud", cloudSnapshot, {
          token: cloudToken,
          storeInBrowser: effectiveCloudStoreInBrowser,
        });
      } else {
        actorProviderId = await ensurePersistedProvider("local", activeActorSource);
      }

      let clerkProviderId = actorProviderId;
      if (assistantMode !== "mirror") {
        if (activeClerkSource === localSnapshot && localSnapshot) {
          clerkProviderId = await ensurePersistedProvider("local", localSnapshot);
        } else if (activeClerkSource.providerId) {
          clerkProviderId = activeClerkSource.providerId;
        }
      }

      const actorWgSpec =
        actorType === "webgpu" ? getWebGpuModelSpec(actorModel) : undefined;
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
    } catch (err: any) {
      setApplyError(err?.message || "Failed to apply wizard configuration.");
    } finally {
      setApplying(false);
    }
  };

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

  const handlePreloadWebGpu = async () => {
    if (!relay || !actorModel) return;
    setPreloadingWebGpu(true);
    setPreloadError(null);
    try {
      const spec = getWebGpuModelSpec(actorModel);
      await relay.preloadWebGpu(
        actorModel || DEFAULT_WEBGPU_MODEL,
        spec?.maxContextTokens ?? DEFAULT_WEBGPU_CONTEXT_SIZE
      );
    } catch (err: any) {
      setPreloadError(err?.message || "Failed to pre-download WebGPU model.");
    } finally {
      setPreloadingWebGpu(false);
    }
  };

  return (
    <div className="modal-backdrop wizard-backdrop">
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        className="modal-panel wizard-modal-panel"
      >
        <div className="modal-header">
          <span id={titleId} className="wizard-header-title">
            <Sparkles size={17} color="var(--accent-violet)" />
            <span>Guided Model Setup</span>
            <span className="scope-badge scope-badge--system">
              {scope === "user" ? "Personal (BYOP)" : "Admin (System)"}
            </span>
          </span>
          <button
            type="button"
            className="btn"
            aria-label="Close Guided Setup"
            onClick={onClose}
            disabled={applying}
          >
            <X size={15} />
          </button>
        </div>

        {step !== "done" && (
          <div className="wizard-stepper" aria-label="Setup steps">
            {steps.map((s, idx) => {
              const currentIdx = steps.findIndex((item) => item.id === step);
              const isActive = s.id === step;
              const isCompleted = currentIdx > idx;
              return (
                <React.Fragment key={s.id}>
                  {idx > 0 && <span className="wizard-stepper-sep">→</span>}
                  <span
                    className={`wizard-step-pill${
                      isActive ? " is-active" : isCompleted ? " is-done" : ""
                    }`}
                  >
                    {s.label}
                  </span>
                </React.Fragment>
              );
            })}
          </div>
        )}

        <div className="modal-body wizard-modal-body">
          {applyError && (
            <div className="auth-alert auth-alert-error" role="alert">
              <AlertTriangle size={15} />
              <span>{applyError}</span>
            </div>
          )}

          {step === "hosting" && (
            <WizardHostingStep
              scope={scope}
              zeroInstall={zeroInstall}
              localSelected={localSelected}
              cloudSelected={cloudSelected}
              probingWebGpu={probingWebGpu}
              webgpuCapabilities={webgpuCapabilities}
              onSelectZeroInstall={handleSelectZeroInstall}
              onToggleLocal={handleToggleLocal}
              onToggleCloud={handleToggleCloud}
              onFallbackAiHorde={() => {
                setZeroInstall(false);
                setLocalSelected(false);
                setCloudSelected(true);
                setCloudPresetId("aihorde");
                setCloudUrl("https://oai.stablehorde.net/v1");
                setCloudProbe(null);
                setCloudSnapshot(null);
                setStep("connect_cloud");
              }}
              onFallbackCloud={() => {
                setZeroInstall(false);
                setLocalSelected(false);
                setCloudSelected(true);
                setCloudPresetId("openrouter");
                setCloudUrl("https://openrouter.ai/api/v1");
                setCloudProbe(null);
                setCloudSnapshot(null);
                setStep("connect_cloud");
              }}
            />
          )}

          {step === "connect_local" && (
            <WizardConnectStep
              mode="local"
              scope={scope}
              daemonId={daemonId}
              placement={localPlacement}
              url={localUrl}
              matchingExisting={matchingExistingLocal}
              reuseExisting={reuseLocal}
              testing={testingLocal}
              probeResult={localProbe}
              onSelectDaemon={handleSelectDaemon}
              onChangePlacement={handleChangePlacement}
              onChangeUrl={(nextUrl) => {
                setLocalUrl(nextUrl);
                setLocalProbe(null);
                setLocalSnapshot(null);
              }}
              onChangeReuseExisting={(reuse) => {
                setReuseLocal(reuse);
                setLocalProbe(null);
                setLocalSnapshot(null);
              }}
              onTestConnection={() => void handleTestLocal()}
            />
          )}

          {step === "connect_cloud" && (
            <WizardConnectStep
              mode="cloud"
              scope={scope}
              credentialStoreMode={credentialStoreMode}
              presetId={cloudPresetId}
              url={cloudUrl}
              token={cloudToken}
              storeInBrowser={cloudStoreInBrowser}
              matchingExisting={matchingExistingCloud}
              reuseExisting={reuseCloud}
              testing={testingCloud}
              probeResult={cloudProbe}
              onSelectPreset={(id) => {
                const preset = getCloudProviderPreset(id);
                setCloudPresetId(id);
                setCloudUrl(preset.defaultUrl);
                setCloudProbe(null);
                setCloudSnapshot(null);
              }}
              onChangeUrl={(nextUrl) => {
                setCloudUrl(nextUrl);
                setCloudProbe(null);
                setCloudSnapshot(null);
              }}
              onChangeToken={(nextToken) => {
                setCloudToken(nextToken);
                setCloudProbe(null);
                setCloudSnapshot(null);
              }}
              onChangeStoreInBrowser={(val) => {
                setCloudStoreInBrowser(val);
                setCloudProbe(null);
                setCloudSnapshot(null);
              }}
              onChangeReuseExisting={(reuse) => {
                setReuseCloud(reuse);
                setCloudProbe(null);
                setCloudSnapshot(null);
              }}
              onTestConnection={() => void handleTestCloud()}
            />
          )}

          {step === "models" && (
            <WizardModelsStep
              scope={scope}
              singleUserMode={singleUserMode}
              zeroInstall={zeroInstall}
              webgpuCapabilities={webgpuCapabilities}
              localSnapshot={localSelected && !localSkipped ? localSnapshot : null}
              cloudSnapshot={cloudSelected ? cloudSnapshot : null}
              healthyOllamaProviders={healthyOllamaProviders}
              selectedHealthyOllamaId={selectedHealthyOllama?.id ?? null}
              healthyOllamaModels={healthyOllamaModels}
              healthyOllamaModelsInfo={healthyOllamaModelsInfo}
              actorModel={actorModel}
              clerkModel={clerkModel}
              assistantMode={assistantMode}
              clerkRunOnCpu={clerkRunOnCpu}
              recheckingLocal={recheckingLocal}
              onChangeActorModel={(m) => {
                setActorModel(m);
                if (assistantMode === "mirror") setClerkModel(m);
              }}
              onChangeClerkModel={setClerkModel}
              onChangeAssistantMode={handleSelectAssistantMode}
              onSelectHealthyOllamaId={setSelectedHealthyOllamaId}
              onChangeClerkRunOnCpu={setClerkRunOnCpu}
              onRecheckLocalModels={(id) => void handleRecheckLocalModels(id)}
              onAddLocalAssistant={() => {
                setLocalSelected(true);
                setLocalSkipped(false);
                setDaemonId("ollama");
                setLocalUrl("http://localhost:11434");
                setStep("connect_local");
              }}
            />
          )}

          {(step === "review" || step === "done") && (
            <WizardReviewStep
              mode={step}
              scope={scope}
              actorProviderLabel={activeActorSource?.providerName ?? "WebGPU"}
              actorModel={actorModel}
              actorContextCapLabel={actorContextCapLabel}
              clerkMirrorsActor={assistantMode === "mirror"}
              clerkProviderLabel={activeClerkSource?.providerName ?? ""}
              clerkModel={clerkModel}
              clerkRunOnCpu={clerkRunOnCpu}
              dispatchMode={recommendedDispatch}
              hybridDispatchForcedSequential={
                Boolean(cloudSnapshot) &&
                assistantMode === "hybrid_local" &&
                recommendedDispatch === "sequential"
              }
              budgetPreset={BUDGET_PRESETS[budgetProfile]}
              budgetsCustomized={initialBudgetsCustomized}
              applyBudgets={applyBudgets}
              routingEnabled={routingEnabled}
              pauseRouting={pauseRouting}
              onChangeApplyBudgets={setApplyBudgets}
              onChangePauseRouting={setPauseRouting}
              isWebGpu={actorType === "webgpu"}
              webgpuAlreadyLoaded={relay?.webgpuLoadedModel === actorModel}
              webgpuProgress={relay?.webgpuProgress ?? null}
              preloadingWebGpu={preloadingWebGpu}
              preloadError={preloadError}
              onPreloadWebGpu={() => void handlePreloadWebGpu()}
              onDone={onClose}
              onFineTuneInModels={() => {
                onClose();
                onFineTuneModels?.();
              }}
            />
          )}
        </div>

        {step !== "done" && (
          <div className="wizard-modal-footer">
            <div className="wizard-footer-left">
              <button
                type="button"
                className="btn"
                onClick={handleBack}
                disabled={applying}
              >
                {step === "hosting" ? "Cancel" : "← Back"}
              </button>
              {step === "connect_local" && cloudSelected && (
                <button
                  type="button"
                  className="wizard-text-link"
                  onClick={() => {
                    setLocalSkipped(true);
                    setLocalSnapshot(null);
                    setStep("connect_cloud");
                  }}
                >
                  Skip local and continue with Cloud only →
                </button>
              )}
            </div>
            <button
              type="button"
              className="btn btn-amber"
              disabled={!canAdvanceCurrentStep || applying}
              onClick={step === "review" ? () => void handleApply() : () => void handleNext()}
            >
              {applying ? (
                <span>Applying…</span>
              ) : step === "review" ? (
                <>
                  <Check size={14} />
                  <span>Apply Setup</span>
                </>
              ) : (
                <span>Continue →</span>
              )}
            </button>
          </div>
        )}
      </div>
    </div>
  );
};
