import type {
  CampaignStateBundle,
  CharacterRecord,
  DiceRollResult,
  ModelRoutingConfig,
  Phase4TurnProgress,
  Phase5AgentChannel,
  TurnNodeRecord,
} from "../../../types";
import {
  computeNonSecretReachableLocationIds,
  isSecretRoutineLocationId,
} from "../../../utils/movementHelpers";

export type TurnAgentPillStatus = Phase4TurnProgress["agents"][string]["status"];

export interface AgentPillViewSpec {
  agentKey: string;
  isClerkPill: boolean;
  channel: Phase5AgentChannel;
  status: TurnAgentPillStatus;
  label: string;
  mutations: number;
  isNoop: boolean;
  canClick: boolean;
}

export function getEnabledRetryRules(
  routingConfig: ModelRoutingConfig | null | undefined
) {
  if (!routingConfig) return [];
  return routingConfig.rules.filter((r) => r.enabled);
}

export function getOrderedTurnRolls(
  turn: TurnNodeRecord
): Array<{ id: string; roll: DiceRollResult }> {
  const charRolls = turn.pre_turn.character_rolls;
  const rollsToRender: Array<{ id: string; roll: DiceRollResult }> = [];
  if (charRolls && Object.keys(charRolls).length > 0) {
    const speakerOrder = turn.pre_turn.speaker_order || [];
    const orderedIds = [
      ...speakerOrder.filter((id) => id in charRolls),
      ...Object.keys(charRolls).filter((id) => !speakerOrder.includes(id)),
    ];
    for (const cid of orderedIds) {
      rollsToRender.push({ id: cid, roll: charRolls[cid] });
    }
    const soloRoll = turn.pre_turn.resolved_roll;
    const soloRollId = soloRoll?.character_id || "default";
    const hasRemoteOrThreshold =
      (turn.pre_turn.remote_comms_character_ids?.length ?? 0) > 0 ||
      (turn.pre_turn.threshold_target_character_ids?.length ?? 0) > 0;
    if (hasRemoteOrThreshold && soloRoll && !(soloRollId in charRolls)) {
      // Solo room + remote comms: keep the player's own roll next to remote social rolls.
      rollsToRender.unshift({ id: soloRollId, roll: soloRoll });
    }
  } else if (turn.pre_turn.resolved_roll) {
    rollsToRender.push({
      id: turn.pre_turn.resolved_roll.character_id || "default",
      roll: turn.pre_turn.resolved_roll,
    });
  }
  return rollsToRender;
}

export function resolveTurnRollCharacterName(
  turn: TurnNodeRecord,
  bundle: CampaignStateBundle,
  character: CharacterRecord | null,
  id: string,
  roll: DiceRollResult
): string | null | undefined {
  if (id === "__solo__") return roll.character_name;
  return (
    roll.character_name ||
    (id !== "default" && turn.cognition_character_names?.[id]) ||
    (id !== "default" && bundle.character_records?.[id]?.name) ||
    (character && id === character.id ? character.name : null)
  );
}

