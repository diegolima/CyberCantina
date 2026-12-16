import type {
  AddCampaignCharacterPayload,
  CampaignMajorEventUpdatePayload,
  CampaignRecord,
  CampaignSaveWorldPreviewResponse,
  CampaignSaveWorldRequest,
  CampaignSaveWorldResponse,
  CampaignStateBundle,
  CampaignWorldSettingsPatch,
  CharacterBondHistoryResponse,
  CharacterChoiceSet,
  CharacterObjectiveOverridePayload,
  ChoicePreviewResponse,
  CreateCampaignPayload,
  CreateNpcPartyPayload,
  DiceMode,
  EdgeBranchLockUpdatePayload,
  ItemEquipActionPayload,
  LocationLoreNodeDraft,
  LocationProp,
  LocationOverrideOptions,
  MemoryShard,
  MovementLinkOverride,
  MovementPlanSuggestPayload,
  MovementPlanSuggestResponse,
  PersonaItemActionPayload,
  PersonaTurnStateSnapshot,
  PhysicalStateOverridePayload,
  PovCampaignAutonomousProfileDraftRequest,
  PovCampaignAutonomousProfileDraftResponse,
  PovCampaignAutonomousProfileSaveRequest,
  PovCandidatesResponse,
  PovHandoverRefineRequest,
  PovHandoverRefineResponse,
  PovHandoverSynthesizeRequest,
  PovHandoverSynthesizeResponse,
  PovReplayModeUpdateRequest,
  PovSwitchRequest,
  ProseDiagnosticsResponse,
  TurnBookmarkSummaryResponse,
  TurnBookmarkUpdatePayload,
  TurnDeletePreviewResponse,
  TurnInspectionDetailResponse,
  TurnNodeRecord,
  TurnSubtreeDeleteOptions,
  UnchapteredTurnsWindowResponse,
  WorldLoreNodeDraft,
} from "../types";
import { API_BASE, fetchJson } from "./client";

