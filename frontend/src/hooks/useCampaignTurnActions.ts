import { useCallback, useEffect, useRef, useState } from "react";
import { api, streamCampaignTurn } from "../api";
import { extractClientNarratorGuidance, PROSE_GUIDANCE_MAX_CHARS } from "../utils/mentions";
import { formatTurnStreamError } from "../utils/gmErrorHelpers";
import {
  applyFastTravelHop,
  applyPhase5TurnDelta,
  applyProvisionalTurnSaved,
  patchTurnBookmarkInBundle,
  preserveProseVarietySummary,
} from "../utils/turnDelta";
import {
  applyPhase3AgentUpdate,
  applyPhase5AgentUpdate,
  applyPhase5ArbitrationStart,
  applyPhase5CompleteProgress,
  applyPhase5StartProgress,
  buildPhase3StartProgress,
} from "../utils/turnStreamProgress";
import {
  applyFastTravelFallthroughState,
  buildInitialLiveStreamState,
  buildTurnSubmitPayload,
  resolveTurnMessageAndGuidance,
} from "../utils/turnSubmitPayload";
import type {
  CampaignMajorEventUpdatePayload,
  CampaignRoutingMode,
  CampaignStateBundle,
  CampaignStreamError,
  CampaignTurnSendOptions,
  CampaignTurnSendOutcome,
  CampaignWorldSettings,
  CampaignWorldSettingsPatch,
  CharacterObjectiveOverridePayload,
  CreateNpcPartyPayload,
  ItemEquipActionPayload,
  LiveStreamState,
  LocationContainer,
  LocationEdge,
  LocationLoreNodeDraft,
  LocationNode,
  LocationProp,
  LocationOverrideOptions,
  MemoryShard,
  PersonaItemActionPayload,
  Phase3TurnProgress,
  Phase4TurnProgress,
  PhysicalStateOverridePayload,
  TurnBookmarkUpdatePayload,
  TurnNodeRecord,
  TurnSubtreeDeleteOptions,
  WorldLoreNodeDraft,
  WorldRecord,
} from "../types";

export interface UseCampaignTurnActionsParams {
  bundle: CampaignStateBundle | null;
  setBundle: React.Dispatch<React.SetStateAction<CampaignStateBundle | null>>;
  setCampaignWorld: React.Dispatch<React.SetStateAction<WorldRecord | null>>;
  onPatchLoadedTurn?: (turn: TurnNodeRecord) => void;
}