export function computeAgentPillSpecs(
  turn: TurnNodeRecord,
  bundle: CampaignStateBundle,
  phase4ProgressByTurn: Record<string, Phase4TurnProgress>
): AgentPillViewSpec[] {
  const progress = phase4ProgressByTurn[turn.id];
  let agentKeys: string[] = [];

  if (progress && progress.orderedAgentKeys && progress.orderedAgentKeys.length > 0) {
    agentKeys = progress.orderedAgentKeys;
  } else if (turn.post_turn) {
    agentKeys = ["clerk", ...Object.keys(turn.post_turn.character_deltas || {})];
  } else if (progress && Object.keys(progress.agents).length > 0) {
    agentKeys = Object.keys(progress.agents);
  }

  const remoteIdSet = new Set(turn.pre_turn?.remote_comms_character_ids ?? []);
  const thresholdIdSet = new Set(turn.pre_turn?.threshold_target_character_ids ?? []);

  return agentKeys.map((agentKey) => {
    const isClerkPill = agentKey === "clerk";
    const progressItem = progress?.agents[agentKey];
    const channel: Phase5AgentChannel = isClerkPill
      ? "local"
      : progressItem?.channel ??
        (remoteIdSet.has(agentKey)
          ? "remote_comms"
          : thresholdIdSet.has(agentKey)
          ? "threshold"
          : "local");
    const status: TurnAgentPillStatus =
      progressItem?.status ?? (turn.post_turn ? "completed" : "queued");

    const label = isClerkPill
      ? "clerk"
      : turn.post_turn?.character_names?.[agentKey] ||
        bundle.character_records?.[agentKey]?.name ||
        progressItem?.label ||
        "Agent";

    let mutations = 0;
    if (isClerkPill) {
      const pt = turn.post_turn || progressItem?.provisionalWorldDelta;
      if (pt) {
        if ((pt.elapsed_minutes ?? 0) > 0) mutations += 1;
        if (pt.transition_type && pt.transition_type !== "stay") mutations += 1;
        mutations += pt.scene_flags_updated?.length || 0;
        mutations += pt.scene_flags_removed?.length || 0;
        if (pt.notable_event_summary) mutations += 1;
        mutations += pt.item_transfers?.length || 0;
        if ("dropped_item_props" in pt) {
          mutations += pt.dropped_item_props?.length || 0;
        }
        const ped = "party_event_delta" in pt ? pt.party_event_delta : null;
        if (
          ped &&
          ((ped.notes?.length ?? 0) > 0 ||
            (ped.invite_outcomes?.length ?? 0) > 0 ||
            (ped.formed_party_ids?.length ?? 0) > 0 ||
            (ped.disbanded_party_ids?.length ?? 0) > 0 ||
            (ped.stayed_behind_ids?.length ?? 0) > 0 ||
            (ped.followed_player_ids?.length ?? 0) > 0 ||
            (ped.movement_events?.length ?? 0) > 0)
        ) {
          mutations += 1;
        }
      }
    } else {
      const cd =
        turn.post_turn?.character_deltas?.[agentKey] ||
        progressItem?.provisionalCharacterDelta;
      if (cd) {
        if (cd.updated_want) mutations += 1;
        if (cd.valence_delta !== 0) mutations += 1;
        if (cd.arousal_delta !== 0) mutations += 1;
        mutations += Object.keys(cd.stance_updates || {}).length;
        mutations += cd.items_equipped?.length || 0;
        mutations += cd.items_unequipped?.length || 0;
        mutations += cd.items_obtained?.length || 0;
        mutations += cd.items_removed?.length || 0;
        mutations += cd.items_consumed?.length || 0;
        if (cd.location_transition && cd.location_transition !== "stay_here") {
          mutations += 1;
        }
        if (cd.remote_comms_recap || turn.post_turn?.remote_comms_recaps?.[agentKey]) {
          mutations += 1;
        }
        if (channel === "remote_comms" || channel === "threshold") {
          // Remote and threshold deltas count CARE tone and arc shifts as non-noop mutations.
          if (cd.affect_tone) mutations += 1;
          if (
            turn.post_turn?.objective_transitions?.[agentKey] ||
            (cd.objective_action && cd.objective_action !== "keep")
          ) {
            mutations += 1;
          }
        }
        mutations += cd.new_memories?.length || 0;
      }
    }

    const isNoop = status === "completed" && mutations === 0;
    const canClick =
      status === "completed" ||
      status === "arbitrating" ||
      Boolean(
        progressItem?.provisionalCharacterDelta ||
          progressItem?.provisionalWorldDelta ||
          turn.post_turn
      );

    return {
      agentKey,
      isClerkPill,
      channel,
      status,
      label,
      mutations,
      isNoop,
      canClick,
    };
  });
}

export function formatMaskedExcusedDepartures(
  turn: TurnNodeRecord,
  bundle: CampaignStateBundle
): Array<{ key: string; safeText: string }> {
  const departureEvents = (
    turn.post_turn?.party_event_delta?.movement_events ?? []
  ).filter(
    (ev) => ev.kind === "excused_departure" || ev.kind === "route_departure"
  );
  if (departureEvents.length === 0) return [];
  const unlockLore = Boolean(bundle.campaign.world_settings?.unlock_lore);
  const reachableIds = unlockLore
    ? null
    : computeNonSecretReachableLocationIds(
        bundle.visible_locations ?? [],
        bundle.visible_edges ?? [],
        {
          startLocationId:
            (bundle.visible_locations ?? []).find((l) => l.is_starting_location)?.id ??
            bundle.visible_locations?.[0]?.id ??
            bundle.active_location?.id,
          revealedEdgeIds:
            turn.world_snapshot?.revealed_edge_ids ??
            bundle.current_world_snapshot?.revealed_edge_ids ??
            [],
          visitedLocationIds:
            turn.world_snapshot?.visited_location_ids ??
            bundle.current_world_snapshot?.visited_location_ids ??
            [],
          currentLocationId:
            turn.world_snapshot?.active_location_id ?? bundle.active_location?.id,
        }
      );

  return departureEvents.map((ev, idx) => {
    const fromHidden = Boolean(
      ev.from_location_id &&
        (isSecretRoutineLocationId(ev.from_location_id) ||
          (reachableIds !== null && !reachableIds.has(ev.from_location_id)))
    );
    const toHidden = Boolean(
      ev.to_location_id &&
        (isSecretRoutineLocationId(ev.to_location_id) ||
          (reachableIds !== null && !reachableIds.has(ev.to_location_id)))
    );
    const nextHidden = Boolean(
      ev.next_waypoint_id &&
        (isSecretRoutineLocationId(ev.next_waypoint_id) ||
          (reachableIds !== null && !reachableIds.has(ev.next_waypoint_id)))
    );
    const maskNote =
      !unlockLore &&
      ((!ev.to_location_id && !ev.next_waypoint_id) ||
        fromHidden ||
        toHidden ||
        nextHidden);
    const fallbackText =
      ev.kind === "route_departure"
        ? `${ev.unit_name} departed.`
        : `${ev.unit_name} excused themselves and left.`;
    const safeText = maskNote
      ? fallbackText
      : (ev.note || "").trim() || fallbackText;
    return { key: `dep-${ev.unit_id}-${idx}`, safeText };
  });
}
