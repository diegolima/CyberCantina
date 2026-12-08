import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import { useModalDialog } from "../../../hooks/useModalDialog";
import { useOverlayBackHandler } from "../../../hooks/useOverlayBackHandler";
import { getProviderCredential } from "../../../local/credentialVault";
import type { WebGpuCapabilities } from "../../../local/types";
import { probeWebGpuCapabilities } from "../../../local/webgpuCapabilities";
import { useOptionalLocalRelay } from "../../../providers/LocalRelayContext";
import type {
  AppSettings,
  LLMProvider,
  ProfileModelSettingsResponse,
  PromptCacheTtl,
  ProviderCredentialStoreMode,
  SettingsUpdateResponse,
} from "../../../types";
import { useProviders } from "../ProvidersContext";
import {
  applyWizardConfiguration,
  computeWizardReviewSummary,
  preloadWebGpuWizardModel,
} from "./wizardApplyActions";
import {
  computeInitialModelsForSelection,
  recheckExistingCloudProvider,
  recheckExistingLocalProvider,
  testCloudConnection,
  testLocalConnection,
  type ReusedProbeOverride,
} from "./wizardConnectionActions";
import { getLocalDaemonPreset, getWizardSteps } from "./wizardPresets";
import { useWizardProviderMatches } from "./useWizardProviderMatches";
import {
  advanceWizardStep,
  computeCanAdvanceWizardStep,
  computeInitialBudgetsCustomized,
  recheckLocalModelsSelection,
  resolveAutoModelUpdatesForModelsStep,
  resolveClerkModelForAssistantMode,
  resolveHealthyOllamaSelection,
} from "./wizardStepHelpers";
import type {
  AssistantMode,
  CloudPresetId,
  LocalDaemonId,
  LocalPlacement,
  ProbeBannerState,
  WizardConnectionSnapshot,
  WizardScope,
  WizardStepId,
} from "./wizardTypes";

export interface UseModelConfigWizardOptions {
  scope: WizardScope;
  credentialStoreMode: ProviderCredentialStoreMode;
  appSettings: AppSettings | null;
  profileSettings: ProfileModelSettingsResponse | null;
  initialStep: WizardStepId;
  onAdminApplied?: (updated: SettingsUpdateResponse) => void;
  onProfileApplied?: (updated: ProfileModelSettingsResponse) => void;
  onClose: () => void;
}