export function useCampaignTurnActions({
  bundle,
  setBundle,
  setCampaignWorld,
  onPatchLoadedTurn,
}: UseCampaignTurnActionsParams) {
  const [isStreaming, setIsStreaming] = useState(false);
  const [phase3Progress, setPhase3Progress] = useState<Phase3TurnProgress | null>(null);
  const [isPhase4Running, setIsPhase4Running] = useState(false);
  const [phase4ProgressByTurn, setPhase4ProgressByTurn] = useState<
    Record<string, Phase4TurnProgress>
  >({});
  const [streamError, setStreamError] = useState<CampaignStreamError | null>(null);
  const [pendingLocationOverrideId, setPendingLocationOverrideId] = useState<
    string | null
  >(null);
  const [liveStream, setLiveStream] = useState<LiveStreamState | null>(null);
  const streamAbortRef = useRef<AbortController | null>(null);
  const hasTurnSavedRef = useRef<boolean>(false);
  const savedTurnIdRef = useRef<string | null>(null);

  const activeCampaignId = bundle?.campaign.id ?? null;
  const campaignIdRef = useRef<string | null>(activeCampaignId);
  campaignIdRef.current = activeCampaignId;
  const prevCampaignIdRef = useRef<string | null>(activeCampaignId);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const applyBundle = useCallback(
    (next: CampaignStateBundle) =>
      setBundle((prev) => preserveProseVarietySummary(prev, next)),
    [setBundle]
  );

  useEffect(() => {
    if (prevCampaignIdRef.current !== activeCampaignId) {
      prevCampaignIdRef.current = activeCampaignId;
      hasTurnSavedRef.current = false;
      savedTurnIdRef.current = null;
      setIsStreaming(false);
      setPhase3Progress(null);
      setIsPhase4Running(false);
      setPhase4ProgressByTurn({});
      setStreamError(null);
      setPendingLocationOverrideId(null);
      setLiveStream(null);
    }
    return () => {
      if (streamAbortRef.current && !hasTurnSavedRef.current) {
        streamAbortRef.current.abort();
      }
      streamAbortRef.current = null;
    };
  }, [activeCampaignId]);

  const stopTurnStream = useCallback(() => {
    if (!streamAbortRef.current || hasTurnSavedRef.current) return;
    streamAbortRef.current.abort();
    streamAbortRef.current = null;
  }, []);

  const dismissStreamError = useCallback(() => {
    setStreamError(null);
  }, []);

  const handleSendTurn = async (
    opts: CampaignTurnSendOptions
  ): Promise<CampaignTurnSendOutcome> => {
    if (!bundle) return "completed";
    if (streamAbortRef.current && !hasTurnSavedRef.current) {
      streamAbortRef.current.abort();
    }
    const submittedCampaignId = bundle.campaign.id;
    const controller = new AbortController();
    streamAbortRef.current = controller;
    hasTurnSavedRef.current = false;
    savedTurnIdRef.current = null;
    let turnSaved = false;
    let savedTurnId: string | null = null;
    let streamErrorOccurred = false;
    const isForActiveCampaign = () =>
      mountedRef.current && campaignIdRef.current === submittedCampaignId;
    const isPreSaveActive = () =>
      isForActiveCampaign() && !controller.signal.aborted;

    setIsStreaming(true);
    setStreamError(null);
    setPhase3Progress(null);
    const { cleanUserMessage, effectiveProseGuidance } =
      resolveTurnMessageAndGuidance(
        opts.userMessage,
        opts.proseGuidance,
        PROSE_GUIDANCE_MAX_CHARS,
        extractClientNarratorGuidance
      );

    setLiveStream(
      buildInitialLiveStreamState({
        opts,
        bundle,
        cleanUserMessage,
        effectiveProseGuidance,
      })
    );

    try {
      await streamCampaignTurn(
        submittedCampaignId,
        buildTurnSubmitPayload(
          opts,
          bundle.campaign.active_leaf_turn_id,
          pendingLocationOverrideId,
          effectiveProseGuidance
        ),
        {
          onFastTravelHop: (data) => {
            if (!isPreSaveActive()) return;
            setBundle((prev) => applyFastTravelHop(prev, data.turn));
          },
          onFastTravelFallthrough: (data) => {
            if (!isPreSaveActive()) return;
            setLiveStream((prev) =>
              applyFastTravelFallthroughState(prev, data.user_message)
            );
          },
          onChoicesAdjusted: (data) => {
            console.warn(
              "Director choices adjusted - dropped characters:",
              data.dropped_character_ids
            );
          },
          onRoutingDecision: (decision) => {
            if (!isPreSaveActive()) return;
            setLiveStream((prev) =>
              prev ? { ...prev, routingDecision: decision } : null
            );
          },
          onPhase1Complete: (data) => {
            if (!isPreSaveActive()) return;
            setLiveStream((prev) =>
              prev
                ? {
                    ...prev,
                    preTurn: data.pre_turn,
                    proseGuidance:
                      data.pre_turn?.prose_guidance ?? prev.proseGuidance ?? null,
                    recalledItems: data.recalled_items,
                    isNarrator:
                      prev.isNarrator ||
                      data.pre_turn?.active_speaker_id === "__narrator__",
                    isSolo:
                      !prev.isNarrator &&
                      data.pre_turn?.active_speaker_id === "__solo__",
                    phaseStatus: "Phase 2: Scoped RAG & Context Resolved...",
                  }
                : null
            );
          },
          onPhase3Start: (data) => {
            if (!isPreSaveActive()) return;
            setPhase3Progress(buildPhase3StartProgress(data));
            setLiveStream((prev) =>
              prev
                ? {
                    ...prev,
                    phaseStatus: `Phase 3: Multi-Cognition Swarm (${data.dispatch_mode || "sequential"})...`,
                  }
                : null
            );
          },
          onPhase3AgentStart: (data) => {
            if (!isPreSaveActive()) return;
            setPhase3Progress((prev) =>
              applyPhase3AgentUpdate(prev, data, "thinking")
            );
          },
          onPhase3AgentComplete: (data) => {
            if (!isPreSaveActive()) return;
            setPhase3Progress((prev) =>
              applyPhase3AgentUpdate(prev, data, "completed")
            );
          },
          onPhase3AgentError: (data) => {
            if (!isPreSaveActive()) return;
            setPhase3Progress((prev) =>
              applyPhase3AgentUpdate(prev, data, "failed")
            );
          },
          onPhase3Complete: (_data) => {
            if (!isPreSaveActive()) return;
            setPhase3Progress((prev) => (prev ? { ...prev, isComplete: true } : null));
            setLiveStream((prev) =>
              prev
                ? {
                    ...prev,
                    phaseStatus: "Phase 4: Streaming Narrative Prose...",
                  }
                : null
            );
          },
          onCognitionDelta: (rawBuffer) => {
            if (!isPreSaveActive()) return;
            setLiveStream((prev) =>
              prev ? { ...prev, cognitionRaw: rawBuffer } : null
            );
          },
          onCognitionComplete: (cognition) => {
            if (!isPreSaveActive()) return;
            setLiveStream((prev) =>
              prev ? { ...prev, cognitionParsed: cognition } : null
            );
          },
          onProseDelta: (delta) => {
            if (!isPreSaveActive()) return;
            setLiveStream((prev) =>
              prev ? { ...prev, proseText: prev.proseText + delta } : null
            );
          },
          onTurnSaved: (savedTurn) => {
            turnSaved = true;
            savedTurnId = savedTurn.id;
            if (!isPreSaveActive()) return;
            hasTurnSavedRef.current = true;
            savedTurnIdRef.current = savedTurn.id;
            if (!opts.fastTravelTargetLocationId) {
              setPendingLocationOverrideId(null);
            }
            setBundle((prev) => applyProvisionalTurnSaved(prev, savedTurn));
            setLiveStream(null);
            setPhase3Progress(null);
            setIsStreaming(false);
            setIsPhase4Running(true);
          },
          onPhase5Start: (data) => {
            if (!isForActiveCampaign()) return;
            setIsPhase4Running(true);
            setPhase4ProgressByTurn((prev) => applyPhase5StartProgress(prev, data));
          },
          onPhase5AgentStart: (data) => {
            if (!isForActiveCampaign()) return;
            setPhase4ProgressByTurn((prev) =>
              applyPhase5AgentUpdate(prev, data, "running")
            );
          },
          onPhase5AgentComplete: (data) => {
            if (!isForActiveCampaign()) return;
            setPhase4ProgressByTurn((prev) =>
              applyPhase5AgentUpdate(prev, data, "completed")
            );
          },
          onPhase5AgentError: (data) => {
            if (!isForActiveCampaign()) return;
            setPhase4ProgressByTurn((prev) =>
              applyPhase5AgentUpdate(prev, data, "failed")
            );
          },
          onPhase5ArbitrationStart: (data) => {
            if (!isForActiveCampaign()) return;
            setPhase4ProgressByTurn((prev) =>
              applyPhase5ArbitrationStart(prev, data)
            );
          },
          onPhase5Complete: async (data) => {
            if (!isForActiveCampaign()) return;
            setIsPhase4Running(false);
            setPhase4ProgressByTurn((prev) =>
              applyPhase5CompleteProgress(prev, data.turn.id)
            );
            if (!opts.fastTravelTargetLocationId) {
              setPendingLocationOverrideId(null);
            }
            if (data.state_delta) {
              const delta = data.state_delta;
              setBundle((prev) => applyPhase5TurnDelta(prev, delta) ?? prev);
            } else if (data.state_bundle) {
              applyBundle(data.state_bundle);
            }
            const worldId =
              data.state_delta?.campaign.world_id ??
              data.state_bundle?.campaign.world_id;
            if (worldId) {
              try {
                const updatedWorld = await api.getWorld(worldId);
                if (!isForActiveCampaign()) return;
                setCampaignWorld(updatedWorld);
              } catch (err) {
                console.warn("Failed to refresh world state after Phase 5:", err);
                if (isForActiveCampaign()) {
                  setStreamError({
                    kind: "action",
                    message: "Turn saved, but refreshing the world view failed.",
                    retryable: false,
                  });
                }
              }
            }
          },
          onError: (err) => {
            streamErrorOccurred = true;
            if (!isPreSaveActive() && !turnSaved) return;
            if (!isForActiveCampaign()) return;
            setStreamError({
              kind: turnSaved ? "turn_post_save" : "turn_pre_save",
              message: err,
              retryable: turnSaved ? Boolean(savedTurnId) : true,
              failedTurnOpts: turnSaved ? null : opts,
              failedTurnId: turnSaved ? savedTurnId : null,
            });
          },
        },
        controller.signal
      );
      if (controller.signal.aborted) {
        return "aborted";
      }
      if (streamErrorOccurred) {
        return turnSaved ? "failed_post_save" : "failed_pre_save";
      }
      return "completed";
    } catch (err) {
      if (
        controller.signal.aborted ||
        (err instanceof Error && err.name === "AbortError")
      ) {
        return "aborted";
      }
      if (isForActiveCampaign()) {
        setStreamError({
          kind: turnSaved ? "turn_post_save" : "turn_pre_save",
          message: formatTurnStreamError(err),
          retryable: turnSaved ? Boolean(savedTurnId) : true,
          failedTurnOpts: turnSaved ? null : opts,
          failedTurnId: turnSaved ? savedTurnId : null,
        });
      }
      return turnSaved ? "failed_post_save" : "failed_pre_save";
    } finally {
      if (streamAbortRef.current === controller) {
        streamAbortRef.current = null;
      }
      if (isForActiveCampaign()) {
        setIsStreaming(false);
        setIsPhase4Running(false);
        setPhase3Progress(null);
        setLiveStream(null);
      }
    }
  };

  const handleOverrideLocation = async (
    locationId: string,
    options?: LocationOverrideOptions
  ) => {
    if (!bundle || isStreaming || isPhase4Running) return;
    const reqCampaignId = bundle.campaign.id;
    const updated = await api.overrideLocation(
      reqCampaignId,
      locationId,
      options
    );
    if (!mountedRef.current || campaignIdRef.current !== reqCampaignId) return;
    applyBundle(updated);
    setPendingLocationOverrideId(locationId);
  };

  const runCampaignAction = async (
    action: (campaignId: string) => Promise<CampaignStateBundle>
  ) => {
    if (!bundle || isStreaming || isPhase4Running) return;
    const reqCampaignId = bundle.campaign.id;
    try {
      const updated = await action(reqCampaignId);
      if (!mountedRef.current || campaignIdRef.current !== reqCampaignId) return;
      applyBundle(updated);
    } catch (err) {
      if (mountedRef.current && campaignIdRef.current === reqCampaignId) {
        setStreamError({
          kind: "action",
          message: err instanceof Error ? err.message : String(err),
          retryable: false,
        });
      }
      throw err;
    }
  };

  const handleOverrideCharacterLocation = (
    characterId: string,
    locationId: string
  ) =>
    runCampaignAction((cid) =>
      api.overrideCharacterLocation(cid, characterId, locationId)
    );

  const handleOverridePartyLocation = (
    partyId: string,
    locationId: string
  ) =>
    runCampaignAction((cid) =>
      api.overridePartyLocation(cid, partyId, locationId)
    );

  const handleOverrideCharacterPhysicalState = (
    characterId: string,
    payload: PhysicalStateOverridePayload
  ) =>
    runCampaignAction((cid) =>
      api.overrideCharacterPhysicalState(cid, characterId, payload)
    );

  const handleOverrideCharacterObjective = (
    characterId: string,
    payload: CharacterObjectiveOverridePayload
  ) =>
    runCampaignAction((cid) =>
      api.overrideCharacterObjective(cid, characterId, payload)
    );

  const handleOverridePlayerPhysicalState = (
    payload: PhysicalStateOverridePayload
  ) =>
    runCampaignAction((cid) => api.overridePlayerPhysicalState(cid, payload));

  const handleCreateNpcParty = (payload: CreateNpcPartyPayload) =>
    runCampaignAction((cid) => api.createNpcParty(cid, payload));

  const handleDisbandParty = (partyId: string) =>
    runCampaignAction((cid) => api.disbandParty(cid, partyId));

  const applyBundleForCampaign = useCallback(
    (reqCampaignId: string, next: CampaignStateBundle) => {
      if (!mountedRef.current || campaignIdRef.current !== reqCampaignId) return;
      applyBundle(next);
    },
    [applyBundle]
  );

  const handlePatchPartyMovementPlan = async (
    partyId: string,
    payload: import("../types").MovementPlanUpdatePayload
  ) => {
    if (!bundle) {
      throw new Error("Campaign state is unavailable.");
    }
    if (isStreaming || isPhase4Running) {
      throw new Error("Wait for the active turn to finish before updating movement routes.");
    }
    const reqCampaignId = bundle.campaign.id;
    try {
      const updated = await api.patchPartyMovementPlan(
        reqCampaignId,
        partyId,
        payload
      );
      applyBundleForCampaign(reqCampaignId, updated);
    } catch (err) {
      if (mountedRef.current && campaignIdRef.current === reqCampaignId) {
        setStreamError({
          kind: "action",
          message: err instanceof Error ? err.message : String(err),
          retryable: false,
        });
      }
      throw err;
    }
  };

  const handlePatchCharacterMovementPlan = async (
    characterId: string,
    payload: import("../types").MovementPlanUpdatePayload
  ) => {
    if (!bundle) {
      throw new Error("Campaign state is unavailable.");
    }
    if (isStreaming || isPhase4Running) {
      throw new Error("Wait for the active turn to finish before updating movement routes.");
    }
    const reqCampaignId = bundle.campaign.id;
    try {
      const updated = await api.patchCharacterMovementPlan(
        reqCampaignId,
        characterId,
        payload
      );
      applyBundleForCampaign(reqCampaignId, updated);
    } catch (err) {
      if (mountedRef.current && campaignIdRef.current === reqCampaignId) {
        setStreamError({
          kind: "action",
          message: err instanceof Error ? err.message : String(err),
          retryable: false,
        });
      }
      throw err;
    }
  };

  const handleUpdateCampaignWorldSettings = async (
    worldSettings: CampaignWorldSettingsPatch
  ) => {
    if (!bundle || isStreaming || isPhase4Running) return;
    const reqCampaignId = bundle.campaign.id;
    applyBundleForCampaign(reqCampaignId, await api.updateWorldSettings(reqCampaignId, worldSettings));
  };

  const handleUpdateCampaignRoutingMode = useCallback(
    async (
      routingMode: CampaignRoutingMode,
      pinnedRuleId?: string | null
    ) => {
      if (!bundle || isStreaming || isPhase4Running) return;
      const reqCampaignId = bundle.campaign.id;
      const nextWorldSettings: CampaignWorldSettings = {
        describe_on_first_visit:
          bundle.campaign.world_settings?.describe_on_first_visit ?? false,
        ...bundle.campaign.world_settings,
        routing_mode: routingMode,
        pinned_routing_rule_id:
          routingMode === "pinned" ? pinnedRuleId ?? null : null,
      };
      applyBundleForCampaign(reqCampaignId, await api.updateWorldSettings(reqCampaignId, nextWorldSettings));
    },
    [applyBundleForCampaign, bundle, isPhase4Running, isStreaming]
  );

  const handleToggleItemEquip = async (payload: ItemEquipActionPayload) => {
    if (!bundle || isStreaming || isPhase4Running) return;
    const reqCampaignId = bundle.campaign.id;
    try {
      applyBundleForCampaign(reqCampaignId, await api.toggleItemEquip(reqCampaignId, payload));
    } catch (err) {
      console.error("Failed to manage item equipment/inventory:", err);
      if (payload.action === "update" || payload.action === "add") {
        throw err;
      }
    }
  };

  const handleMutatePersonaItem = async (payload: PersonaItemActionPayload) => {
    if (!bundle || isStreaming || isPhase4Running) return;
    const reqCampaignId = bundle.campaign.id;
    try {
      applyBundleForCampaign(reqCampaignId, await api.mutateCampaignPersonaItem(reqCampaignId, payload));
    } catch (err) {
      console.error("Failed to manage persona inventory:", err);
      throw err;
    }
  };

  const handleUpdateCampaignMemories = async (
    characterId: string,
    memoryShards: MemoryShard[]
  ) => {
    if (!bundle || isStreaming || isPhase4Running) return;
    const reqCampaignId = bundle.campaign.id;
    try {
      applyBundleForCampaign(
        reqCampaignId,
        await api.updateCampaignCharacterMemories(reqCampaignId, characterId, memoryShards)
      );
    } catch (err) {
      console.error("Failed to update campaign character memories:", err);
      throw err;
    }
  };

  const execBundleAction = async (
    action: (campaignId: string) => Promise<CampaignStateBundle>
  ) => {
    if (!bundle || isStreaming || isPhase4Running) return;
    const reqCampaignId = bundle.campaign.id;
    applyBundleForCampaign(reqCampaignId, await action(reqCampaignId));
  };

  const handleSaveCampaignWorldLore = (loreNodes: WorldLoreNodeDraft[]) =>
    execBundleAction((cid) => api.updateCampaignWorldLore(cid, loreNodes));
  const handleToggleCampaignLoreReveal = (loreId: string, revealed: boolean) =>
    execBundleAction((cid) => api.toggleCampaignLoreReveal(cid, loreId, revealed));
  const handleToggleCampaignEdgeReveal = (edgeId: string, revealed: boolean) =>
    execBundleAction((cid) => api.toggleCampaignEdgeReveal(cid, edgeId, revealed));
  const handleUpdateCampaignMajorEvent = (turnId: string, payload: CampaignMajorEventUpdatePayload) =>
    execBundleAction((cid) => api.updateCampaignMajorEvent(cid, turnId, payload));
  const handleDeleteCampaignMajorEvent = (turnId: string) =>
    execBundleAction((cid) => api.deleteCampaignMajorEvent(cid, turnId));
  const handleSaveCampaignLocationLore = (locationId: string, loreNodes: LocationLoreNodeDraft[]) =>
    execBundleAction((cid) => api.updateCampaignLocationLore(cid, locationId, loreNodes));
  const handleSaveCampaignContainerLore = (containerId: string, loreNodes: LocationLoreNodeDraft[]) =>
    execBundleAction((cid) => api.updateCampaignContainerLore(cid, containerId, loreNodes));
  const handleSaveCampaignLocationProps = (locationId: string, props: LocationProp[]) =>
    execBundleAction((cid) => api.updateCampaignLocationProps(cid, locationId, props));
  const handleToggleCampaignPropReveal = (propId: string, revealed: boolean) =>
    execBundleAction((cid) => api.toggleCampaignPropReveal(cid, propId, revealed));
  const handleTransferCampaignProp = (propId: string, holderId: string) =>
    execBundleAction((cid) => api.transferCampaignProp(cid, propId, holderId));
  const handleSaveCampaignMap = (payload: {
    containers: LocationContainer[];
    locations: LocationNode[];
    edges: LocationEdge[];
  }) => execBundleAction((cid) => api.updateCampaignMap(cid, payload));

  const handleCheckoutTurn = async (turnId: string) => {
    if (!bundle || isStreaming || isPhase4Running) return;
    const reqCampaignId = bundle.campaign.id;
    setPendingLocationOverrideId(null);
    const updated = await api.checkoutBranch(reqCampaignId, turnId);
    if (!mountedRef.current || campaignIdRef.current !== reqCampaignId) return;
    applyBundle(updated);
  };

  const handleDeleteLastTurn = async () => {
    if (!bundle || isStreaming || isPhase4Running) return;
    const reqCampaignId = bundle.campaign.id;
    setStreamError(null);
    setPendingLocationOverrideId(null);
    const updated = await api.deleteLastTurn(reqCampaignId);
    if (!mountedRef.current || campaignIdRef.current !== reqCampaignId) return;
    applyBundle(updated);
    const updatedWorld = await api.getWorld(updated.campaign.world_id);
    if (!mountedRef.current || campaignIdRef.current !== reqCampaignId) return;
    setCampaignWorld(updatedWorld);
  };

  const handleDeleteTurnSubtree = async (turnId: string, options?: Omit<TurnSubtreeDeleteOptions, "signal">): Promise<CampaignStateBundle | undefined> => {
    if (!bundle || isStreaming || isPhase4Running) return undefined;
    const reqCampaignId = bundle.campaign.id;
    setStreamError(null);
    setPendingLocationOverrideId(null);
    const updated = await api.deleteTurnSubtree(reqCampaignId, turnId, options);
    if (!mountedRef.current || campaignIdRef.current !== reqCampaignId) return updated;
    applyBundle(updated);
    const updatedWorld = await api.getWorld(updated.campaign.world_id);
    if (!mountedRef.current || campaignIdRef.current !== reqCampaignId) return updated;
    setCampaignWorld(updatedWorld);
    return updated;
  };

  const handleUpdateTurnBookmark = async (
    turnId: string,
    payload: TurnBookmarkUpdatePayload
  ): Promise<TurnNodeRecord | null> => {
    if (!bundle) return null;
    const reqCampaignId = bundle.campaign.id;
    const updated = await api.updateTurnBookmark(
      reqCampaignId,
      turnId,
      payload
    );
    if (!mountedRef.current || campaignIdRef.current !== reqCampaignId) return updated;
    setBundle((prev) => patchTurnBookmarkInBundle(prev, updated));
    onPatchLoadedTurn?.(updated);
    return updated;
  };

  const handleSummarizeTurnForBookmark = async (
    turnId: string,
    signal?: AbortSignal
  ): Promise<string> => {
    if (!bundle) {
      throw new Error("No active campaign");
    }
    const res = await api.summarizeTurnForBookmark(
      bundle.campaign.id,
      turnId,
      signal
    );
    return res.summary;
  };

  const handleRetryPhase5 = useCallback(
    async (turnId: string): Promise<void> => {
      if (!bundle || isStreaming || isPhase4Running) return;
      const reqCampaignId = bundle.campaign.id;
      setIsPhase4Running(true);
      setStreamError(null);
      try {
        const updated = await api.retryTurnPhase5(reqCampaignId, turnId);
        if (!mountedRef.current || campaignIdRef.current !== reqCampaignId) return;
        applyBundle(updated);
        const updatedWorld = await api.getWorld(updated.campaign.world_id);
        if (!mountedRef.current || campaignIdRef.current !== reqCampaignId) return;
        setCampaignWorld(updatedWorld);
      } catch (err) {
        if (mountedRef.current && campaignIdRef.current === reqCampaignId) {
          setStreamError({
            kind: "turn_post_save",
            message: err instanceof Error ? err.message : String(err),
            retryable: true,
            failedTurnId: turnId,
          });
        }
      } finally {
        if (mountedRef.current && campaignIdRef.current === reqCampaignId) {
          setIsPhase4Running(false);
        }
      }
    },
    [applyBundle, bundle, isPhase4Running, isStreaming, setCampaignWorld]
  );

  return {
    isStreaming,
    phase3Progress,
    isPhase4Running,
    phase4ProgressByTurn,
    streamError,
    setStreamError,
    dismissStreamError,
    stopTurnStream,
    pendingLocationOverrideId,
    setPendingLocationOverrideId,
    liveStream,
    handleSendTurn,
    handleRetryPhase5,
    handleOverrideLocation,
    handleOverrideCharacterLocation,
    handleOverridePartyLocation,
    handleOverrideCharacterPhysicalState,
    handleOverrideCharacterObjective,
    handleOverridePlayerPhysicalState,
    handleCreateNpcParty,
    handleDisbandParty,
    handlePatchPartyMovementPlan,
    handlePatchCharacterMovementPlan,
    handleUpdateCampaignWorldSettings,
    handleUpdateCampaignRoutingMode,
    handleToggleItemEquip,
    handleMutatePersonaItem,
    handleUpdateCampaignMemories,
    handleSaveCampaignWorldLore,
    handleToggleCampaignLoreReveal,
    handleToggleCampaignEdgeReveal,
    handleUpdateCampaignMajorEvent,
    handleDeleteCampaignMajorEvent,
    handleSaveCampaignLocationLore,
    handleSaveCampaignContainerLore,
    handleSaveCampaignLocationProps,
    handleToggleCampaignPropReveal,
    handleTransferCampaignProp,
    handleSaveCampaignMap,
    handleCheckoutTurn,
    handleDeleteLastTurn,
    handleDeleteTurnSubtree,
    handleUpdateTurnBookmark,
    handleSummarizeTurnForBookmark,
  };
}
