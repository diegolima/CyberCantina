import type {
  ModelProfile,
  ModelRoutingConfig,
  ModelRoutingRule,
  RoutingClassifierMode,
  RoutingMatchSource,
  StarterRoutingTemplate,
  TurnRoutingDecision,
} from "../../types";

export const DEFAULT_EMPTY_ROUTING_CONFIG: ModelRoutingConfig = {
  enabled: false,
  classifier_profile: null,
  fallback_rule_id: null,
  rules: [],
};

export function createRoutingRuleId(): string {
  const rand = Math.random().toString(16).slice(2, 10).padEnd(8, "0");
  return `rule_${rand}`;
}

export function instantiateRuleFromTemplate(
  tpl: StarterRoutingTemplate,
  baseActorProfile: ModelProfile
): ModelRoutingRule {
  return {
    id: createRoutingRuleId(),
    name: tpl.name,
    enabled: true,
    condition: tpl.condition,
    confidence_threshold: tpl.confidence_threshold,
    fast_trigger_keywords: [...tpl.fast_trigger_keywords],
    fast_trigger_narrative_modes: [...tpl.fast_trigger_narrative_modes],
    actor_profile: {
      ...baseActorProfile,
    },
    scope: tpl.scope,
    clerk_profile: null,
    cooldown_turns: tpl.cooldown_turns,
    prompt_addendum: tpl.prompt_addendum,
    strict_no_primary_fallback: tpl.strict_no_primary_fallback,
  };
}

export function createBlankRoutingRule(
  baseActorProfile: ModelProfile
): ModelRoutingRule {
  return {
    id: createRoutingRuleId(),
    name: "New Routing Rule",
    enabled: true,
    condition: "",
    confidence_threshold: 0.7,
    fast_trigger_keywords: [],
    fast_trigger_narrative_modes: [],
    actor_profile: {
      ...baseActorProfile,
    },
    scope: "actor_only",
    clerk_profile: null,
    cooldown_turns: 3,
    prompt_addendum: "",
    strict_no_primary_fallback: false,
  };
}

export function reorderRoutingRules(
  rules: ModelRoutingRule[],
  index: number,
  direction: "up" | "down"
): ModelRoutingRule[] {
  const targetIdx = direction === "up" ? index - 1 : index + 1;
  if (
    index < 0 ||
    index >= rules.length ||
    targetIdx < 0 ||
    targetIdx >= rules.length
  ) {
    return rules;
  }
  const next = [...rules];
  const [moved] = next.splice(index, 1);
  next.splice(targetIdx, 0, moved);
  return next;
}

export function applyRoutingRuleSave(
  rules: ModelRoutingRule[],
  mode: "create" | "edit",
  updated: ModelRoutingRule,
  maxRules = 16
): ModelRoutingRule[] {
  if (mode === "create") {
    if (rules.length >= maxRules) {
      return rules;
    }
    return [...rules, updated];
  }
  return rules.map((r) => (r.id === updated.id ? updated : r));
}

export function formatRoutingSourceLabel(source: RoutingMatchSource): string {
  switch (source) {
    case "primary":
      return "Primary";
    case "fast_trigger":
      return "Fast Trigger";
    case "classifier_phase1":
      return "Phase 1 Classifier";
    case "classifier_standalone":
      return "Classifier";
    case "sticky_cooldown":
      return "Scene Cooldown";
    case "reactive_fallback":
      return "Safety Fallback";
    case "campaign_pinned":
      return "Pinned Campaign";
    case "turn_override":
      return "Manual Override";
    case "chapter_inherited":
      return "Inherited from Turns";
    case "chapter_default":
      return "Chapter Model";
    default:
      return source;
  }
}

export function formatClassifierModeLabel(
  mode?: RoutingClassifierMode | null
): string {
  switch (mode) {
    case "phase1_piggyback":
      return "Phase 1 Piggyback";
    case "standalone":
      return "Dedicated Classifier";
    case "skipped":
      return "Skipped";
    default:
      return "Not recorded";
  }
}

export function hasMeaningfulRoutingData(
  routing?: TurnRoutingDecision | null
): boolean {
  if (!routing) return false;
  if (
    isNonPrimaryRoutingDecision(routing) ||
    routing.fallback_triggered ||
    Boolean(routing.warning)
  ) {
    return true;
  }
  if ((routing.classification_scores?.length ?? 0) > 0) {
    return true;
  }
  return (
    routing.classifier_mode === "phase1_piggyback" ||
    routing.classifier_mode === "standalone" ||
    routing.classifier_mode === "skipped"
  );
}

export function isNonPrimaryRoutingDecision(
  decision?: TurnRoutingDecision | null
): boolean {
  if (!decision) return false;
  return Boolean(
    decision.rule_id ||
      (decision.source !== "primary" && decision.source !== "turn_override") ||
      decision.fallback_triggered
  );
}

export function formatStickyRouteStatusText(
  decision?: TurnRoutingDecision | null
): string | null {
  if (!decision || decision.sticky_cooldown_remaining <= 0 || !decision.rule_name) {
    return null;
  }
  const n = decision.sticky_cooldown_remaining;
  return `Routed: ${decision.rule_name} · ${n} turn${n === 1 ? "" : "s"} left`;
}

export function shouldWarnMirroredClerk(
  rule: ModelRoutingRule,
  clerkMirrorsActor: boolean
): boolean {
  return clerkMirrorsActor && rule.scope === "actor_only";
}
