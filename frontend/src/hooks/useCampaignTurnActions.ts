import { useCallback, useEffect, useRef, useState } from "react";
import { api, streamCampaignTurn } from "../api";
import {
  extractClientNarratorGuidance,
  PROSE_GUIDANCE_MAX_CHARS,
} from "../utils/mentions";
import { applyPhase5TurnDelta } from "../utils/turnDelta";
import type {
  CampaignMajorEventUpdatePayload,
  CampaignRoutingMode,
  CampaignStateBundle,
  CampaignStreamError,
  CampaignTurnSendOptions,
  CampaignTurnSendOutcome,
  CampaignWorldSettings,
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
  Phase3AgentProgressItem,
  Phase3TurnProgress,
  Phase4AgentProgressItem,
  Phase4TurnProgress,
  PhysicalStateOverridePayload,
  TurnBookmarkUpdatePayload,
  TurnNodeRecord,
  WorldLoreNodeDraft,
  WorldRecord,
} from "../types";

export interface UseCampaignTurnActionsParams {
  bundle: CampaignStateBundle | null;
  setBundle: React.Dispatch<React.SetStateAction<CampaignStateBundle | null>>;
  setCampaignWorld: React.Dispatch<React.SetStateAction<WorldRecord | null>>;
}

export function useCampaignTurnActions({
  bundle,
  setBundle,
  setCampaignWorld,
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

  useEffect(() => {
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
    const controller = new AbortController();
    streamAbortRef.current = controller;
    hasTurnSavedRef.current = false;
    savedTurnIdRef.current = null;
    let streamErrorOccurred = false;

    setIsStreaming(true);
    setStreamError(null);
    setPhase3Progress(null);
    const isNarrator = Boolean(
      opts.narrativeMode && opts.narrativeMode !== "standard"
    );
    const isInitialSolo =
      !isNarrator &&
      Array.isArray(bundle.present_character_ids) &&
      bundle.present_character_ids.length === 0;
    const extracted = extractClientNarratorGuidance(opts.userMessage);
    const effectiveProseGuidance =
      [extracted.proseGuidance, opts.proseGuidance?.trim() || null]
        .filter((part, idx, arr): part is string => Boolean(part) && arr.indexOf(part) === idx)
        .join("\n")
        .trim()
        .slice(0, PROSE_GUIDANCE_MAX_CHARS)
        .trim() || null;
    const cleanUserMessage =
      extracted.narratorLines.length > 0 ? extracted.cleanText : opts.userMessage;

    setLiveStream({
      userMessage: cleanUserMessage,
      proseGuidance: effectiveProseGuidance,
      preTurn: null,
      recalledItems: [],
      cognitionRaw: "",
      cognitionParsed: null,
      proseText: "",
      isNarrator,
      isSolo: isInitialSolo,
      phaseStatus:
        isNarrator
          ? "Invoking Neutral Scene Narrator..."
          : isInitialSolo
          ? "Phase 1: Analyzing Solo Action & GraphRAG..."
          : "Phase 1: Pre-Turn Analysis & GraphRAG...",
    });

    try {
      await streamCampaignTurn(
        bundle.campaign.id,
        {
          user_message: opts.userMessage,
          parent_turn_id: opts.parentTurnId ?? bundle.campaign.active_leaf_turn_id,
          dice_mode: opts.diceMode ?? "auto",
          manual_dice_override: opts.manualDiceOverride ?? null,
          override_location_id: pendingLocationOverrideId,
          narrative_mode: opts.narrativeMode,
          narrator_directive: opts.narratorDirective,
          duration_minutes: opts.durationMinutes,
          character_choices: opts.characterChoices,
          ...(opts.partyAction ? { party_action: opts.partyAction } : {}),
          ...(opts.searchAction ? { search_action: true } : {}),
          ...(opts.searchFocus ? { search_focus: opts.searchFocus } : {}),
          ...(opts.routeOverrideRuleId
            ? { route_override_rule_id: opts.routeOverrideRuleId }
            : {}),
          ...(opts.releaseStickyRoute ? { release_sticky_route: true } : {}),
          ...(effectiveProseGuidance
            ? { prose_guidance: effectiveProseGuidance }
            : {}),
        },
        {
          onChoicesAdjusted: (data) => {
            console.warn(
              "Director choices adjusted - dropped characters:",
              data.dropped_character_ids
            );
          },
          onRoutingDecision: (decision) => {
            setLiveStream((prev) =>
              prev ? { ...prev, routingDecision: decision } : null
            );
          },
          onPhase1Complete: (data) => {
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
            const rosterAgents: Record<string, Phase3AgentProgressItem> = {};
            const orderedIds: string[] = [];
            for (const entry of data.roster || []) {
              orderedIds.push(entry.character_id);
              rosterAgents[entry.character_id] = {
                characterId: entry.character_id,
                characterName: entry.character_name,
                role: entry.role,
                status: "queued",
              };
            }
            setPhase3Progress({
              dispatchMode: data.dispatch_mode || "sequential",
              isComplete: false,
              orderedCharacterIds: orderedIds,
              agents: rosterAgents,
            });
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
            if (!data.character_id) return;
            setPhase3Progress((prev) => {
              if (!prev) return prev;
              const agent = prev.agents[data.character_id!];
              return {
                ...prev,
                agents: {
                  ...prev.agents,
                  [data.character_id!]: {
                    ...(agent || {
                      characterId: data.character_id!,
                      characterName: data.character_name || data.character_id!,
                      role: data.role || "co_present",
                    }),
                    status: "thinking",
                  },
                },
              };
            });
          },
          onPhase3AgentComplete: (data) => {
            if (!data.character_id) return;
            setPhase3Progress((prev) => {
              if (!prev) return prev;
              const agent = prev.agents[data.character_id!];
              return {
                ...prev,
                agents: {
                  ...prev.agents,
                  [data.character_id!]: {
                    ...(agent || {
                      characterId: data.character_id!,
                      characterName: data.character_name || data.character_id!,
                      role: data.role || "co_present",
                    }),
                    status: "completed",
                    cognition: data.cognition,
                    usedFallback: data.used_fallback,
                  },
                },
              };
            });
          },
          onPhase3AgentError: (data) => {
            if (!data.character_id) return;
            setPhase3Progress((prev) => {
              if (!prev) return prev;
              const agent = prev.agents[data.character_id!];
              return {
                ...prev,
                agents: {
                  ...prev.agents,
                  [data.character_id!]: {
                    ...(agent || {
                      characterId: data.character_id!,
                      characterName: data.character_name || data.character_id!,
                      role: data.role || "co_present",
                    }),
                    status: "failed",
                    error: data.error,
                  },
                },
              };
            });
          },
          onPhase3Complete: (_data) => {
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
            setLiveStream((prev) =>
              prev ? { ...prev, cognitionRaw: rawBuffer } : null
            );
          },
          onCognitionComplete: (cognition) => {
            setLiveStream((prev) =>
              prev ? { ...prev, cognitionParsed: cognition } : null
            );
          },
          onProseDelta: (delta) => {
            setLiveStream((prev) =>
              prev ? { ...prev, proseText: prev.proseText + delta } : null
            );
          },
          onTurnSaved: (savedTurn) => {
            hasTurnSavedRef.current = true;
            savedTurnIdRef.current = savedTurn.id;
            setPendingLocationOverrideId(null);
            setBundle((prev) => {
              if (!prev) return prev;
              const parentIdx = prev.active_branch_turns.findIndex(
                (t) => t.id === savedTurn.parent_turn_id
              );
              const baseBranch =
                parentIdx !== -1
                  ? prev.active_branch_turns.slice(0, parentIdx + 1)
                  : prev.active_branch_turns;
              const nextAll = prev.all_turn_nodes.some(
                (t) => t.id === savedTurn.id
              )
                ? prev.all_turn_nodes.map((t) =>
                    t.id === savedTurn.id ? savedTurn : t
                  )
                : [...prev.all_turn_nodes, savedTurn];
              return {
                ...prev,
                campaign: {
                  ...prev.campaign,
                  active_leaf_turn_id: savedTurn.id,
                },
                active_branch_turns: [...baseBranch, savedTurn],
                all_turn_nodes: nextAll,
                current_world_snapshot: savedTurn.world_snapshot,
                current_character_state: savedTurn.character_state,
              };
            });
            setLiveStream(null);
            setPhase3Progress(null);
            setIsStreaming(false);
            setIsPhase4Running(true);
          },
          onPhase5Start: (data) => {
            setIsPhase4Running(true);
            setPhase4ProgressByTurn((prev) => {
              const rosterAgents: Record<string, Phase4AgentProgressItem> = {};
              const orderedKeys: string[] = [];
              for (const entry of data.roster || []) {
                orderedKeys.push(entry.agent_key);
                rosterAgents[entry.agent_key] = {
                  agentKey: entry.agent_key,
                  kind: entry.kind,
                  label: entry.label,
                  status: "queued",
                  reconciled: false,
                };
              }
              return {
                ...prev,
                [data.turn_id]: {
                  turnId: data.turn_id,
                  dispatchMode: data.dispatch_mode || "parallel",
                  isComplete: false,
                  orderedAgentKeys: orderedKeys,
                  agents: rosterAgents,
                },
              };
            });
          },
          onPhase5AgentStart: (data) => {
            if (!data.agent_key) return;
            setPhase4ProgressByTurn((prev) => {
              const current = prev[data.turn_id];
              if (!current) return prev;
              const agent = current.agents[data.agent_key!];
              return {
                ...prev,
                [data.turn_id]: {
                  ...current,
                  agents: {
                    ...current.agents,
                    [data.agent_key!]: {
                      ...(agent || {
                        agentKey: data.agent_key!,
                        kind: data.kind || "character",
                        label: data.label || data.agent_key!,
                        reconciled: false,
                      }),
                      status: "running",
                    },
                  },
                },
              };
            });
          },
          onPhase5AgentComplete: (data) => {
            if (!data.agent_key) return;
            setPhase4ProgressByTurn((prev) => {
              const current = prev[data.turn_id];
              if (!current) return prev;
              const agent = current.agents[data.agent_key!];
              return {
                ...prev,
                [data.turn_id]: {
                  ...current,
                  agents: {
                    ...current.agents,
                    [data.agent_key!]: {
                      ...(agent || {
                        agentKey: data.agent_key!,
                        kind: data.kind || "character",
                        label: data.label || data.agent_key!,
                        reconciled: false,
                      }),
                      status: "completed",
                      reconciled: false,
                      provisionalWorldDelta: data.world_delta ?? agent?.provisionalWorldDelta,
                      provisionalCharacterDelta: data.character_delta ?? agent?.provisionalCharacterDelta,
                    },
                  },
                },
              };
            });
          },
          onPhase5AgentError: (data) => {
            if (!data.agent_key) return;
            setPhase4ProgressByTurn((prev) => {
              const current = prev[data.turn_id];
              if (!current) return prev;
              const agent = current.agents[data.agent_key!];
              return {
                ...prev,
                [data.turn_id]: {
                  ...current,
                  agents: {
                    ...current.agents,
                    [data.agent_key!]: {
                      ...(agent || {
                        agentKey: data.agent_key!,
                        kind: data.kind || "character",
                        label: data.label || data.agent_key!,
                        reconciled: false,
                      }),
                      status: "failed",
                      error: data.error,
                    },
                  },
                },
              };
            });
          },
          onPhase5ArbitrationStart: (data) => {
            setPhase4ProgressByTurn((prev) => {
              const current = prev[data.turn_id];
              if (!current) return prev;
              const contested = new Set(data.contested_agent_keys || []);
              const updatedAgents = { ...current.agents };
              for (const [key, item] of Object.entries(updatedAgents)) {
                if (contested.has(key)) {
                  updatedAgents[key] = { ...item, status: "arbitrating" };
                }
              }
              return {
                ...prev,
                [data.turn_id]: {
                  ...current,
                  agents: updatedAgents,
                },
              };
            });
          },
          onPhase5Complete: async (data) => {
            setIsPhase4Running(false);
            setPhase4ProgressByTurn((prev) => {
              const current = prev[data.turn.id];
              if (!current) return prev;
              const markedAgents: Record<string, Phase4AgentProgressItem> = {};
              for (const [key, item] of Object.entries(current.agents)) {
                markedAgents[key] = {
                  ...item,
                  status: item.status === "failed" ? "failed" : "completed",
                  reconciled: true,
                };
              }
              return {
                ...prev,
                [data.turn.id]: {
                  ...current,
                  isComplete: true,
                  agents: markedAgents,
                },
              };
            });
            setPendingLocationOverrideId(null);
            if (data.state_delta) {
              const delta = data.state_delta;
              setBundle((prev) => applyPhase5TurnDelta(prev, delta) ?? prev);
            } else if (data.state_bundle) {
              setBundle(data.state_bundle);
            }
            const worldId =
              data.state_delta?.campaign.world_id ??
              data.state_bundle?.campaign.world_id;
            if (worldId) {
              const updatedWorld = await api.getWorld(worldId);
              setCampaignWorld(updatedWorld);
            }
          },
          onError: (err) => {
            streamErrorOccurred = true;
            const postSave = hasTurnSavedRef.current;
            const savedId = savedTurnIdRef.current;
            setStreamError({
              kind: postSave ? "turn_post_save" : "turn_pre_save",
              message: err,
              retryable: postSave ? Boolean(savedId) : true,
              failedTurnOpts: postSave ? null : opts,
              failedTurnId: postSave ? savedId : null,
            });
          },
        },
        controller.signal
      );
      if (controller.signal.aborted) {
        return "aborted";
      }
      if (streamErrorOccurred) {
        return hasTurnSavedRef.current ? "failed_post_save" : "failed_pre_save";
      }
      return "completed";
    } catch (err) {
      if (
        controller.signal.aborted ||
        (err instanceof Error && err.name === "AbortError")
      ) {
        return "aborted";
      }
      const postSave = hasTurnSavedRef.current;
      const savedId = savedTurnIdRef.current;
      setStreamError({
        kind: postSave ? "turn_post_save" : "turn_pre_save",
        message: err instanceof Error ? err.message : String(err),
        retryable: postSave ? Boolean(savedId) : true,
        failedTurnOpts: postSave ? null : opts,
        failedTurnId: postSave ? savedId : null,
      });
      return postSave ? "failed_post_save" : "failed_pre_save";
    } finally {
      if (streamAbortRef.current === controller) {
        streamAbortRef.current = null;
      }
      setIsStreaming(false);
      setIsPhase4Running(false);
      setPhase3Progress(null);
      setLiveStream(null);
    }
  };

  const handleOverrideLocation = async (
    locationId: string,
    options?: LocationOverrideOptions
  ) => {
    if (!bundle || isStreaming || isPhase4Running) return;
    const updated = await api.overrideLocation(
      bundle.campaign.id,
      locationId,
      options
    );
    setBundle(updated);
    setPendingLocationOverrideId(locationId);
  };

  const handleOverrideCharacterLocation = async (
    characterId: string,
    locationId: string
  ) => {
    if (!bundle || isStreaming || isPhase4Running) return;
    try {
      const updated = await api.overrideCharacterLocation(
        bundle.campaign.id,
        characterId,
        locationId
      );
      setBundle(updated);
    } catch (err) {
      setStreamError({
        kind: "action",
        message: err instanceof Error ? err.message : String(err),
        retryable: false,
      });
      throw err;
    }
  };

  const handleOverrideCharacterPhysicalState = async (
    characterId: string,
    payload: PhysicalStateOverridePayload
  ) => {
    if (!bundle || isStreaming || isPhase4Running) return;
    try {
      const updated = await api.overrideCharacterPhysicalState(
        bundle.campaign.id,
        characterId,
        payload
      );
      setBundle(updated);
    } catch (err) {
      setStreamError({
        kind: "action",
        message: err instanceof Error ? err.message : String(err),
        retryable: false,
      });
      throw err;
    }
  };

  const handleOverrideCharacterObjective = async (
    characterId: string,
    payload: CharacterObjectiveOverridePayload
  ) => {
    if (!bundle || isStreaming || isPhase4Running) return;
    try {
      const updated = await api.overrideCharacterObjective(
        bundle.campaign.id,
        characterId,
        payload
      );
      setBundle(updated);
    } catch (err) {
      setStreamError({
        kind: "action",
        message: err instanceof Error ? err.message : String(err),
        retryable: false,
      });
      throw err;
    }
  };

  const handleOverridePlayerPhysicalState = async (
    payload: PhysicalStateOverridePayload
  ) => {
    if (!bundle || isStreaming || isPhase4Running) return;
    try {
      const updated = await api.overridePlayerPhysicalState(
        bundle.campaign.id,
        payload
      );
      setBundle(updated);
    } catch (err) {
      setStreamError({
        kind: "action",
        message: err instanceof Error ? err.message : String(err),
        retryable: false,
      });
      throw err;
    }
  };

  const handleCreateNpcParty = async (payload: CreateNpcPartyPayload) => {
    if (!bundle || isStreaming || isPhase4Running) return;
    try {
      const updated = await api.createNpcParty(bundle.campaign.id, payload);
      setBundle(updated);
    } catch (err) {
      setStreamError({
        kind: "action",
        message: err instanceof Error ? err.message : String(err),
        retryable: false,
      });
      throw err;
    }
  };

  const handleDisbandParty = async (partyId: string) => {
    if (!bundle || isStreaming || isPhase4Running) return;
    try {
      const updated = await api.disbandParty(bundle.campaign.id, partyId);
      setBundle(updated);
    } catch (err) {
      setStreamError({
        kind: "action",
        message: err instanceof Error ? err.message : String(err),
        retryable: false,
      });
      throw err;
    }
  };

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
    try {
      const updated = await api.patchPartyMovementPlan(
        bundle.campaign.id,
        partyId,
        payload
      );
      setBundle(updated);
    } catch (err) {
      setStreamError({
        kind: "action",
        message: err instanceof Error ? err.message : String(err),
        retryable: false,
      });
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
    try {
      const updated = await api.patchCharacterMovementPlan(
        bundle.campaign.id,
        characterId,
        payload
      );
      setBundle(updated);
    } catch (err) {
      setStreamError({
        kind: "action",
        message: err instanceof Error ? err.message : String(err),
        retryable: false,
      });
      throw err;
    }
  };

  const handleUpdateCampaignWorldSettings = async (
    worldSettings: CampaignWorldSettings
  ) => {
    if (!bundle || isStreaming || isPhase4Running) return;
    const updated = await api.updateWorldSettings(
      bundle.campaign.id,
      worldSettings
    );
    setBundle(updated);
  };

  const handleUpdateCampaignRoutingMode = useCallback(
    async (
      routingMode: CampaignRoutingMode,
      pinnedRuleId?: string | null
    ) => {
      if (!bundle || isStreaming || isPhase4Running) return;
      const nextWorldSettings: CampaignWorldSettings = {
        describe_on_first_visit:
          bundle.campaign.world_settings?.describe_on_first_visit ?? false,
        ...bundle.campaign.world_settings,
        routing_mode: routingMode,
        pinned_routing_rule_id:
          routingMode === "pinned" ? pinnedRuleId ?? null : null,
      };
      const updated = await api.updateWorldSettings(
        bundle.campaign.id,
        nextWorldSettings
      );
      setBundle(updated);
    },
    [bundle, isPhase4Running, isStreaming, setBundle]
  );

  const handleToggleItemEquip = async (payload: ItemEquipActionPayload) => {
    if (!bundle || isStreaming || isPhase4Running) return;
    try {
      const updated = await api.toggleItemEquip(bundle.campaign.id, payload);
      setBundle(updated);
    } catch (err) {
      console.error("Failed to manage item equipment/inventory:", err);
      if (payload.action === "update" || payload.action === "add") {
        throw err;
      }
    }
  };

  const handleUpdateCampaignMemories = async (
    characterId: string,
    memoryShards: MemoryShard[]
  ) => {
    if (!bundle || isStreaming || isPhase4Running) return;
    try {
      const updated = await api.updateCampaignCharacterMemories(
        bundle.campaign.id,
        characterId,
        memoryShards
      );
      setBundle(updated);
    } catch (err) {
      console.error("Failed to update campaign character memories:", err);
      throw err;
    }
  };

  const handleSaveCampaignWorldLore = async (
    loreNodes: WorldLoreNodeDraft[]
  ) => {
    if (!bundle || isStreaming || isPhase4Running) return;
    const updated = await api.updateCampaignWorldLore(
      bundle.campaign.id,
      loreNodes
    );
    setBundle(updated);
  };

  const handleToggleCampaignLoreReveal = async (
    loreId: string,
    revealed: boolean
  ) => {
    if (!bundle || isStreaming || isPhase4Running) return;
    const updated = await api.toggleCampaignLoreReveal(
      bundle.campaign.id,
      loreId,
      revealed
    );
    setBundle(updated);
  };

  const handleToggleCampaignEdgeReveal = async (
    edgeId: string,
    revealed: boolean
  ) => {
    if (!bundle || isStreaming || isPhase4Running) return;
    const updated = await api.toggleCampaignEdgeReveal(
      bundle.campaign.id,
      edgeId,
      revealed
    );
    setBundle(updated);
  };

  const handleUpdateCampaignMajorEvent = async (
    turnId: string,
    payload: CampaignMajorEventUpdatePayload
  ) => {
    if (!bundle || isStreaming || isPhase4Running) return;
    const updated = await api.updateCampaignMajorEvent(
      bundle.campaign.id,
      turnId,
      payload
    );
    setBundle(updated);
  };

  const handleDeleteCampaignMajorEvent = async (turnId: string) => {
    if (!bundle || isStreaming || isPhase4Running) return;
    const updated = await api.deleteCampaignMajorEvent(
      bundle.campaign.id,
      turnId
    );
    setBundle(updated);
  };

  const handleSaveCampaignLocationLore = async (
    locationId: string,
    loreNodes: LocationLoreNodeDraft[]
  ) => {
    if (!bundle || isStreaming || isPhase4Running) return;
    const updated = await api.updateCampaignLocationLore(
      bundle.campaign.id,
      locationId,
      loreNodes
    );
    setBundle(updated);
  };

  const handleSaveCampaignContainerLore = async (
    containerId: string,
    loreNodes: LocationLoreNodeDraft[]
  ) => {
    if (!bundle || isStreaming || isPhase4Running) return;
    const updated = await api.updateCampaignContainerLore(
      bundle.campaign.id,
      containerId,
      loreNodes
    );
    setBundle(updated);
  };

  const handleSaveCampaignLocationProps = async (
    locationId: string,
    props: LocationProp[]
  ) => {
    if (!bundle || isStreaming || isPhase4Running) return;
    const updated = await api.updateCampaignLocationProps(
      bundle.campaign.id,
      locationId,
      props
    );
    setBundle(updated);
  };

  const handleToggleCampaignPropReveal = async (
    propId: string,
    revealed: boolean
  ) => {
    if (!bundle || isStreaming || isPhase4Running) return;
    const updated = await api.toggleCampaignPropReveal(
      bundle.campaign.id,
      propId,
      revealed
    );
    setBundle(updated);
  };

  const handleTransferCampaignProp = async (
    propId: string,
    holderId: string
  ) => {
    if (!bundle || isStreaming || isPhase4Running) return;
    const updated = await api.transferCampaignProp(
      bundle.campaign.id,
      propId,
      holderId
    );
    setBundle(updated);
  };

  const handleSaveCampaignMap = async (payload: {
    containers: LocationContainer[];
    locations: LocationNode[];
    edges: LocationEdge[];
  }) => {
    if (!bundle || isStreaming || isPhase4Running) return;
    const updated = await api.updateCampaignMap(bundle.campaign.id, payload);
    setBundle(updated);
  };

  const handleCheckoutTurn = async (turnId: string) => {
    if (!bundle || isStreaming || isPhase4Running) return;
    setPendingLocationOverrideId(null);
    const updated = await api.checkoutBranch(bundle.campaign.id, turnId);
    setBundle(updated);
  };

  const handleDeleteLastTurn = async () => {
    if (!bundle || isStreaming || isPhase4Running) return;
    setStreamError(null);
    setPendingLocationOverrideId(null);
    const updated = await api.deleteLastTurn(bundle.campaign.id);
    setBundle(updated);
    const updatedWorld = await api.getWorld(updated.campaign.world_id);
    setCampaignWorld(updatedWorld);
  };

  const handleUpdateTurnBookmark = async (
    turnId: string,
    payload: TurnBookmarkUpdatePayload
  ): Promise<TurnNodeRecord | null> => {
    if (!bundle) return null;
    const updated = await api.updateTurnBookmark(
      bundle.campaign.id,
      turnId,
      payload
    );
    setBundle((prev) => {
      if (!prev || prev.campaign.id !== updated.campaign_id) return prev;
      const patchTurn = (t: TurnNodeRecord): TurnNodeRecord =>
        t.id === updated.id
          ? {
              ...t,
              is_bookmarked: updated.is_bookmarked,
              user_note: updated.user_note,
            }
          : t;
      return {
        ...prev,
        active_branch_turns: prev.active_branch_turns.map(patchTurn),
        all_turn_nodes: prev.all_turn_nodes.map(patchTurn),
      };
    });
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
      setIsPhase4Running(true);
      setStreamError(null);
      try {
        const updated = await api.retryTurnPhase5(bundle.campaign.id, turnId);
        setBundle(updated);
        const updatedWorld = await api.getWorld(updated.campaign.world_id);
        setCampaignWorld(updatedWorld);
      } catch (err) {
        setStreamError({
          kind: "turn_post_save",
          message: err instanceof Error ? err.message : String(err),
          retryable: true,
          failedTurnId: turnId,
        });
      } finally {
        setIsPhase4Running(false);
      }
    },
    [bundle, isPhase4Running, isStreaming, setBundle, setCampaignWorld]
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
    handleUpdateTurnBookmark,
    handleSummarizeTurnForBookmark,
  };
}
