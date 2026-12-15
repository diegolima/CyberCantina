import type {
  CampaignStateBundle,
  CampaignTurnSendOptions,
  LiveStreamState,
  TurnSubmitOptions,
} from "../types";

/**
 * Assemble the REST/SSE `TurnSubmitOptions` payload from UI `CampaignTurnSendOptions`.
 */
export function buildTurnSubmitPayload(
  opts: CampaignTurnSendOptions,
  activeLeafTurnId: string | null | undefined,
  pendingLocationOverrideId: string | null | undefined,
  effectiveProseGuidance: string | null
): TurnSubmitOptions {
  const sanitizedHints =
    effectiveProseGuidance && opts.appliedProseHints?.length
      ? opts.appliedProseHints
          .slice(0, 12)
          .map((hint) => ({ ...hint, avoided_on_turn: null }))
      : undefined;

  return {
    user_message: opts.userMessage,
    parent_turn_id: opts.parentTurnId ?? activeLeafTurnId,
    dice_mode: opts.diceMode ?? "auto",
    manual_dice_override: opts.manualDiceOverride ?? null,
    override_location_id: opts.fastTravelTargetLocationId
      ? null
      : pendingLocationOverrideId,
    narrative_mode: opts.narrativeMode,
    narrator_directive: opts.narratorDirective,
    duration_minutes: opts.durationMinutes,
    ...(opts.targetWorldTimestamp
      ? { target_world_timestamp: opts.targetWorldTimestamp }
      : {}),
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
    ...(sanitizedHints && sanitizedHints.length > 0
      ? { applied_prose_hints: sanitizedHints }
      : {}),
    ...(opts.fastTravelEdgeId
      ? { fast_travel_edge_id: opts.fastTravelEdgeId }
      : {}),
    ...(opts.fastTravelTargetLocationId
      ? { fast_travel_target_location_id: opts.fastTravelTargetLocationId }
      : {}),
    ...(opts.thresholdTargetLocationId
      ? { threshold_target_location_id: opts.thresholdTargetLocationId }
      : {}),
  };
}

/**
 * Resolve clean user message and merged prose guidance from composer turn options.
 */
export function resolveTurnMessageAndGuidance(
  userMessage: string,
  extraGuidance: string | null | undefined,
  maxChars: number,
  extractGuidance: (raw: string) => { cleanText: string; proseGuidance: string | null; narratorLines: string[] }
): { cleanUserMessage: string; effectiveProseGuidance: string | null } {
  const extracted = extractGuidance(userMessage);
  const effectiveProseGuidance =
    [extracted.proseGuidance, extraGuidance?.trim() || null]
      .filter((part, idx, arr): part is string => Boolean(part) && arr.indexOf(part) === idx)
      .join("\n")
      .trim()
      .slice(0, maxChars)
      .trim() || null;
  const cleanUserMessage =
    extracted.narratorLines.length > 0 ? extracted.cleanText : userMessage;
  return { cleanUserMessage, effectiveProseGuidance };
}

/**
 * Build initial optimistic `LiveStreamState` for SSE turn streaming (including fast-track suppression flag).
 */
export function buildInitialLiveStreamState(params: {
  opts: CampaignTurnSendOptions;
  bundle: CampaignStateBundle;
  cleanUserMessage: string;
  effectiveProseGuidance: string | null;
}): LiveStreamState {
  const { opts, bundle, cleanUserMessage, effectiveProseGuidance } = params;
  const isNarrator = Boolean(opts.narrativeMode && opts.narrativeMode !== "standard");
  const isInitialSolo =
    !isNarrator &&
    Array.isArray(bundle.present_character_ids) &&
    bundle.present_character_ids.length === 0;
  const isFastTravelPending = Boolean(
    opts.fastTravelEdgeId || opts.fastTravelTargetLocationId
  );
  return {
    userMessage: cleanUserMessage,
    proseGuidance: effectiveProseGuidance,
    appliedProseHints: effectiveProseGuidance ? opts.appliedProseHints : undefined,
    preTurn: null,
    recalledItems: [],
    cognitionRaw: "",
    cognitionParsed: null,
    proseText: "",
    isNarrator,
    isSolo: isInitialSolo,
    isFastTravelPending,
    phaseStatus: isFastTravelPending
      ? opts.fastTravelTargetLocationId
        ? "Traveling along route..."
        : "Moving via exit..."
      : isNarrator
      ? "Invoking Neutral Scene Narrator..."
      : isInitialSolo
      ? "Phase 1: Analyzing Solo Action & GraphRAG..."
      : "Phase 1: Pre-Turn Analysis & GraphRAG...",
  };
}

/**
 * Reveal live narration card when multi-hop fast travel encounters an obstacle or NPC mid-route.
 */
export function applyFastTravelFallthroughState(
  prev: LiveStreamState | null,
  userMessage: string
): LiveStreamState | null {
  if (!prev) return null;
  return {
    ...prev,
    userMessage,
    isFastTravelPending: false,
    phaseStatus: "Arriving at destination...",
  };
}