export function useModelConfigWizard({
  scope,
  credentialStoreMode,
  appSettings,
  profileSettings,
  initialStep,
  onAdminApplied,
  onProfileApplied,
  onClose,
}: UseModelConfigWizardOptions) {
  const store = useProviders();
  const relay = useOptionalLocalRelay();
  const dialogRef = useRef<HTMLDivElement>(null);
  const titleId = useId();
  const [applying, setApplying] = useState(false);

  useModalDialog({
    isOpen: true,
    onClose,
    disableEscape: applying,
    dialogRef,
  });
  useOverlayBackHandler({
    id: "model-config-wizard",
    isOpen: true,
    priority: 20,
    onClose: () => {
      if (!applying) onClose();
    },
  });

  const [step, setStep] = useState<WizardStepId>(initialStep);
  const [zeroInstall, setZeroInstall] = useState(false);
  const [localSelected, setLocalSelected] = useState(false);
  const [cloudSelected, setCloudSelected] = useState(false);
  const [localSkipped, setLocalSkipped] = useState(false);

  const [probingWebGpu, setProbingWebGpu] = useState(false);
  const [webgpuCapabilities, setWebgpuCapabilities] = useState<WebGpuCapabilities | null>(
    () => relay?.webgpuCapabilities ?? null
  );
  const [webgpuSnapshot, setWebgpuSnapshot] = useState<WizardConnectionSnapshot | null>(null);

  const [daemonId, setDaemonId] = useState<LocalDaemonId>("ollama");
  const [localPlacement, setLocalPlacement] = useState<LocalPlacement>(
    scope === "system" ? "server" : "browser"
  );
  const [localUrl, setLocalUrl] = useState("http://localhost:11434");
  const [reuseLocal, setReuseLocal] = useState(true);
  const [selectedExistingLocalId, setSelectedExistingLocalId] = useState<string | null>(null);
  const [reusedLocalProbeOverride, setReusedLocalProbeOverride] =
    useState<ReusedProbeOverride | null>(null);
  const [recheckingExistingLocal, setRecheckingExistingLocal] = useState(false);
  const [testingLocal, setTestingLocal] = useState(false);
  const [localProbe, setLocalProbe] = useState<ProbeBannerState | null>(null);
  const [localSnapshot, setLocalSnapshot] = useState<WizardConnectionSnapshot | null>(null);

  const [cloudPresetId, setCloudPresetId] = useState<CloudPresetId>("openrouter");
  const [cloudUrl, setCloudUrl] = useState("https://openrouter.ai/api/v1");
  const [cloudToken, setCloudToken] = useState("");
  const [cloudStoreInBrowser, setCloudStoreInBrowser] = useState(
    scope === "user" &&
      (credentialStoreMode === "browser_only" || credentialStoreMode === "prefer_browser")
  );
  const [reuseCloud, setReuseCloud] = useState(true);
  const [selectedExistingCloudId, setSelectedExistingCloudId] = useState<string | null>(null);
  const [reusedCloudProbeOverride, setReusedCloudProbeOverride] =
    useState<ReusedProbeOverride | null>(null);
  const [recheckingExistingCloud, setRecheckingExistingCloud] = useState(false);
  const [testingCloud, setTestingCloud] = useState(false);
  const [cloudProbe, setCloudProbe] = useState<ProbeBannerState | null>(null);
  const [cloudSnapshot, setCloudSnapshot] = useState<WizardConnectionSnapshot | null>(null);
  const autoProbedKeysRef = useRef<Set<string>>(new Set());
  const localRecheckReqIdRef = useRef(0);
  const cloudRecheckReqIdRef = useRef(0);
  const localTestReqIdRef = useRef(0);
  const cloudTestReqIdRef = useRef(0);

  const [actorModel, setActorModel] = useState("");
  const [clerkModel, setClerkModel] = useState("");
  const [assistantMode, setAssistantMode] = useState<AssistantMode>("mirror");
  const [selectedHealthyOllamaId, setSelectedHealthyOllamaId] = useState<string | null>(null);
  const [clerkRunOnCpu, setClerkRunOnCpu] = useState(false);
  const [promptCacheTtl, setPromptCacheTtl] = useState<PromptCacheTtl>("off");
  const [recheckingLocal, setRecheckingLocal] = useState(false);

  const initialBudgetsCustomized = useMemo(
    () => computeInitialBudgetsCustomized(scope, appSettings, profileSettings),
    [scope, appSettings, profileSettings]
  );

  const [applyBudgets, setApplyBudgets] = useState(!initialBudgetsCustomized);
  const [pauseRouting, setPauseRouting] = useState(false);
  const [applyError, setApplyError] = useState<string | null>(null);
  const userTouchedApplyBudgetsRef = useRef(false);
  const userTouchedStoreInBrowserRef = useRef(false);

  useEffect(() => {
    if (!userTouchedApplyBudgetsRef.current) {
      setApplyBudgets(!initialBudgetsCustomized);
    }
  }, [initialBudgetsCustomized]);

  useEffect(() => {
    if (!userTouchedStoreInBrowserRef.current) {
      setCloudStoreInBrowser(
        scope === "user" &&
          (credentialStoreMode === "browser_only" || credentialStoreMode === "prefer_browser")
      );
    }
  }, [scope, credentialStoreMode]);

  const [preloadingWebGpu, setPreloadingWebGpu] = useState(false);
  const [preloadError, setPreloadError] = useState<string | null>(null);
  const createdProviderIdsRef = useRef<Record<string, string>>({});

  const steps = useMemo(
    () => getWizardSteps({ zeroInstall, localSelected, localSkipped, cloudSelected }),
    [zeroInstall, localSelected, localSkipped, cloudSelected]
  );

  const {
    localDaemonPreset,
    localInputBlocked,
    effectiveLocalType,
    matchingLocalProviders,
    matchingExistingLocal,
    localExistingHealth,
    cloudPreset,
    matchingCloudProviders,
    matchingExistingCloud,
    cloudExistingHealth,
    allowCloudAuthRecovery,
    healthyOllamaProviders,
    selectedHealthyOllama,
    healthyOllamaModelsInfo,
    healthyOllamaModels,
    resolvedReusedLocalSnapshot,
    resolvedReusedCloudSnapshot,
  } = useWizardProviderMatches({
    store,
    scope,
    daemonId,
    localPlacement,
    reuseLocal,
    selectedExistingLocalId,
    reusedLocalProbeOverride,
    cloudPresetId,
    reuseCloud,
    selectedExistingCloudId,
    reusedCloudProbeOverride,
    selectedHealthyOllamaId,
    setSelectedHealthyOllamaId,
  });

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

  const cancelPendingLocalChecks = () => {
    localRecheckReqIdRef.current += 1;
    localTestReqIdRef.current += 1;
    setRecheckingExistingLocal(false);
    setTestingLocal(false);
  };

  const cancelPendingCloudChecks = () => {
    cloudRecheckReqIdRef.current += 1;
    cloudTestReqIdRef.current += 1;
    setRecheckingExistingCloud(false);
    setTestingCloud(false);
  };

  const handleSelectDaemon = (id: LocalDaemonId) => {
    const preset = getLocalDaemonPreset(id);
    cancelPendingLocalChecks();
    setDaemonId(id);
    setReuseLocal(true);
    setSelectedExistingLocalId(null);
    setReusedLocalProbeOverride(null);
    setLocalUrl(scope === "user" && !preset.supportsBrowserRelay ? "" : preset.defaultUrl);
    setLocalProbe(null);
    setLocalSnapshot(null);
    if (!cloudSelected || !cloudSnapshot) {
      setPromptCacheTtl("off");
    }
  };

  const handleChangePlacement = (next: LocalPlacement) => {
    cancelPendingLocalChecks();
    setLocalPlacement(next);
    setReuseLocal(true);
    setSelectedExistingLocalId(null);
    setReusedLocalProbeOverride(null);
    setLocalProbe(null);
    setLocalSnapshot(null);
  };

  const handleRecheckExistingLocal = useCallback(
    (target: LLMProvider) => {
      const reqId = ++localRecheckReqIdRef.current;
      return recheckExistingLocalProvider({
        target,
        reqId,
        isCurrentReq: (id) => id === localRecheckReqIdRef.current,
        relay,
        store,
        setReusedLocalProbeOverride,
        setApplyError,
        setRecheckingExistingLocal,
      });
    },
    [relay, store]
  );

  const handleRecheckExistingCloud = useCallback(
    (target: LLMProvider) => {
      const reqId = ++cloudRecheckReqIdRef.current;
      return recheckExistingCloudProvider({
        target,
        reqId,
        isCurrentReq: (id) => id === cloudRecheckReqIdRef.current,
        store,
        setReusedCloudProbeOverride,
        setApplyError,
        setRecheckingExistingCloud,
      });
    },
    [store]
  );

  useEffect(() => {
    if (step !== "connect_local" || !reuseLocal || localInputBlocked || !matchingExistingLocal) {
      return;
    }
    const state = localExistingHealth?.state;
    if (state !== "unknown" && state !== "unhealthy") return;
    const key = `local:${matchingExistingLocal.id}:${matchingExistingLocal.version}`;
    if (autoProbedKeysRef.current.has(key)) return;
    autoProbedKeysRef.current.add(key);
    void handleRecheckExistingLocal(matchingExistingLocal);
  }, [
    step,
    reuseLocal,
    localInputBlocked,
    matchingExistingLocal,
    localExistingHealth?.state,
    handleRecheckExistingLocal,
  ]);

  useEffect(() => {
    if (step !== "connect_cloud" || !reuseCloud || !matchingExistingCloud) {
      return;
    }
    const state = cloudExistingHealth?.state;
    if (state !== "unknown" && state !== "unhealthy") return;
    if (state === "unhealthy" && cloudExistingHealth?.errorCode === "browser_credential_missing") {
      return;
    }
    const key = `cloud:${matchingExistingCloud.id}:${matchingExistingCloud.version}`;
    if (autoProbedKeysRef.current.has(key)) return;
    autoProbedKeysRef.current.add(key);
    void handleRecheckExistingCloud(matchingExistingCloud);
  }, [
    step,
    reuseCloud,
    matchingExistingCloud,
    cloudExistingHealth?.state,
    cloudExistingHealth?.errorCode,
    handleRecheckExistingCloud,
  ]);

  const effectiveCloudStoreInBrowser =
    scope === "user" &&
    (credentialStoreMode === "browser_only" ||
      (credentialStoreMode !== "server_only" && cloudStoreInBrowser));

  const cloudKeyRequired =
    cloudPreset.providerType === "openrouter" ||
    cloudPreset.providerType === "nanogpt" ||
    (cloudPreset.providerType === "aihorde" && effectiveCloudStoreInBrowser);

  const handleTestLocal = (): Promise<WizardConnectionSnapshot | null> => {
    const reqId = ++localTestReqIdRef.current;
    return testLocalConnection({
      daemonId,
      localUrl,
      effectiveLocalType,
      scope,
      reuseLocal,
      matchingExistingLocal,
      cloudSelected,
      cloudSnapshot,
      reqId,
      isCurrentReq: (id) => id === localTestReqIdRef.current,
      relay,
      setTestingLocal,
      setLocalProbe,
      setApplyError,
      setLocalUrl,
      setPromptCacheTtl,
      setLocalSnapshot,
    });
  };

  const handleTestCloud = (): Promise<WizardConnectionSnapshot | null> => {
    const reqId = ++cloudTestReqIdRef.current;
    return testCloudConnection({
      cloudPresetId,
      cloudUrl,
      cloudToken,
      effectiveCloudStoreInBrowser,
      reuseCloud,
      matchingExistingCloud,
      reqId,
      isCurrentReq: (id) => id === cloudTestReqIdRef.current,
      relay,
      setTestingCloud,
      setCloudProbe,
      setReusedCloudProbeOverride,
      setApplyError,
      setPromptCacheTtl,
      setCloudSnapshot,
    });
  };

  const initializeModelsForSelection = (params: {
    activeWebGpuSnap: WizardConnectionSnapshot | null;
    activeLocalSnap: WizardConnectionSnapshot | null;
    activeCloudSnap: WizardConnectionSnapshot | null;
  }) => {
    const picked = computeInitialModelsForSelection({ ...params, webgpuCapabilities });
    if (!picked) return;
    setActorModel(picked.actorModel);
    setAssistantMode(picked.assistantMode);
    setClerkModel(picked.clerkModel);
  };

  const effectiveWebGpuSnapshot = zeroInstall ? webgpuSnapshot : null;
  const effectiveLocalSnapshot =
    localSelected && !localSkipped
      ? reuseLocal && matchingExistingLocal
        ? resolvedReusedLocalSnapshot
        : localSnapshot
      : null;
  const effectiveCloudSnapshot = cloudSelected
    ? reuseCloud && matchingExistingCloud
      ? resolvedReusedCloudSnapshot
      : cloudSnapshot
    : null;

  const handleRecheckLocalModels = (providerId?: string | null) =>
    recheckLocalModelsSelection({
      providerId,
      effectiveLocalSnapshot,
      store,
      handleRecheckExistingLocal,
      handleTestLocal,
      setRecheckingLocal,
    });

  useEffect(() => {
    if (step !== "models") return;
    const updates = resolveAutoModelUpdatesForModelsStep({
      effectiveCloudSnapshot,
      zeroInstall,
      effectiveLocalSnapshot,
      actorModel,
      assistantMode,
      clerkModel,
      healthyOllamaModels,
      healthyOllamaModelsInfo,
      selectedHealthyOllamaType: selectedHealthyOllama?.type,
    });
    if (updates.nextActorModel !== undefined) setActorModel(updates.nextActorModel);
    if (updates.nextClerkModel !== undefined) setClerkModel(updates.nextClerkModel);
  }, [
    step,
    effectiveCloudSnapshot,
    zeroInstall,
    effectiveLocalSnapshot,
    actorModel,
    assistantMode,
    clerkModel,
    healthyOllamaModels,
    healthyOllamaModelsInfo,
    selectedHealthyOllama?.type,
  ]);

  const canAdvanceCurrentStep = computeCanAdvanceWizardStep({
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
  });

  const handleNext = () =>
    advanceWizardStep({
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
    });

  const handleBack = () => {
    cancelPendingLocalChecks();
    cancelPendingCloudChecks();
    setApplyError(null);
    const idx = steps.findIndex((s) => s.id === step);
    if (idx > 0) {
      setStep(steps[idx - 1].id);
    } else {
      onClose();
    }
  };

  const handleSelectHealthyOllama = (nextId: string) => {
    setSelectedHealthyOllamaId(nextId);
    const picked = resolveHealthyOllamaSelection({
      nextId,
      healthyOllamaProviders,
      status: store.status,
      clerkModel,
    });
    if (picked !== null) setClerkModel(picked);
  };

  const handleSelectAssistantMode = (nextMode: AssistantMode) => {
    setAssistantMode(nextMode);
    const nextClerk = resolveClerkModelForAssistantMode({
      nextMode,
      actorModel,
      effectiveLocalSnapshot,
      effectiveCloudSnapshot,
      healthyOllamaModels,
      healthyOllamaModelsInfo,
      selectedHealthyOllamaType: selectedHealthyOllama?.type,
    });
    if (nextClerk !== null) {
      setClerkModel(nextClerk);
    }
  };

  const reviewSummary = computeWizardReviewSummary({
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
  });

  const handleApply = () =>
    applyWizardConfiguration({
      summary: reviewSummary,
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
    });

  const handlePreloadWebGpu = () =>
    preloadWebGpuWizardModel({
      relay,
      actorModel,
      setPreloadingWebGpu,
      setPreloadError,
    });

  const handleAddLocalAssistant = () => {
    cancelPendingLocalChecks();
    setLocalSelected(true);
    setLocalSkipped(false);
    setDaemonId("ollama");
    setLocalPlacement(scope === "system" ? "server" : "browser");
    setReuseLocal(true);
    setSelectedExistingLocalId(null);
    setReusedLocalProbeOverride(null);
    setLocalUrl("http://localhost:11434");
    setLocalProbe(null);
    setLocalSnapshot(null);
    setStep("connect_local");
  };

  const hasSavedBrowserVaultKey = Boolean(
    matchingExistingCloud &&
      matchingExistingCloud.credential_storage === "browser" &&
      getProviderCredential(relay?.currentUserId, matchingExistingCloud.id)
  );

  return {
    relay,
    dialogRef,
    titleId,
    applying,
    step,
    setStep,
    steps,
    zeroInstall,
    setZeroInstall,
    localSelected,
    setLocalSelected,
    cloudSelected,
    setCloudSelected,
    setLocalSkipped,
    probingWebGpu,
    webgpuCapabilities,
    daemonId,
    localPlacement,
    localUrl,
    setLocalUrl,
    localDaemonPreset,
    effectiveLocalType,
    reuseLocal,
    setReuseLocal,
    setSelectedExistingLocalId,
    setReusedLocalProbeOverride,
    matchingLocalProviders,
    matchingExistingLocal,
    localExistingHealth,
    recheckingExistingLocal,
    testingLocal,
    localProbe,
    setLocalProbe,
    setLocalSnapshot,
    cloudPresetId,
    setCloudPresetId,
    cloudPreset,
    cloudUrl,
    setCloudUrl,
    cloudToken,
    setCloudToken,
    cloudStoreInBrowser,
    setCloudStoreInBrowser,
    hasSavedBrowserVaultKey,
    reuseCloud,
    setReuseCloud,
    setSelectedExistingCloudId,
    setReusedCloudProbeOverride,
    matchingCloudProviders,
    matchingExistingCloud,
    cloudExistingHealth,
    allowCloudAuthRecovery,
    recheckingExistingCloud,
    testingCloud,
    cloudProbe,
    setCloudProbe,
    cloudSnapshot,
    setCloudSnapshot,
    actorModel,
    setActorModel,
    clerkModel,
    setClerkModel,
    assistantMode,
    healthyOllamaProviders,
    selectedHealthyOllama,
    healthyOllamaModels,
    healthyOllamaModelsInfo,
    clerkRunOnCpu,
    setClerkRunOnCpu,
    promptCacheTtl,
    setPromptCacheTtl,
    recheckingLocal,
    initialBudgetsCustomized,
    applyBudgets,
    setApplyBudgets,
    pauseRouting,
    setPauseRouting,
    applyError,
    preloadingWebGpu,
    preloadError,
    effectiveLocalSnapshot,
    effectiveCloudSnapshot,
    reviewSummary,
    canAdvanceCurrentStep,
    userTouchedApplyBudgetsRef,
    userTouchedStoreInBrowserRef,
    handleSelectZeroInstall,
    handleToggleLocal,
    handleToggleCloud,
    cancelPendingLocalChecks,
    cancelPendingCloudChecks,
    handleSelectDaemon,
    handleChangePlacement,
    handleRecheckExistingLocal,
    handleRecheckExistingCloud,
    handleTestLocal,
    handleTestCloud,
    handleRecheckLocalModels,
    handleNext,
    handleBack,
    handleSelectHealthyOllama,
    handleSelectAssistantMode,
    handleApply,
    handlePreloadWebGpu,
    handleAddLocalAssistant,
  };
}
