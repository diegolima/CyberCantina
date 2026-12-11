import type {
  PersonaKnowledgeProvenance,
  PersonaRecord,
  PersonaTurnStateSnapshot,
} from "../../../types";

export interface ResolvePersonaKnowledgeLabelParams {
  key: string;
  personaSnapshot?: PersonaRecord | null;
  personaTurnState?: PersonaTurnStateSnapshot | null;
  provenance?: PersonaKnowledgeProvenance | null;
}

/**
 * Resolve a human-readable display label for an unlocked Knowledge of You key.
 * Priority: secret age -> live runtime items -> campaign-start snapshot items ->
 * snapshot lore entries -> persisted provenance display_label -> raw key fallback.
 */
export function resolvePersonaKnowledgeLabel({
  key,
  personaSnapshot = null,
  personaTurnState = null,
  provenance = null,
}: ResolvePersonaKnowledgeLabelParams): string {
  const cleanAge = typeof personaSnapshot?.age === "string" ? personaSnapshot.age.trim() : "";
  if (key === "age" && cleanAge) {
    return `Age: ${cleanAge}`;
  }

  if (personaTurnState) {
    const liveItem = [
      ...(personaTurnState.equipped ?? []),
      ...(personaTurnState.inventory ?? []),
    ].find((it) => it.id === key);
    if (liveItem && liveItem.name.trim()) {
      return `Item: ${liveItem.name.trim()}`;
    }
  }

  if (personaSnapshot) {
    const snapItem = [
      ...(personaSnapshot.equipped ?? []),
      ...(personaSnapshot.inventory ?? []),
    ].find((it) => it.id === key);
    if (snapItem && snapItem.name.trim()) {
      return `Item: ${snapItem.name.trim()}`;
    }
    const lore = (personaSnapshot.lore_entries ?? []).find((l) => l.id === key);
    if (lore && lore.title.trim()) {
      return `Lore: ${lore.title.trim()}`;
    }
  }

  const provLabel =
    typeof provenance?.display_label === "string"
      ? provenance.display_label.trim()
      : "";
  if (provLabel) {
    return provLabel;
  }

  return key;
}
