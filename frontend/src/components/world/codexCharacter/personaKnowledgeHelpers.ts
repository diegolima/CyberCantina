import type {
  CharacterRecord,
  CharacterStateSnapshot,
  PersonaKnowledgeProvenance,
  PersonaRecord,
  PersonaTurnStateSnapshot,
} from "../../../types";

export interface ResolvePersonaKnowledgeLabelParams {
  key: string;
  personaSnapshot?: PersonaRecord | null;
  personaTurnState?: PersonaTurnStateSnapshot | null;
  subjectCharacter?: CharacterRecord | null;
  subjectState?: CharacterStateSnapshot | null;
  provenance?: PersonaKnowledgeProvenance | null;
}

/**
 * Resolve a human-readable display label for an unlocked secret disclosure key.
 * Priority: secret age -> live runtime items -> template/snapshot items ->
 * lore entries -> persisted provenance display_label -> raw key fallback.
 */
export function resolvePersonaKnowledgeLabel({
  key,
  personaSnapshot = null,
  personaTurnState = null,
  subjectCharacter = null,
  subjectState = null,
  provenance = null,
}: ResolvePersonaKnowledgeLabelParams): string {
  const cleanPersonaAge =
    typeof personaSnapshot?.age === "string" ? personaSnapshot.age.trim() : "";
  const cleanCharAge =
    typeof subjectCharacter?.age === "string" ? subjectCharacter.age.trim() : "";
  if (key === "age") {
    if (cleanCharAge) return `Age: ${cleanCharAge}`;
    if (cleanPersonaAge) return `Age: ${cleanPersonaAge}`;
  }

  if (subjectState) {
    const liveItem = [
      ...(subjectState.equipped ?? []),
      ...(subjectState.inventory ?? []),
    ].find((it) => it.id === key);
    if (liveItem && liveItem.name.trim()) {
      return `Item: ${liveItem.name.trim()}`;
    }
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

  if (subjectCharacter) {
    const baseItem = [
      ...(subjectCharacter.equipped ?? []),
      ...(subjectCharacter.inventory ?? []),
    ].find((it) => it.id === key);
    if (baseItem && baseItem.name.trim()) {
      return `Item: ${baseItem.name.trim()}`;
    }
    const lore = (subjectCharacter.lore_entries ?? []).find((l) => l.id === key);
    if (lore && lore.title.trim()) {
      return `Lore: ${lore.title.trim()}`;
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
