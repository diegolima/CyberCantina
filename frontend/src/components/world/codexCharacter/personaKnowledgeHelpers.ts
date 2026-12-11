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
  if (key === "age" && personaSnapshot?.age) {
    return `Age: ${personaSnapshot.age}`;
  }

  if (personaTurnState) {
    const liveItem = [
      ...(personaTurnState.equipped ?? []),
      ...(personaTurnState.inventory ?? []),
    ].find((it) => it.id === key);
    if (liveItem) {
      return `Item: ${liveItem.name}`;
    }
  }

  if (personaSnapshot) {
    const snapItem = [
      ...(personaSnapshot.equipped ?? []),
      ...(personaSnapshot.inventory ?? []),
    ].find((it) => it.id === key);
    if (snapItem) {
      return `Item: ${snapItem.name}`;
    }
    const lore = (personaSnapshot.lore_entries ?? []).find((l) => l.id === key);
    if (lore) {
      return `Lore: ${lore.title}`;
    }
  }

  const provLabel = provenance?.display_label?.trim();
  if (provLabel) {
    return provLabel;
  }

  return key;
}
