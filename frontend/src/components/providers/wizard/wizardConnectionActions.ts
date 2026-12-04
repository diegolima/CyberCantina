import type React from "react";
import { api } from "../../../api";
import { getProviderCredential } from "../../../local/credentialVault";
import { probeBrowserOllama } from "../../../local/ollamaDriver";
import {
  probeRemoteProvider,
  type RemoteProviderDriverType,
} from "../../../local/remoteProviderDriver";
import type { WebGpuCapabilities } from "../../../local/types";
import type { LocalRelayContextValue } from "../../../providers/LocalRelayContext";
import type { LLMProvider, PromptCacheTtl, ProviderType } from "../../../types";
import type { ProvidersStore } from "../ProvidersContext";
import { resolveCuratedSuggestions } from "./curatedModelSuggestions";
import {
  buildDockerProbeCandidates,
  getCloudProviderPreset,
  getLocalDaemonPreset,
} from "./wizardPresets";
import type {
  AssistantMode,
  CloudPresetId,
  LocalDaemonId,
  ProbeBannerState,
  WizardConnectionSnapshot,
  WizardScope,
} from "./wizardTypes";

export interface ReusedProbeOverride {
  providerId: string;
  probe: ProbeBannerState;
}

export interface InitialModelsSelectionResult {
  actorModel: string;
  clerkModel: string;
  assistantMode: AssistantMode;
}

export function extractErrorMessage(err: unknown): string | null {
  if (err instanceof Error) return err.message || null;
  if (typeof err === "object" && err !== null && "message" in err) {
    const msg = (err as { message?: unknown }).message;
    if (typeof msg === "string" && msg.length > 0) return msg;
  }
  return null;
}

export function computeInitialModelsForSelection(params: {
  activeWebGpuSnap: WizardConnectionSnapshot | null;
  activeLocalSnap: WizardConnectionSnapshot | null;
  activeCloudSnap: WizardConnectionSnapshot | null;
  webgpuCapabilities: WebGpuCapabilities | null;
}): InitialModelsSelectionResult | null {
  const { activeWebGpuSnap, activeLocalSnap, activeCloudSnap, webgpuCapabilities } = params;
  const actorSource = activeCloudSnap ?? activeLocalSnap ?? activeWebGpuSnap;
  if (!actorSource) return null;

  const actorSugs = resolveCuratedSuggestions({
    providerType: actorSource.providerType,
    presetId: actorSource.presetId,
    chatModels: actorSource.chatModels,
    modelsInfo: actorSource.modelsInfo,
    role: "actor",
    webgpuCapabilities,
  });
  const pickedActor = actorSugs[0]?.modelId ?? actorSource.chatModels[0] ?? "";

  if (activeWebGpuSnap) {
    return {
      actorModel: pickedActor,
      assistantMode: "mirror",
      clerkModel: pickedActor,
    };
  }

  if (activeCloudSnap && activeLocalSnap) {
    // Explicit Dual Local + Cloud defaults to Hybrid
    const clerkSugs = resolveCuratedSuggestions({
      providerType: activeLocalSnap.providerType,
      presetId: activeLocalSnap.presetId,
      chatModels: activeLocalSnap.chatModels,
      modelsInfo: activeLocalSnap.modelsInfo,
      role: "clerk",
    });
    return {
      actorModel: pickedActor,
      assistantMode: "hybrid_local",
      clerkModel: clerkSugs[0]?.modelId ?? activeLocalSnap.chatModels[0] ?? "",
    };
  }

  if (activeCloudSnap) {
    if (activeCloudSnap.providerType === "aihorde") {
      return {
        actorModel: pickedActor,
        assistantMode: "mirror",
        clerkModel: pickedActor,
      };
    }
    const clerkSugs = resolveCuratedSuggestions({
      providerType: activeCloudSnap.providerType,
      presetId: activeCloudSnap.presetId,
      chatModels: activeCloudSnap.chatModels,
      modelsInfo: activeCloudSnap.modelsInfo,
      role: "clerk",
    });
    return {
      actorModel: pickedActor,
      assistantMode: "same_provider",
      clerkModel: clerkSugs[0]?.modelId ?? pickedActor,
    };
  }

  // Local only defaults to mirror to avoid single-GPU VRAM swaps
  return {
    actorModel: pickedActor,
    assistantMode: "mirror",
    clerkModel: pickedActor,
  };
}

