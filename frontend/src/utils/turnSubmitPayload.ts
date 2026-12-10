import type { CampaignTurnSendOptions, TurnSubmitOptions } from "../types";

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
    override_location_id: pendingLocationOverrideId,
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
  };
}
