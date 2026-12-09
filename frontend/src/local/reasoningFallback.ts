/**
 * OpenRouter / NanoGPT reasoning-suppression payload selection and 400 retry step-down ladder.
 */

export function selectInitialDisableReasoning(
  supportedEfforts?: string[] | null
): Record<string, unknown> {
  const efforts = new Set(
    (supportedEfforts ?? [])
      .map((e) => String(e).trim().toLowerCase())
      .filter(Boolean)
  );
  if (efforts.size > 0) {
    if (efforts.has("none")) return { effort: "none" };
    if (efforts.has("minimal")) return { effort: "minimal", exclude: true };
    if (efforts.has("low")) return { effort: "low", exclude: true };
    return { exclude: true };
  }
  return { effort: "none" };
}

export function nextReasoningFallbackPayload(
  activePayload: Record<string, unknown>,
  errTextLower: string
): Record<string, unknown> | null {
  if (
    !("reasoning" in activePayload) ||
    (!errTextLower.includes("reasoning") &&
      !errTextLower.includes("effort") &&
      !errTextLower.includes("thinking"))
  ) {
    return null;
  }
  const reasoning = activePayload.reasoning as Record<string, unknown> | undefined;
  const effort =
    reasoning && typeof reasoning.effort === "string"
      ? reasoning.effort.trim().toLowerCase()
      : "";
  if (effort === "none") {
    return { ...activePayload, reasoning: { effort: "minimal", exclude: true } };
  }
  if (effort === "minimal") {
    return { ...activePayload, reasoning: { effort: "low", exclude: true } };
  }
  if (effort === "low") {
    return { ...activePayload, reasoning: { exclude: true } };
  }
  const retry = { ...activePayload };
  delete retry.reasoning;
  return retry;
}