export async function recheckExistingLocalProvider(params: {
  target: LLMProvider;
  reqId: number;
  isCurrentReq: (reqId: number) => boolean;
  relay: LocalRelayContextValue | null;
  store: ProvidersStore;
  setReusedLocalProbeOverride: React.Dispatch<React.SetStateAction<ReusedProbeOverride | null>>;
  setApplyError: (err: string | null) => void;
  setRecheckingExistingLocal: (val: boolean) => void;
}): Promise<void> {
  const {
    target,
    reqId,
    isCurrentReq,
    relay,
    store,
    setReusedLocalProbeOverride,
    setApplyError,
    setRecheckingExistingLocal,
  } = params;
  setRecheckingExistingLocal(true);
  setApplyError(null);
  try {
    if (target.type === "browser_ollama") {
      relay?.ensureConnected();
      const url = target.base_url || "http://localhost:11434";
      const res = await probeBrowserOllama(url);
      if (!isCurrentReq(reqId)) return;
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
      if (res.reachable && isCurrentReq(reqId)) {
        await store.probe(target.id, { force: true }).catch(() => {});
      }
      return;
    }
    setReusedLocalProbeOverride((prev) =>
      prev?.providerId === target.id ? null : prev
    );
    await store.probe(target.id, { force: true });
  } catch (err: unknown) {
    if (!isCurrentReq(reqId)) return;
    const message = extractErrorMessage(err);
    setReusedLocalProbeOverride({
      providerId: target.id,
      probe: {
        reachable: false,
        protocol: null,
        chatModels: [],
        modelsInfo: [],
        errorCode: "unknown",
        error: message || "Connection check failed.",
      },
    });
  } finally {
    if (isCurrentReq(reqId)) {
      setRecheckingExistingLocal(false);
    }
  }
}

export async function recheckExistingCloudProvider(params: {
  target: LLMProvider;
  reqId: number;
  isCurrentReq: (reqId: number) => boolean;
  store: ProvidersStore;
  setReusedCloudProbeOverride: React.Dispatch<React.SetStateAction<ReusedProbeOverride | null>>;
  setApplyError: (err: string | null) => void;
  setRecheckingExistingCloud: (val: boolean) => void;
}): Promise<void> {
  const {
    target,
    reqId,
    isCurrentReq,
    store,
    setReusedCloudProbeOverride,
    setApplyError,
    setRecheckingExistingCloud,
  } = params;
  setRecheckingExistingCloud(true);
  setApplyError(null);
  try {
    setReusedCloudProbeOverride((prev) =>
      prev?.providerId === target.id ? null : prev
    );
    await store.probe(target.id, { force: true });
  } catch (err: unknown) {
    if (!isCurrentReq(reqId)) return;
    const message = extractErrorMessage(err);
    setReusedCloudProbeOverride({
      providerId: target.id,
      probe: {
        reachable: false,
        protocol: null,
        chatModels: [],
        modelsInfo: [],
        errorCode: "unknown",
        error: message || "Connection check failed.",
      },
    });
  } finally {
    if (isCurrentReq(reqId)) {
      setRecheckingExistingCloud(false);
    }
  }
}

