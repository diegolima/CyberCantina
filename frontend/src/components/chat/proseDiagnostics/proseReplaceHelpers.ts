import type {
  ProseReplacePreviewResponse,
  ProseReplacePreviewTurn,
  ProseReplaceTurnEditItem,
} from "../../../types";

export interface ProseReplacePrefill {
  searchText: string;
  variants?: string[];
  nonce: number;
}

export function buildCheckedPreviewTurnIds(
  preview: ProseReplacePreviewResponse | null,
): Set<string> {
  const checked = new Set<string>();
  if (!preview) return checked;
  for (const m of preview.matches) {
    if (!m.would_become_empty) {
      checked.add(m.turn_id);
    }
  }
  return checked;
}

export function resolveOverrideProse(
  turn: ProseReplacePreviewTurn,
  overridesByTurnId: Readonly<Record<string, string>>,
): string {
  return Object.prototype.hasOwnProperty.call(overridesByTurnId, turn.turn_id)
    ? overridesByTurnId[turn.turn_id]
    : turn.proposed_raw_prose;
}

export function countSelectedMatches(
  preview: ProseReplacePreviewResponse | null,
  checkedIds: ReadonlySet<string>,
  overridesByTurnId?: Readonly<Record<string, string>>,
): { selectedTurns: number; selectedMatches: number } {
  if (!preview) return { selectedTurns: 0, selectedMatches: 0 };
  let selectedTurns = 0;
  let selectedMatches = 0;
  for (const m of preview.matches) {
    if (!checkedIds.has(m.turn_id)) continue;
    if (
      overridesByTurnId &&
      !resolveOverrideProse(m, overridesByTurnId).trim()
    ) {
      continue;
    }
    selectedTurns += 1;
    selectedMatches += m.match_count;
  }
  return { selectedTurns, selectedMatches };
}

export function buildApplyEditsPayload(
  preview: ProseReplacePreviewResponse,
  checkedIds: ReadonlySet<string>,
  overridesByTurnId: Readonly<Record<string, string>>,
): ProseReplaceTurnEditItem[] {
  const edits: ProseReplaceTurnEditItem[] = [];
  for (const m of preview.matches) {
    if (!checkedIds.has(m.turn_id)) continue;
    const candidate = resolveOverrideProse(m, overridesByTurnId).trim();
    if (!candidate) continue;
    edits.push({
      turn_id: m.turn_id,
      expected_current_prose: m.current_raw_prose,
      new_prose: candidate,
    });
  }
  return edits;
}