export const campaignsApi = {
  listCampaigns: () => fetchJson<CampaignRecord[]>(`${API_BASE}/campaigns`),

  createCampaign: (payload: CreateCampaignPayload) =>
    fetchJson<CampaignStateBundle>(`${API_BASE}/campaigns`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  deleteCampaign: (campaignId: string) =>
    fetchJson<{ status: string; campaign_id: string }>(
      `${API_BASE}/campaigns/${campaignId}`,
      {
        method: "DELETE",
      }
    ),

  getCampaignState: (campaignId: string) =>
    fetchJson<CampaignStateBundle>(`${API_BASE}/campaigns/${campaignId}/state`),

  getCampaignPersonaState: (campaignId: string) =>
    fetchJson<PersonaTurnStateSnapshot | null>(
      `${API_BASE}/campaigns/${campaignId}/persona-state`
    ),

  checkoutBranch: (campaignId: string, turnId: string) =>
    fetchJson<CampaignStateBundle>(`${API_BASE}/campaigns/${campaignId}/checkout`, {
      method: "POST",
      body: JSON.stringify({ turn_id: turnId }),
    }),

  overrideLocation: (
    campaignId: string,
    locationId: string,
    options?: LocationOverrideOptions
  ) =>
    fetchJson<CampaignStateBundle>(
      `${API_BASE}/campaigns/${campaignId}/location-override`,
      {
        method: "POST",
        body: JSON.stringify({
          location_id: locationId,
          ...(options?.move_mode ? { move_mode: options.move_mode } : {}),
          ...(options?.accompanying_character_ids
            ? { accompanying_character_ids: options.accompanying_character_ids }
            : {}),
        }),
      }
    ),

  overrideCharacterLocation: (
    campaignId: string,
    characterId: string,
    locationId: string
  ) =>
    fetchJson<CampaignStateBundle>(
      `${API_BASE}/campaigns/${campaignId}/characters/${characterId}/location-override`,
      {
        method: "POST",
        body: JSON.stringify({ location_id: locationId }),
      }
    ),

  overridePartyLocation: (
    campaignId: string,
    partyId: string,
    locationId: string
  ) =>
    fetchJson<CampaignStateBundle>(
      `${API_BASE}/campaigns/${encodeURIComponent(campaignId)}/parties/${encodeURIComponent(partyId)}/location-override`,
      {
        method: "POST",
        body: JSON.stringify({ location_id: locationId }),
      }
    ),

  addCampaignCharacter: (
    campaignId: string,
    payload: AddCampaignCharacterPayload
  ) =>
    fetchJson<CampaignStateBundle>(
      `${API_BASE}/campaigns/${encodeURIComponent(campaignId)}/characters`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),

  removeLeafAddedCharacter: (campaignId: string, characterId: string) =>
    fetchJson<CampaignStateBundle>(
      `${API_BASE}/campaigns/${encodeURIComponent(campaignId)}/characters/${encodeURIComponent(characterId)}`,
      {
        method: "DELETE",
      }
    ),

  overrideCharacterPhysicalState: (
    campaignId: string,
    characterId: string,
    payload: PhysicalStateOverridePayload
  ) =>
    fetchJson<CampaignStateBundle>(
      `${API_BASE}/campaigns/${campaignId}/characters/${characterId}/physical-state-override`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),

  overrideCharacterObjective: (
    campaignId: string,
    characterId: string,
    payload: CharacterObjectiveOverridePayload
  ) =>
    fetchJson<CampaignStateBundle>(
      `${API_BASE}/campaigns/${campaignId}/characters/${characterId}/objective-override`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),

  overridePlayerPhysicalState: (
    campaignId: string,
    payload: PhysicalStateOverridePayload
  ) =>
    fetchJson<CampaignStateBundle>(
      `${API_BASE}/campaigns/${campaignId}/player-physical-state-override`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),

  createNpcParty: (campaignId: string, payload: CreateNpcPartyPayload) =>
    fetchJson<CampaignStateBundle>(`${API_BASE}/campaigns/${campaignId}/parties`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  patchPartyMovementPlan: (
    campaignId: string,
    partyId: string,
    payload: import("../types").MovementPlanUpdatePayload
  ) =>
    fetchJson<CampaignStateBundle>(
      `${API_BASE}/campaigns/${campaignId}/parties/${partyId}/movement-plan`,
      {
        method: "PATCH",
        body: JSON.stringify(payload),
      }
    ),

  patchCharacterMovementPlan: (
    campaignId: string,
    characterId: string,
    payload: import("../types").MovementPlanUpdatePayload
  ) =>
    fetchJson<CampaignStateBundle>(
      `${API_BASE}/campaigns/${campaignId}/characters/${characterId}/movement-plan`,
      {
        method: "PATCH",
        body: JSON.stringify(payload),
      }
    ),

  disbandParty: (campaignId: string, partyId: string) =>
    fetchJson<CampaignStateBundle>(
      `${API_BASE}/campaigns/${campaignId}/parties/${partyId}`,
      {
        method: "DELETE",
      }
    ),

  updateWorldSettings: (
    campaignId: string,
    worldSettings: CampaignWorldSettingsPatch
  ) =>
    fetchJson<CampaignStateBundle>(
      `${API_BASE}/campaigns/${campaignId}/world-settings`,
      {
        method: "PATCH",
        body: JSON.stringify(worldSettings),
      }
    ),

  toggleItemEquip: (campaignId: string, payload: ItemEquipActionPayload) =>
    fetchJson<CampaignStateBundle>(
      `${API_BASE}/campaigns/${campaignId}/item-equip`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),

  mutateCampaignPersonaItem: (
    campaignId: string,
    payload: PersonaItemActionPayload
  ) =>
    fetchJson<CampaignStateBundle>(
      `${API_BASE}/campaigns/${campaignId}/persona-items`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),

  updateCampaignCharacterMemories: (
    campaignId: string,
    characterId: string,
    memoryShards: MemoryShard[]
  ) =>
    fetchJson<CampaignStateBundle>(
      `${API_BASE}/campaigns/${campaignId}/characters/${characterId}/memories`,
      {
        method: "POST",
        body: JSON.stringify({ memory_shards: memoryShards }),
      }
    ),

  updateCampaignWorldLore: (
    campaignId: string,
    loreNodes: WorldLoreNodeDraft[]
  ) =>
    fetchJson<CampaignStateBundle>(
      `${API_BASE}/campaigns/${campaignId}/lore`,
      {
        method: "PUT",
        body: JSON.stringify({ lore_nodes: loreNodes }),
      }
    ),

  toggleCampaignLoreReveal: (
    campaignId: string,
    loreId: string,
    revealed: boolean
  ) =>
    fetchJson<CampaignStateBundle>(
      `${API_BASE}/campaigns/${campaignId}/lore/${loreId}/reveal`,
      {
        method: "POST",
        body: JSON.stringify({ revealed }),
      }
    ),

  updateCampaignMajorEvent: (
    campaignId: string,
    turnId: string,
    payload: CampaignMajorEventUpdatePayload
  ) =>
    fetchJson<CampaignStateBundle>(
      `${API_BASE}/campaigns/${campaignId}/major-events/${turnId}`,
      {
        method: "PATCH",
        body: JSON.stringify(payload),
      }
    ),

  deleteCampaignMajorEvent: (campaignId: string, turnId: string) =>
    fetchJson<CampaignStateBundle>(
      `${API_BASE}/campaigns/${campaignId}/major-events/${turnId}`,
      {
        method: "DELETE",
      }
    ),

  updateCampaignLocationLore: (
    campaignId: string,
    locationId: string,
    loreNodes: LocationLoreNodeDraft[]
  ) =>
    fetchJson<CampaignStateBundle>(
      `${API_BASE}/campaigns/${campaignId}/locations/${locationId}/lore`,
      {
        method: "PUT",
        body: JSON.stringify({ lore_nodes: loreNodes }),
      }
    ),

  updateCampaignContainerLore: (
    campaignId: string,
    containerId: string,
    loreNodes: LocationLoreNodeDraft[]
  ) =>
    fetchJson<CampaignStateBundle>(
      `${API_BASE}/campaigns/${campaignId}/containers/${containerId}/lore`,
      {
        method: "PUT",
        body: JSON.stringify({ lore_nodes: loreNodes }),
      }
    ),

  updateCampaignLocationProps: (
    campaignId: string,
    locationId: string,
    props: LocationProp[]
  ) =>
    fetchJson<CampaignStateBundle>(
      `${API_BASE}/campaigns/${campaignId}/locations/${locationId}/props`,
      {
        method: "PUT",
        body: JSON.stringify({ props }),
      }
    ),

  toggleCampaignPropReveal: (
    campaignId: string,
    propId: string,
    revealed: boolean
  ) =>
    fetchJson<CampaignStateBundle>(
      `${API_BASE}/campaigns/${campaignId}/props/${propId}/reveal`,
      {
        method: "POST",
        body: JSON.stringify({ revealed }),
      }
    ),

  transferCampaignProp: (
    campaignId: string,
    propId: string,
    holderId: string
  ) =>
    fetchJson<CampaignStateBundle>(
      `${API_BASE}/campaigns/${campaignId}/props/${propId}/transfer`,
      {
        method: "POST",
        body: JSON.stringify({ holder_id: holderId }),
      }
    ),

  createLinkedLocation: (
    campaignId: string,
    payload: {
      from_location_id: string;
      name: string;
      compass_direction: string;
      distance_meters: number;
      description: string;
      environmental_tags: string[];
    }
  ) =>
    fetchJson<CampaignStateBundle>(`${API_BASE}/campaigns/${campaignId}/locations`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  connectCampaignLocations: (
    campaignId: string,
    payload: {
      from_location_id: string;
      to_location_id: string;
      direction_label?: string;
      compass_direction: string;
      distance_meters: number;
      speed_modifier?: number;
      travel_mode?: string | null;
      obstacles?: string[];
      is_blocked?: boolean;
      is_secret?: boolean;
      distance_mode?: "flexible" | "locked" | "non_euclidean";
      is_vertical?: boolean;
      bidirectional?: boolean;
    }
  ) =>
    fetchJson<CampaignStateBundle>(`${API_BASE}/campaigns/${campaignId}/edges`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  updateCampaignEdge: (
    campaignId: string,
    edgeId: string,
    payload: {
      distance_meters?: number;
      speed_modifier?: number;
      travel_mode?: string | null;
      obstacles?: string[];
      is_blocked?: boolean;
      reciprocal_is_blocked?: boolean;
      is_secret?: boolean;
      distance_mode?: "flexible" | "locked" | "non_euclidean";
      is_vertical?: boolean;
      direction_label?: string;
      reciprocal_direction_label?: string;
      update_reciprocal?: boolean;
    }
  ) =>
    fetchJson<CampaignStateBundle>(
      `${API_BASE}/campaigns/${campaignId}/edges/${edgeId}`,
      {
        method: "PATCH",
        body: JSON.stringify(payload),
      }
    ),

  updateCampaignPlayerAccess: (
    campaignId: string,
    playerBypassBlockedLinks: MovementLinkOverride[]
  ) =>
    fetchJson<CampaignStateBundle>(
      `${API_BASE}/campaigns/${encodeURIComponent(campaignId)}/player-access`,
      {
        method: "PUT",
        body: JSON.stringify({ player_bypass_blocked_links: playerBypassBlockedLinks }),
      }
    ),

  updateCampaignEdgeBranchLock: (
    campaignId: string,
    edgeId: string,
    payload: EdgeBranchLockUpdatePayload
  ) =>
    fetchJson<CampaignStateBundle>(
      `${API_BASE}/campaigns/${encodeURIComponent(campaignId)}/edges/${encodeURIComponent(edgeId)}/branch-lock`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),

  updateCampaignEdgeDistance: (
    campaignId: string,
    edgeId: string,
    distanceMeters: number,
    updateReciprocal: boolean = true
  ) =>
    campaignsApi.updateCampaignEdge(campaignId, edgeId, {
      distance_meters: distanceMeters,
      update_reciprocal: updateReciprocal,
    }),

  toggleCampaignEdgeReveal: (
    campaignId: string,
    edgeId: string,
    revealed: boolean
  ) =>
    fetchJson<CampaignStateBundle>(
      `${API_BASE}/campaigns/${campaignId}/edges/${edgeId}/reveal`,
      {
        method: "POST",
        body: JSON.stringify({ revealed }),
      }
    ),

  removeCampaignEdge: (
    campaignId: string,
    edgeId: string,
    removeReciprocal: boolean = true
  ) =>
    fetchJson<CampaignStateBundle>(
      `${API_BASE}/campaigns/${campaignId}/edges/${edgeId}?remove_reciprocal=${removeReciprocal}`,
      {
        method: "DELETE",
      }
    ),

  deleteLastTurn: (campaignId: string) =>
    fetchJson<CampaignStateBundle>(
      `${API_BASE}/campaigns/${campaignId}/turns/last`,
      {
        method: "DELETE",
      }
    ),

  previewTurnSubtreeDelete: (
    campaignId: string,
    turnId: string,
    options?: TurnSubtreeDeleteOptions
  ) => {
    const params = new URLSearchParams({
      scope: options?.scope ?? "subtree",
      include_anchored_swipes: String(options?.include_anchored_swipes ?? true),
    });
    return fetchJson<TurnDeletePreviewResponse>(
      `${API_BASE}/campaigns/${campaignId}/turns/${turnId}/delete-preview?${params.toString()}`,
      { signal: options?.signal }
    );
  },

  deleteTurnSubtree: (
    campaignId: string,
    turnId: string,
    options?: Omit<TurnSubtreeDeleteOptions, "signal">
  ) =>
    fetchJson<CampaignStateBundle>(
      `${API_BASE}/campaigns/${campaignId}/turns/${turnId}/delete-subtree`,
      {
        method: "POST",
        body: JSON.stringify({
          scope: options?.scope ?? "subtree",
          include_anchored_swipes: options?.include_anchored_swipes ?? true,
        }),
      }
    ),

  updateTurnBookmark: (
    campaignId: string,
    turnId: string,
    payload: TurnBookmarkUpdatePayload
  ) =>
    fetchJson<TurnNodeRecord>(
      `${API_BASE}/campaigns/${campaignId}/turns/${turnId}/bookmark`,
      {
        method: "PATCH",
        body: JSON.stringify(payload),
      }
    ),

  summarizeTurnForBookmark: (
    campaignId: string,
    turnId: string,
    signal?: AbortSignal
  ) =>
    fetchJson<TurnBookmarkSummaryResponse>(
      `${API_BASE}/campaigns/${campaignId}/turns/${turnId}/bookmark-summary`,
      {
        method: "POST",
        signal,
      }
    ),

  retryTurnPhase5: (campaignId: string, turnId: string) =>
    fetchJson<CampaignStateBundle>(
      `${API_BASE}/campaigns/${encodeURIComponent(campaignId)}/turns/${encodeURIComponent(turnId)}/retry-phase5`,
      {
        method: "POST",
      }
    ),

  previewChoices: (
    req: {
      choice_set: CharacterChoiceSet;
      dice_mode?: DiceMode;
      manual_dice_override?: number | null;
    },
    signal?: AbortSignal
  ) =>
    fetchJson<ChoicePreviewResponse>(`${API_BASE}/mechanics/choice-preview`, {
      method: "POST",
      body: JSON.stringify(req),
      signal,
    }),

  suggestCampaignMovementPlan: (
    campaignId: string,
    payload: MovementPlanSuggestPayload,
    signal?: AbortSignal
  ) =>
    fetchJson<MovementPlanSuggestResponse>(
      `${API_BASE}/campaigns/${encodeURIComponent(campaignId)}/movement-plan/suggest`,
      {
        method: "POST",
        body: JSON.stringify(payload),
        signal,
      }
    ),

  getCampaignSaveWorldPreview: (campaignId: string, signal?: AbortSignal) =>
    fetchJson<CampaignSaveWorldPreviewResponse>(
      `${API_BASE}/campaigns/${encodeURIComponent(campaignId)}/save-world-preview`,
      {
        signal,
      }
    ),

  saveWorldFromCampaign: (
    campaignId: string,
    payload: CampaignSaveWorldRequest
  ) =>
    fetchJson<CampaignSaveWorldResponse>(
      `${API_BASE}/campaigns/${encodeURIComponent(campaignId)}/save-world`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),

  getProseDiagnostics: (
    campaignId: string,
    opts?: { window?: number; leafTurnId?: string | null; signal?: AbortSignal }
  ) => {
    const params = new URLSearchParams();
    if (opts?.window != null) params.set("window", String(opts.window));
    if (opts?.leafTurnId) params.set("leaf_turn_id", opts.leafTurnId);
    const qs = params.toString();
    return fetchJson<ProseDiagnosticsResponse>(
      `${API_BASE}/campaigns/${encodeURIComponent(campaignId)}/prose-diagnostics${qs ? `?${qs}` : ""}`,
      { signal: opts?.signal }
    );
  },

  getUnchapteredTurnsWindow: (
    campaignId: string,
    opts?: {
      beforeTurnId?: string | null;
      limit?: number;
      throughTurnId?: string | null;
      signal?: AbortSignal;
    }
  ) => {
    const params = new URLSearchParams();
    if (opts?.beforeTurnId) params.set("before_turn_id", opts.beforeTurnId);
    if (opts?.limit != null) params.set("limit", String(opts.limit));
    if (opts?.throughTurnId) params.set("through_turn_id", opts.throughTurnId);
    const qs = params.toString();
    return fetchJson<UnchapteredTurnsWindowResponse>(
      `${API_BASE}/campaigns/${encodeURIComponent(campaignId)}/turns/window${qs ? `?${qs}` : ""}`,
      { signal: opts?.signal }
    );
  },

  getTurnInspectionDetail: (
    campaignId: string,
    turnId: string,
    signal?: AbortSignal
  ) =>
    fetchJson<TurnInspectionDetailResponse>(
      `${API_BASE}/campaigns/${encodeURIComponent(campaignId)}/turns/${encodeURIComponent(turnId)}/detail`,
      { signal }
    ),

  getCharacterBondHistory: (
    campaignId: string,
    characterId: string,
    signal?: AbortSignal
  ) =>
    fetchJson<CharacterBondHistoryResponse>(
      `${API_BASE}/campaigns/${encodeURIComponent(campaignId)}/characters/${encodeURIComponent(characterId)}/bond-history`,
      { signal }
    ),

  getPovCandidates: (campaignId: string, signal?: AbortSignal) =>
    fetchJson<PovCandidatesResponse>(
      `${API_BASE}/campaigns/${encodeURIComponent(campaignId)}/pov/candidates`,
      { signal }
    ),

  synthesizePovHandover: (
    campaignId: string,
    payload: PovHandoverSynthesizeRequest = {}
  ) =>
    fetchJson<PovHandoverSynthesizeResponse>(
      `${API_BASE}/campaigns/${encodeURIComponent(campaignId)}/pov/handover-synthesize`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),

  refinePovHandover: (
    campaignId: string,
    payload: PovHandoverRefineRequest
  ) =>
    fetchJson<PovHandoverRefineResponse>(
      `${API_BASE}/campaigns/${encodeURIComponent(campaignId)}/pov/handover-refine`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),

  draftCampaignPersonaAutonomousProfile: (
    campaignId: string,
    payload: PovCampaignAutonomousProfileDraftRequest = {}
  ) =>
    fetchJson<PovCampaignAutonomousProfileDraftResponse>(
      `${API_BASE}/campaigns/${encodeURIComponent(campaignId)}/pov/persona-autonomous-profile/draft`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),

  saveCampaignPersonaAutonomousProfile: (
    campaignId: string,
    payload: PovCampaignAutonomousProfileSaveRequest
  ) =>
    fetchJson<CampaignStateBundle>(
      `${API_BASE}/campaigns/${encodeURIComponent(campaignId)}/pov/persona-autonomous-profile`,
      {
        method: "PUT",
        body: JSON.stringify(payload),
      }
    ),

  switchCampaignPov: (campaignId: string, payload: PovSwitchRequest) =>
    fetchJson<CampaignStateBundle>(
      `${API_BASE}/campaigns/${encodeURIComponent(campaignId)}/pov/switch`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),

  updateCampaignPovReplayMode: (
    campaignId: string,
    payload: PovReplayModeUpdateRequest
  ) =>
    fetchJson<CampaignStateBundle>(
      `${API_BASE}/campaigns/${encodeURIComponent(campaignId)}/pov/replay-mode`,
      {
        method: "PATCH",
        body: JSON.stringify(payload),
      }
    ),
};