export async function testLocalConnection(params: {
  daemonId: LocalDaemonId;
  localUrl: string;
  effectiveLocalType: ProviderType;
  scope: WizardScope;
  reuseLocal: boolean;
  matchingExistingLocal: LLMProvider | null;
  cloudSelected: boolean;
  cloudSnapshot: WizardConnectionSnapshot | null;
  reqId: number;
  isCurrentReq: (reqId: number) => boolean;
  relay: LocalRelayContextValue | null;
  setTestingLocal: (val: boolean) => void;
  setLocalProbe: (val: ProbeBannerState | null) => void;
  setApplyError: (val: string | null) => void;
  setLocalUrl: (val: string) => void;
  setPromptCacheTtl: (val: PromptCacheTtl) => void;
  setLocalSnapshot: (val: WizardConnectionSnapshot | null) => void;
}): Promise<WizardConnectionSnapshot | null> {
  const {
    daemonId,
    localUrl,
    effectiveLocalType,
    scope,
    reuseLocal,
    matchingExistingLocal,
    cloudSelected,
    cloudSnapshot,
    reqId,
    isCurrentReq,
    relay,
    setTestingLocal,
    setLocalProbe,
    setApplyError,
    setLocalUrl,
    setPromptCacheTtl,
    setLocalSnapshot,
  } = params;
  const daemon = getLocalDaemonPreset(daemonId);
  const trimmedUrl = localUrl.trim();
  if (!trimmedUrl) return null;
  setTestingLocal(true);
  setLocalProbe(null);
  setApplyError(null);

  try {
    if (effectiveLocalType === "browser_ollama") {
      relay?.ensureConnected();
      const res = await probeBrowserOllama(trimmedUrl);
      if (!isCurrentReq(reqId)) return null;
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
        if (!isCurrentReq(reqId)) return null;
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
    if (!isCurrentReq(reqId)) return null;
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
  } catch (err: unknown) {
    if (!isCurrentReq(reqId)) return null;
    const message = extractErrorMessage(err);
    setLocalProbe({
      reachable: false,
      protocol: null,
      chatModels: [],
      modelsInfo: [],
      errorCode: "unknown",
      error: message || "Connection test failed.",
    });
    return null;
  } finally {
    if (isCurrentReq(reqId)) {
      setTestingLocal(false);
    }
  }
}

export async function testCloudConnection(params: {
  cloudPresetId: CloudPresetId;
  cloudUrl: string;
  cloudToken: string;
  effectiveCloudStoreInBrowser: boolean;
  reuseCloud: boolean;
  matchingExistingCloud: LLMProvider | null;
  reqId: number;
  isCurrentReq: (reqId: number) => boolean;
  relay: LocalRelayContextValue | null;
  setTestingCloud: (val: boolean) => void;
  setCloudProbe: (val: ProbeBannerState | null) => void;
  setReusedCloudProbeOverride: React.Dispatch<React.SetStateAction<ReusedProbeOverride | null>>;
  setApplyError: (val: string | null) => void;
  setPromptCacheTtl: (val: PromptCacheTtl) => void;
  setCloudSnapshot: (val: WizardConnectionSnapshot | null) => void;
}): Promise<WizardConnectionSnapshot | null> {
  const {
    cloudPresetId,
    cloudUrl,
    cloudToken,
    effectiveCloudStoreInBrowser,
    reuseCloud,
    matchingExistingCloud,
    reqId,
    isCurrentReq,
    relay,
    setTestingCloud,
    setCloudProbe,
    setReusedCloudProbeOverride,
    setApplyError,
    setPromptCacheTtl,
    setCloudSnapshot,
  } = params;
  const cloudPreset = getCloudProviderPreset(cloudPresetId);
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
    if (!isCurrentReq(reqId)) return null;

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
  } catch (err: unknown) {
    if (!isCurrentReq(reqId)) return null;
    const message = extractErrorMessage(err);
    const failBanner: ProbeBannerState = {
      reachable: false,
      protocol: null,
      chatModels: [],
      modelsInfo: [],
      errorCode: "unknown",
      error: message || "Connection test failed.",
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
    if (isCurrentReq(reqId)) {
      setTestingCloud(false);
    }
  }
}
