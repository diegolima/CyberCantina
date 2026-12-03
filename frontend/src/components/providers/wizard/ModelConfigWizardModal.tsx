import React, { useEffect, useId, useMemo, useRef, useState } from "react";
import { AlertTriangle, Check, Loader2, Sparkles, X } from "lucide-react";
import { api } from "../../../api";
import { useModalDialog } from "../../../hooks/useModalDialog";
import { useOverlayBackHandler } from "../../../hooks/useOverlayBackHandler";
import {
  deleteProviderCredential,
  getProviderCredential,
  setProviderCredential,
} from "../../../local/credentialVault";
import { probeBrowserOllama } from "../../../local/ollamaDriver";
import {
  isClaudeModelId,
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
  LLMProvider,
  ProfileModelSettingsResponse,
  PromptCacheTtl,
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
import { WizardConnectStep } from "./WizardConnectStep";
import { WizardHostingStep } from "./WizardHostingStep";
import { WizardModelsStep } from "./WizardModelsStep";
import {
  BUDGET_PRESETS,
  areMemoryBudgetsCustomized,
  buildAdminSettingsPatch,
  buildDockerProbeCandidates,
  buildProfilePayloadPatch,
  buildSnapshotFromExistingProvider,
  computeRecommendedDispatchMode,
  detectMatchingExistingProvider,
  evaluateExistingProviderHealth,
  findHealthyOllamaProviders,
  findMatchingExistingCloudProviders,
  findMatchingExistingLocalProviders,
  getCloudProviderPreset,
  getLocalDaemonPreset,
  getWizardSteps,
  isAuthRecoveryErrorCode,
  isLocalContextProvider,
  normalizeUrlForMatch,
  pickUniqueProviderName,
  type WizardApplyPlan,
} from "./wizardPresets";
import { WizardReviewStep } from "./WizardReviewStep";
import type {
  AssistantMode,
  BudgetProfile,
  CloudPresetId,
  LocalDaemonId,
  LocalPlacement,
  ProbeBannerState,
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
  initialStep?: WizardStepId;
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
  initialStep = "hosting",
  onAdminApplied,
  onProfileApplied,
  onFineTuneModels,
  onClose,
}) => {
  const store = useProviders();
  const relay = useOptionalLocalRelay();
  const dialogRef = useRef<HTMLDivElement | null>(null);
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

  // Step & hosting state
  const [step, setStep] = useState<WizardStepId>(initialStep);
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
  const [selectedExistingLocalId, setSelectedExistingLocalId] = useState<string | null>(null);
  const [reusedLocalProbeOverride, setReusedLocalProbeOverride] = useState<{
    providerId: string;
    probe: ProbeBannerState;
  } | null>(null);
  const [recheckingExistingLocal, setRecheckingExistingLocal] = useState(false);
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
  const [selectedExistingCloudId, setSelectedExistingCloudId] = useState<string | null>(null);
  const [reusedCloudProbeOverride, setReusedCloudProbeOverride] = useState<{
    providerId: string;
    probe: ProbeBannerState;
  } | null>(null);
  const [recheckingExistingCloud, setRecheckingExistingCloud] = useState(false);
  const [testingCloud, setTestingCloud] = useState(false);
  const [cloudProbe, setCloudProbe] = useState<ProbeBannerState | null>(null);
  const [cloudSnapshot, setCloudSnapshot] = useState<WizardConnectionSnapshot | null>(null);
  const autoProbedKeysRef = useRef<Set<string>>(new Set());
  const localRecheckReqIdRef = useRef(0);
  const cloudRecheckReqIdRef = useRef(0);
  const localTestReqIdRef = useRef(0);
  const cloudTestReqIdRef = useRef(0);

  // Models & Review state
  const [actorModel, setActorModel] = useState("");
  const [clerkModel, setClerkModel] = useState("");
  const [assistantMode, setAssistantMode] = useState<AssistantMode>("mirror");
  const [selectedHealthyOllamaId, setSelectedHealthyOllamaId] = useState<string | null>(null);
  const [clerkRunOnCpu, setClerkRunOnCpu] = useState(false);
  const [promptCacheTtl, setPromptCacheTtl] = useState<PromptCacheTtl>("off");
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

  // Post-apply WebGPU preload state
  const [preloadingWebGpu, setPreloadingWebGpu] = useState(false);
  const [preloadError, setPreloadError] = useState<string | null>(null);

  // Retry-safe created provider cache across failed partial applies, keyed by provider fingerprint
  const createdProviderIdsRef = useRef<Record<string, string>>({});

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
  const localDaemonPreset = useMemo(() => getLocalDaemonPreset(daemonId), [daemonId]);
  const isLocalBrowserRelay = scope === "user" || localPlacement === "browser";
  const localInputBlocked =
    scope === "system" && isLocalBrowserRelay && !localDaemonPreset.supportsBrowserRelay;

  const effectiveLocalType: ProviderType = useMemo(() => {
    return daemonId === "ollama" && isLocalBrowserRelay
      ? "browser_ollama"
      : localDaemonPreset.providerType;
  }, [daemonId, isLocalBrowserRelay, localDaemonPreset.providerType]);

  const matchingLocalProviders = useMemo(() => {
    if (localInputBlocked) return [];
    return findMatchingExistingLocalProviders(
      store.providers,
      store.status,
      scope,
      daemonId,
      effectiveLocalType
    );
  }, [localInputBlocked, store.providers, store.status, scope, daemonId, effectiveLocalType]);

  const matchingExistingLocal = useMemo(
    () =>
      matchingLocalProviders.find((p) => p.id === selectedExistingLocalId) ??
      matchingLocalProviders[0] ??
      null,
    [matchingLocalProviders, selectedExistingLocalId]
  );

  const localExistingHealth = useMemo(() => {
    if (!matchingExistingLocal) return null;
    const override =
      reusedLocalProbeOverride?.providerId === matchingExistingLocal.id
        ? reusedLocalProbeOverride.probe
        : null;
    return evaluateExistingProviderHealth(matchingExistingLocal, store.status, override);
  }, [matchingExistingLocal, store.status, reusedLocalProbeOverride]);

  const cloudPreset = useMemo(() => getCloudProviderPreset(cloudPresetId), [cloudPresetId]);

  const matchingCloudProviders = useMemo(
    () =>
      findMatchingExistingCloudProviders(
        store.providers,
        store.status,
        scope,
        cloudPresetId
      ),
    [store.providers, store.status, scope, cloudPresetId]
  );

  const matchingExistingCloud = useMemo(
    () =>
      matchingCloudProviders.find((p) => p.id === selectedExistingCloudId) ??
      matchingCloudProviders[0] ??
      null,
    [matchingCloudProviders, selectedExistingCloudId]
  );

  const baseCloudExistingHealth = useMemo(() => {
    if (!matchingExistingCloud) return null;
    return evaluateExistingProviderHealth(matchingExistingCloud, store.status, null);
  }, [matchingExistingCloud, store.status]);

  const cloudExistingHealth = useMemo(() => {
    if (!matchingExistingCloud) return null;
    const override =
      reusedCloudProbeOverride?.providerId === matchingExistingCloud.id
        ? reusedCloudProbeOverride.probe
        : null;
    return evaluateExistingProviderHealth(matchingExistingCloud, store.status, override);
  }, [matchingExistingCloud, store.status, reusedCloudProbeOverride]);

  const allowCloudAuthRecovery = Boolean(
    isAuthRecoveryErrorCode(cloudExistingHealth?.errorCode) ||
      isAuthRecoveryErrorCode(baseCloudExistingHealth?.errorCode)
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

  const handleRecheckExistingLocal = async (target: LLMProvider) => {
    const reqId = ++localRecheckReqIdRef.current;
    setRecheckingExistingLocal(true);
    setApplyError(null);
    try {
      if (target.type === "browser_ollama") {
        relay?.ensureConnected();
        const url = target.base_url || "http://localhost:11434";
        const res = await probeBrowserOllama(url);
        if (reqId !== localRecheckReqIdRef.current) return;
        const chatModels = res.models.filter((m) => !m.is_embedding).map((m) => m.name);
        setReusedLocalProbeOverride({
          providerId: target.id,
          probe: {
            reachable: res.reachable,
            protocol: res.protocol,
            chatModels,
            modelsInfo: res.models,
            errorCode: res.error_code,
            error: res.error,
            needsCorsOrLnaSetup: res.needsCorsOrLnaSetup,
            corsConfirmed: res.corsConfirmed,
          },
        });
        await api
          .reportClientProbe(target.id, {
            reachable: res.reachable,
            protocol: res.protocol,
            models: res.models,
            error_code: res.error_code,
            error: res.error,
          })
          .catch(() => {});
        if (res.reachable && reqId === localRecheckReqIdRef.current) {
          await store.probe(target.id, { force: true }).catch(() => {});
        }
        return;
      }
      setReusedLocalProbeOverride((prev) =>
        prev?.providerId === target.id ? null : prev
      );
      await store.probe(target.id, { force: true });
    } catch (err: any) {
      if (reqId !== localRecheckReqIdRef.current) return;
      setReusedLocalProbeOverride({
        providerId: target.id,
        probe: {
          reachable: false,
          protocol: null,
          chatModels: [],
          modelsInfo: [],
          errorCode: "unknown",
          error: err?.message || "Connection check failed.",
        },
      });
    } finally {
      if (reqId === localRecheckReqIdRef.current) {
        setRecheckingExistingLocal(false);
      }
    }
  };

  const handleRecheckExistingCloud = async (target: LLMProvider) => {
    const reqId = ++cloudRecheckReqIdRef.current;
    setRecheckingExistingCloud(true);
    setApplyError(null);
    try {
      setReusedCloudProbeOverride((prev) =>
        prev?.providerId === target.id ? null : prev
      );
      await store.probe(target.id, { force: true });
    } catch (err: any) {
      if (reqId !== cloudRecheckReqIdRef.current) return;
      setReusedCloudProbeOverride({
        providerId: target.id,
        probe: {
          reachable: false,
          protocol: null,
          chatModels: [],
          modelsInfo: [],
          errorCode: "unknown",
          error: err?.message || "Connection check failed.",
        },
      });
    } finally {
      if (reqId === cloudRecheckReqIdRef.current) {
        setRecheckingExistingCloud(false);
      }
    }
  };

  useEffect(() => {
    if (
      step !== "connect_local" ||
      !reuseLocal ||
      localInputBlocked ||
      !matchingExistingLocal
    ) {
      return;
    }
    const state = localExistingHealth?.state;
    if (state !== "unknown" && state !== "unhealthy") return;
    const key = `local:${matchingExistingLocal.id}:${matchingExistingLocal.version}`;
    if (autoProbedKeysRef.current.has(key)) return;
    autoProbedKeysRef.current.add(key);
    void handleRecheckExistingLocal(matchingExistingLocal);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step, reuseLocal, localInputBlocked, matchingExistingLocal?.id, matchingExistingLocal?.version, localExistingHealth?.state]);

  useEffect(() => {
    if (step !== "connect_cloud" || !reuseCloud || !matchingExistingCloud) {
      return;
    }
    const state = cloudExistingHealth?.state;
    if (state !== "unknown" && state !== "unhealthy") return;
    if (
      state === "unhealthy" &&
      cloudExistingHealth?.errorCode === "browser_credential_missing"
    ) {
      return;
    }
    const key = `cloud:${matchingExistingCloud.id}:${matchingExistingCloud.version}`;
    if (autoProbedKeysRef.current.has(key)) return;
    autoProbedKeysRef.current.add(key);
    void handleRecheckExistingCloud(matchingExistingCloud);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step, reuseCloud, matchingExistingCloud?.id, matchingExistingCloud?.version, cloudExistingHealth?.state, cloudExistingHealth?.errorCode]);

  const handleTestLocal = async (): Promise<WizardConnectionSnapshot | null> => {
    const daemon = getLocalDaemonPreset(daemonId);
    const trimmedUrl = localUrl.trim();
    if (!trimmedUrl) return null;
    const reqId = ++localTestReqIdRef.current;
    setTestingLocal(true);
    setLocalProbe(null);
    setApplyError(null);

    try {
      if (effectiveLocalType === "browser_ollama") {
        relay?.ensureConnected();
        const res = await probeBrowserOllama(trimmedUrl);
        if (reqId !== localTestReqIdRef.current) return null;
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
          const snap: WizardConnectionSnapshot = {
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
          };
          setLocalSnapshot(snap);
          return snap;
        }
        return null;
      }

      if (scope === "system") {
        const candidates = buildDockerProbeCandidates(trimmedUrl);
        let firstProbe: ProbeBannerState | null = null;
        for (const cand of candidates) {
          const res = await api.probeProviderDraft({
            provider_id: reuseLocal ? matchingExistingLocal?.id ?? null : null,
            type: effectiveLocalType,
            base_url: cand,
            bearer_token: null,
          });
          if (reqId !== localTestReqIdRef.current) return null;
          const banner: ProbeBannerState = {
            reachable: res.reachable,
            protocol: res.protocol,
            chatModels: res.chat_models,
            modelsInfo: res.models,
            errorCode: res.error_code,
            error: res.error,
            dockerAutoSwitchedUrl: res.reachable && cand !== candidates[0] ? cand : null,
          };
          if (!firstProbe) {
            firstProbe = banner;
          }
          if (res.reachable) {
            if (cand !== trimmedUrl) {
              setLocalUrl(cand);
            }
            setLocalProbe(banner);
            const reused = Boolean(matchingExistingLocal && reuseLocal);
            if ((!cloudSelected || !cloudSnapshot) && effectiveLocalType === "openai_compat") {
              setPromptCacheTtl(
                reused && matchingExistingLocal
                  ? matchingExistingLocal.prompt_cache_ttl ?? "off"
                  : "off"
              );
            }
            const snap: WizardConnectionSnapshot = {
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
            };
            setLocalSnapshot(snap);
            return snap;
          }
        }
        if (firstProbe) {
          setLocalProbe(firstProbe);
        }
        return null;
      }

      // Profile BYOP remote OpenAI-compat URL
      const res = await api.probeProviderDraft({
        provider_id: reuseLocal ? matchingExistingLocal?.id ?? null : null,
        type: effectiveLocalType,
        base_url: trimmedUrl,
        bearer_token: null,
      });
      if (reqId !== localTestReqIdRef.current) return null;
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
        if ((!cloudSelected || !cloudSnapshot) && effectiveLocalType === "openai_compat") {
          setPromptCacheTtl(
            reused && matchingExistingLocal
              ? matchingExistingLocal.prompt_cache_ttl ?? "off"
              : "off"
          );
        }
        const snap: WizardConnectionSnapshot = {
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
        };
        setLocalSnapshot(snap);
        return snap;
      }
      return null;
    } catch (err: any) {
      if (reqId !== localTestReqIdRef.current) return null;
      setLocalProbe({
        reachable: false,
        protocol: null,
        chatModels: [],
        modelsInfo: [],
        errorCode: "unknown",
        error: err?.message || "Connection test failed.",
      });
      return null;
    } finally {
      if (reqId === localTestReqIdRef.current) {
        setTestingLocal(false);
      }
    }
  };

  const effectiveCloudStoreInBrowser =
    scope === "user" &&
    (credentialStoreMode === "browser_only" ||
      (credentialStoreMode !== "server_only" && cloudStoreInBrowser));

  const cloudKeyRequired =
    cloudPreset.providerType === "openrouter" ||
    cloudPreset.providerType === "nanogpt" ||
    (cloudPreset.providerType === "aihorde" && effectiveCloudStoreInBrowser);

  const handleTestCloud = async (): Promise<WizardConnectionSnapshot | null> => {
    const reused = Boolean(matchingExistingCloud && reuseCloud);
    const trimmedUrl =
      reused && matchingExistingCloud?.base_url
        ? matchingExistingCloud.base_url
        : cloudUrl.trim();
    if (!trimmedUrl) return null;
    const useBrowserForProbe =
      reused && matchingExistingCloud
        ? matchingExistingCloud.scope === "user" &&
          matchingExistingCloud.credential_storage === "browser"
        : effectiveCloudStoreInBrowser;

    const reqId = ++cloudTestReqIdRef.current;
    setTestingCloud(true);
    setCloudProbe(null);
    setApplyError(null);
    try {
      let res;
      if (useBrowserForProbe) {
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
      if (reqId !== cloudTestReqIdRef.current) return null;

      const banner: ProbeBannerState = {
        reachable: res.reachable,
        protocol: res.protocol,
        chatModels: res.chat_models,
        modelsInfo: res.models,
        errorCode: res.error_code,
        error: res.error,
      };
      setCloudProbe(banner);
      if (reused && matchingExistingCloud) {
        setReusedCloudProbeOverride({
          providerId: matchingExistingCloud.id,
          probe: banner,
        });
      }

      if (res.reachable) {
        setPromptCacheTtl(
          reused && matchingExistingCloud
            ? matchingExistingCloud.prompt_cache_ttl ?? "off"
            : "off"
        );
        const snap: WizardConnectionSnapshot = {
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
        };
        setCloudSnapshot(snap);
        return snap;
      }
      return null;
    } catch (err: any) {
      if (reqId !== cloudTestReqIdRef.current) return null;
      const failBanner: ProbeBannerState = {
        reachable: false,
        protocol: null,
        chatModels: [],
        modelsInfo: [],
        errorCode: "unknown",
        error: err?.message || "Connection test failed.",
      };
      setCloudProbe(failBanner);
      if (reused && matchingExistingCloud) {
        setReusedCloudProbeOverride({
          providerId: matchingExistingCloud.id,
          probe: failBanner,
        });
      }
      return null;
    } finally {
      if (reqId === cloudTestReqIdRef.current) {
        setTestingCloud(false);
      }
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

  const resolvedReusedLocalSnapshot = useMemo(() => {
    if (localInputBlocked || !reuseLocal || !matchingExistingLocal) return null;
    if (localExistingHealth?.state !== "healthy") return null;
    return buildSnapshotFromExistingProvider(matchingExistingLocal, localExistingHealth, {
      presetId: daemonId,
      isLocal: true,
    });
  }, [
    localInputBlocked,
    reuseLocal,
    matchingExistingLocal,
    localExistingHealth,
    daemonId,
  ]);

  const resolvedReusedCloudSnapshot = useMemo(() => {
    if (!reuseCloud || !matchingExistingCloud) return null;
    if (cloudExistingHealth?.state !== "healthy") return null;
    return buildSnapshotFromExistingProvider(matchingExistingCloud, cloudExistingHealth, {
      presetId: cloudPresetId,
      isLocal: false,
    });
  }, [
    reuseCloud,
    matchingExistingCloud,
    cloudExistingHealth,
    cloudPresetId,
  ]);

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

  const handleRecheckLocalModels = async (providerId?: string | null) => {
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
  };

  useEffect(() => {
    if (step !== "models") return;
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
        setActorModel(picked);
        if (assistantMode === "mirror") {
          setClerkModel(picked);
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
        setClerkModel(clerkSugs[0]?.modelId ?? effectiveLocalSnapshot.chatModels[0]);
      }
    }
    if (assistantMode === "hybrid_local" && !clerkModel) {
      const targetModels = effectiveLocalSnapshot
        ? effectiveLocalSnapshot.chatModels
        : healthyOllamaModels;
      const targetInfo = effectiveLocalSnapshot
        ? effectiveLocalSnapshot.modelsInfo
        : healthyOllamaModelsInfo;
      const targetType: ProviderType =
        effectiveLocalSnapshot?.providerType ?? selectedHealthyOllama?.type ?? "ollama";
      if (targetModels.length > 0) {
        const sugs = resolveCuratedSuggestions({
          providerType: targetType,
          presetId: effectiveLocalSnapshot?.presetId ?? "ollama",
          chatModels: targetModels,
          modelsInfo: targetInfo,
          role: "clerk",
        });
        setClerkModel(sugs[0]?.modelId ?? targetModels[0]);
      }
    }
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

  const canAdvanceCurrentStep = (() => {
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
  })();

  const handleNext = async () => {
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
  };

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
    const prov = healthyOllamaProviders.find((p) => p.id === nextId);
    if (!prov) return;
    const liveInfo = store.status[prov.id]?.result?.models;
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
      setClerkModel(sugs[0]?.modelId ?? chatModels[0] ?? "");
    }
  };

  const handleSelectAssistantMode = (nextMode: AssistantMode) => {
    setAssistantMode(nextMode);
    if (nextMode === "mirror") {
      setClerkModel(actorModel);
      return;
    }
    if (nextMode === "hybrid_local") {
      const targetModels = effectiveLocalSnapshot
        ? effectiveLocalSnapshot.chatModels
        : healthyOllamaModels;
      const targetInfo = effectiveLocalSnapshot
        ? effectiveLocalSnapshot.modelsInfo
        : healthyOllamaModelsInfo;
      const targetType: ProviderType =
        effectiveLocalSnapshot?.providerType ?? selectedHealthyOllama?.type ?? "ollama";
      const sugs = resolveCuratedSuggestions({
        providerType: targetType,
        presetId: effectiveLocalSnapshot?.presetId ?? "ollama",
        chatModels: targetModels,
        modelsInfo: targetInfo,
        role: "clerk",
      });
      setClerkModel(sugs[0]?.modelId ?? targetModels[0] ?? "");
      return;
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
      setClerkModel(sugs[0]?.modelId ?? actorSource.chatModels[0] ?? actorModel);
    }
  };

  const ensurePersistedProvider = async (
    kind: "local" | "cloud" | "webgpu",
    snap: WizardConnectionSnapshot,
    options?: { token?: string; storeInBrowser?: boolean; applyPromptCache?: boolean }
  ): Promise<string> => {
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
  };

  // Compute summary metadata for Step 4
  const activeActorSource = effectiveWebGpuSnapshot ?? effectiveCloudSnapshot ?? effectiveLocalSnapshot;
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

  const handleApply = async () => {
    if (!activeActorSource || !activeClerkSource) return;
    setApplying(true);
    setApplyError(null);
    try {
      const applyActorPromptCache =
        (actorType === "openrouter" || actorType === "openai_compat") &&
        isClaudeModelId(actorModel);
      let actorProviderId: string;
      if (zeroInstall) {
        actorProviderId = await ensurePersistedProvider("webgpu", activeActorSource);
      } else if (effectiveCloudSnapshot && activeActorSource === effectiveCloudSnapshot) {
        const cloudStoreInBrowserForApply =
          effectiveCloudSnapshot.reusedExisting &&
          matchingExistingCloud?.id === effectiveCloudSnapshot.providerId
            ? matchingExistingCloud.credential_storage === "browser"
            : effectiveCloudStoreInBrowser;
        actorProviderId = await ensurePersistedProvider("cloud", effectiveCloudSnapshot, {
          token: cloudToken,
          storeInBrowser: cloudStoreInBrowserForApply,
          applyPromptCache: applyActorPromptCache,
        });
      } else {
        actorProviderId = await ensurePersistedProvider("local", activeActorSource, {
          applyPromptCache: applyActorPromptCache,
        });
      }

      let clerkProviderId = actorProviderId;
      if (assistantMode !== "mirror") {
        if (activeClerkSource === effectiveLocalSnapshot && effectiveLocalSnapshot) {
          clerkProviderId = await ensurePersistedProvider("local", effectiveLocalSnapshot);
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
                cancelPendingLocalChecks();
                cancelPendingCloudChecks();
                setZeroInstall(false);
                setLocalSelected(false);
                setCloudSelected(true);
                setCloudPresetId("aihorde");
                setReuseCloud(true);
                setSelectedExistingCloudId(null);
                setReusedCloudProbeOverride(null);
                setCloudUrl("https://oai.stablehorde.net/v1");
                setCloudToken("");
                setCloudProbe(null);
                setCloudSnapshot(null);
                setPromptCacheTtl("off");
                setStep("connect_cloud");
              }}
              onFallbackCloud={() => {
                cancelPendingLocalChecks();
                cancelPendingCloudChecks();
                setZeroInstall(false);
                setLocalSelected(false);
                setCloudSelected(true);
                setCloudPresetId("openrouter");
                setReuseCloud(true);
                setSelectedExistingCloudId(null);
                setReusedCloudProbeOverride(null);
                setCloudUrl("https://openrouter.ai/api/v1");
                setCloudToken("");
                setCloudProbe(null);
                setCloudSnapshot(null);
                setPromptCacheTtl("off");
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
              matchingProviders={matchingLocalProviders}
              existingHealth={localExistingHealth}
              reuseExisting={reuseLocal}
              testing={testingLocal}
              recheckingExisting={recheckingExistingLocal}
              probeResult={localProbe}
              onSelectDaemon={handleSelectDaemon}
              onChangePlacement={handleChangePlacement}
              onChangeUrl={(nextUrl) => {
                cancelPendingLocalChecks();
                setLocalUrl(nextUrl);
                setLocalProbe(null);
                setLocalSnapshot(null);
                if (!cloudSelected || !cloudSnapshot) {
                  setPromptCacheTtl("off");
                }
              }}
              onChangeReuseExisting={(reuse) => {
                cancelPendingLocalChecks();
                setReuseLocal(reuse);
                setReusedLocalProbeOverride(null);
                setLocalProbe(null);
                setLocalSnapshot(null);
                if (reuse) {
                  setLocalUrl(matchingExistingLocal?.base_url || localDaemonPreset.defaultUrl);
                } else {
                  setLocalUrl("");
                }
                if (!cloudSelected || !cloudSnapshot) {
                  setPromptCacheTtl(
                    reuse && matchingExistingLocal && effectiveLocalType === "openai_compat"
                      ? matchingExistingLocal.prompt_cache_ttl ?? "off"
                      : "off"
                  );
                }
              }}
              onSelectExistingProvider={(id) => {
                cancelPendingLocalChecks();
                setSelectedExistingLocalId(id);
                setReusedLocalProbeOverride(null);
                setLocalProbe(null);
                setLocalSnapshot(null);
              }}
              onRecheckExisting={() => {
                if (matchingExistingLocal) {
                  void handleRecheckExistingLocal(matchingExistingLocal);
                }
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
              hasSavedBrowserVaultKey={Boolean(
                matchingExistingCloud &&
                  matchingExistingCloud.credential_storage === "browser" &&
                  getProviderCredential(relay?.currentUserId, matchingExistingCloud.id)
              )}
              matchingExisting={matchingExistingCloud}
              matchingProviders={matchingCloudProviders}
              existingHealth={cloudExistingHealth}
              allowAuthRecovery={allowCloudAuthRecovery}
              reuseExisting={reuseCloud}
              testing={testingCloud}
              recheckingExisting={recheckingExistingCloud}
              probeResult={cloudProbe}
              onSelectPreset={(id) => {
                const preset = getCloudProviderPreset(id);
                cancelPendingCloudChecks();
                setCloudPresetId(id);
                setReuseCloud(true);
                setSelectedExistingCloudId(null);
                setReusedCloudProbeOverride(null);
                setCloudUrl(preset.defaultUrl);
                setCloudToken("");
                setCloudProbe(null);
                setCloudSnapshot(null);
                setPromptCacheTtl("off");
              }}
              onChangeUrl={(nextUrl) => {
                cancelPendingCloudChecks();
                setCloudUrl(nextUrl);
                setCloudProbe(null);
                setCloudSnapshot(null);
                setPromptCacheTtl("off");
              }}
              onChangeToken={(nextToken) => {
                cancelPendingCloudChecks();
                setCloudToken(nextToken);
                setCloudProbe(null);
                setCloudSnapshot(null);
              }}
              onChangeStoreInBrowser={(val) => {
                cancelPendingCloudChecks();
                userTouchedStoreInBrowserRef.current = true;
                setCloudStoreInBrowser(val);
                setCloudProbe(null);
                setCloudSnapshot(null);
              }}
              onChangeReuseExisting={(reuse) => {
                cancelPendingCloudChecks();
                setReuseCloud(reuse);
                setReusedCloudProbeOverride(null);
                setCloudProbe(null);
                setCloudSnapshot(null);
                setCloudToken("");
                setCloudUrl(
                  reuse && matchingExistingCloud?.base_url
                    ? matchingExistingCloud.base_url
                    : cloudPreset.defaultUrl
                );
                setPromptCacheTtl(
                  reuse && matchingExistingCloud
                    ? matchingExistingCloud.prompt_cache_ttl ?? "off"
                    : "off"
                );
              }}
              onSelectExistingProvider={(id) => {
                cancelPendingCloudChecks();
                setSelectedExistingCloudId(id);
                setReusedCloudProbeOverride(null);
                setCloudProbe(null);
                setCloudSnapshot(null);
                setCloudToken("");
              }}
              onRecheckExisting={() => {
                if (matchingExistingCloud) {
                  void handleRecheckExistingCloud(matchingExistingCloud);
                }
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
              localSnapshot={effectiveLocalSnapshot}
              cloudSnapshot={effectiveCloudSnapshot}
              healthyOllamaProviders={healthyOllamaProviders}
              selectedHealthyOllamaId={selectedHealthyOllama?.id ?? null}
              healthyOllamaModels={healthyOllamaModels}
              healthyOllamaModelsInfo={healthyOllamaModelsInfo}
              actorModel={actorModel}
              clerkModel={clerkModel}
              assistantMode={assistantMode}
              clerkRunOnCpu={clerkRunOnCpu}
              promptCacheTtl={promptCacheTtl}
              recheckingLocal={recheckingLocal}
              onChangeActorModel={(m) => {
                setActorModel(m);
                if (assistantMode === "mirror") setClerkModel(m);
              }}
              onChangeClerkModel={setClerkModel}
              onChangeAssistantMode={handleSelectAssistantMode}
              onSelectHealthyOllamaId={handleSelectHealthyOllama}
              onChangeClerkRunOnCpu={setClerkRunOnCpu}
              onChangePromptCacheTtl={setPromptCacheTtl}
              onRecheckLocalModels={(id) => void handleRecheckLocalModels(id)}
              onAddLocalAssistant={() => {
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
              actorPromptCacheTtl={
                (actorType === "openrouter" || actorType === "openai_compat") &&
                isClaudeModelId(actorModel)
                  ? promptCacheTtl
                  : "off"
              }
              clerkMirrorsActor={assistantMode === "mirror"}
              clerkProviderLabel={activeClerkSource?.providerName ?? ""}
              clerkModel={clerkModel}
              clerkRunOnCpu={clerkRunOnCpu}
              dispatchMode={recommendedDispatch}
              hybridDispatchForcedSequential={
                Boolean(effectiveCloudSnapshot) &&
                assistantMode === "hybrid_local" &&
                recommendedDispatch === "sequential"
              }
              budgetPreset={BUDGET_PRESETS[budgetProfile]}
              budgetsCustomized={initialBudgetsCustomized}
              applyBudgets={applyBudgets}
              routingEnabled={routingEnabled}
              pauseRouting={pauseRouting}
              onChangeApplyBudgets={(val) => {
                userTouchedApplyBudgetsRef.current = true;
                setApplyBudgets(val);
              }}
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
              {step === "hosting" && (
                <button
                  type="button"
                  className="wizard-text-link"
                  onClick={onClose}
                  disabled={applying}
                >
                  Configure manually
                </button>
              )}
              {step === "connect_local" && cloudSelected && (
                <button
                  type="button"
                  className="wizard-text-link"
                  onClick={() => {
                    cancelPendingLocalChecks();
                    setLocalSkipped(true);
                    setLocalProbe(null);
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
              ) : (step === "connect_local" && testingLocal) ||
                (step === "connect_cloud" && testingCloud) ? (
                <>
                  <Loader2 size={14} className="spin" />
                  <span>Testing…</span>
                </>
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
