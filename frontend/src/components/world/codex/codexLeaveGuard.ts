import type { LoreNode, NavigationGuardPrompt } from "../../../types";
import type { CodexFocusRequest } from "../../../types/appShell";
import type { CodexCampaignCharacterEntry } from "../codexHelpers";
import {
  DEFAULT_MECHANICS_TOPIC_ID,
  getMechanicsArticle,
} from "../mechanics/mechanicsHelpers";

export interface ShouldGuardCodexNavigationParams {
  hasUnsavedCodexEditor: boolean;
  currentEntryKey: string | null;
  nextEntryKey: string | null;
  leavingTwoPane?: boolean;
}

/**
 * Prompt surfaced when leaving a character whose Schedule tab has unsaved edits.
 * Shares NavigationGuardModal copy style used across modals.
 */
export const CODEX_SCHEDULE_LEAVE_GUARD_PROMPT: NavigationGuardPrompt = {
  kind: "overlay",
  title: "Discard unsaved schedule changes?",
  message:
    "You have unsaved schedule edits for this character. Discard them and switch views?",
  confirmLabel: "Discard & Switch",
  cancelLabel: "Stay",
};

/**
 * Returns true when navigating inside WorldCodexTab would unmount an active
 * dirty sub-editor (switching entries, changing sections, returning to Hub, or
 * clearing global search back to Hub). Same-entry clicks/focuses pass through.
 */
export function shouldGuardCodexNavigation({
  hasUnsavedCodexEditor,
  currentEntryKey,
  nextEntryKey,
  leavingTwoPane = false,
}: ShouldGuardCodexNavigationParams): boolean {
  if (!hasUnsavedCodexEditor) {
    return false;
  }
  if (leavingTwoPane) {
    return true;
  }
  return nextEntryKey !== currentEntryKey;
}

/** Resolves the Codex entry key targeted by an incoming externalFocusRequest. */
export function resolveExternalFocusEntryKey(
  req: CodexFocusRequest,
  loreNodes: readonly LoreNode[]
): string | null {
  if (req.kind === "character") return `character:${req.characterId}`;
  if (req.kind === "persona") return `persona:${req.personaId}`;
  if (req.kind === "mechanics") {
    const targetArticle = getMechanicsArticle(req.topicId);
    return `mechanics:${targetArticle?.id ?? DEFAULT_MECHANICS_TOPIC_ID}`;
  }
  if (req.kind === "location") return `location:${req.locationId}`;
  const target = loreNodes.find((ln) => ln.id === req.loreId);
  return target ? target.id : null;
}

/** Preserves the active dirty character detail when filtered out of search results. */
export function resolveSelectedCodexCharacterFallback(params: {
  selectedEntryKey: string | null;
  hasUnsavedCodexEditor: boolean;
  campaignCharacters: readonly CodexCampaignCharacterEntry[];
}): CodexCampaignCharacterEntry | null {
  if (!params.hasUnsavedCodexEditor || !params.selectedEntryKey) {
    return null;
  }
  if (!params.selectedEntryKey.startsWith("character:")) {
    return null;
  }
  const charId = params.selectedEntryKey.slice("character:".length);
  return params.campaignCharacters.find((c) => c.record.id === charId) ?? null;
}
