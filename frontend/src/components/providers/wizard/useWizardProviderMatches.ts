import { useEffect, useMemo } from "react";
import type {
  LLMProvider,
  ProviderModelInfo,
  ProviderType,
} from "../../../types";
import type { ProvidersStore } from "../ProvidersContext";
import {
  buildSnapshotFromExistingProvider,
  evaluateExistingProviderHealth,
  findHealthyOllamaProviders,
  findMatchingExistingCloudProviders,
  findMatchingExistingLocalProviders,
  getCloudProviderPreset,
  getLocalDaemonPreset,
  isAuthRecoveryErrorCode,
} from "./wizardPresets";
import type { ReusedProbeOverride } from "./wizardConnectionActions";
import type {
  CloudPresetId,
  LocalDaemonId,
  LocalPlacement,
  WizardScope,
} from "./wizardTypes";

export function useWizardProviderMatches(params: {
  store: ProvidersStore;
  scope: WizardScope;
  daemonId: LocalDaemonId;
  localPlacement: LocalPlacement;
  reuseLocal: boolean;
  selectedExistingLocalId: string | null;
  reusedLocalProbeOverride: ReusedProbeOverride | null;
  cloudPresetId: CloudPresetId;
  reuseCloud: boolean;
  selectedExistingCloudId: string | null;
  reusedCloudProbeOverride: ReusedProbeOverride | null;
  selectedHealthyOllamaId: string | null;
  setSelectedHealthyOllamaId: (id: string | null) => void;
}) {
  const {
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
  } = params;

  const localDaemonPreset = useMemo(() => getLocalDaemonPreset(daemonId), [daemonId]);
  const isLocalBrowserRelay = scope === "user" || localPlacement === "browser";
  const localInputBlocked =
    scope === "system" && isLocalBrowserRelay && !localDaemonPreset.supportsBrowserRelay;

  const effectiveLocalType: ProviderType = useMemo(
    () =>
      daemonId === "ollama" && isLocalBrowserRelay
        ? "browser_ollama"
        : localDaemonPreset.providerType,
    [daemonId, isLocalBrowserRelay, localDaemonPreset.providerType]
  );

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
    () => findMatchingExistingCloudProviders(store.providers, store.status, scope, cloudPresetId),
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

  const healthyOllamaProviders: LLMProvider[] = useMemo(
    () => findHealthyOllamaProviders(store.providers, store.status, scope),
    [store.providers, store.status, scope]
  );

  useEffect(() => {
    if (healthyOllamaProviders.length > 0 && !selectedHealthyOllamaId) {
      setSelectedHealthyOllamaId(healthyOllamaProviders[0].id);
    }
  }, [healthyOllamaProviders, selectedHealthyOllamaId, setSelectedHealthyOllamaId]);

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

  const resolvedReusedLocalSnapshot = useMemo(() => {
    if (localInputBlocked || !reuseLocal || !matchingExistingLocal) return null;
    if (localExistingHealth?.state !== "healthy") return null;
    return buildSnapshotFromExistingProvider(matchingExistingLocal, localExistingHealth, {
      presetId: daemonId,
      isLocal: true,
    });
  }, [localInputBlocked, reuseLocal, matchingExistingLocal, localExistingHealth, daemonId]);

  const resolvedReusedCloudSnapshot = useMemo(() => {
    if (!reuseCloud || !matchingExistingCloud) return null;
    if (cloudExistingHealth?.state !== "healthy") return null;
    return buildSnapshotFromExistingProvider(matchingExistingCloud, cloudExistingHealth, {
      presetId: cloudPresetId,
      isLocal: false,
    });
  }, [reuseCloud, matchingExistingCloud, cloudExistingHealth, cloudPresetId]);

  return {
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
  };
}
