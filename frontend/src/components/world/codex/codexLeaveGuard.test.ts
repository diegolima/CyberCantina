import { describe, expect, it } from "vitest";
import type { LoreNode } from "../../../types";
import {
  CODEX_SCHEDULE_LEAVE_GUARD_PROMPT,
  resolveExternalFocusEntryKey,
  shouldGuardCodexNavigation,
} from "./codexLeaveGuard";

describe("codexLeaveGuard", () => {
  it("guards when codex-schedule is dirty and destination differs or leaves two-pane mode", () => {
    expect(
      shouldGuardCodexNavigation({
        hasUnsavedCodexEditor: true,
        currentEntryKey: "character:c1",
        nextEntryKey: "character:c2",
      })
    ).toBe(true);

    expect(
      shouldGuardCodexNavigation({
        hasUnsavedCodexEditor: true,
        currentEntryKey: "character:c1",
        nextEntryKey: "lore-1",
      })
    ).toBe(true);

    expect(
      shouldGuardCodexNavigation({
        hasUnsavedCodexEditor: true,
        currentEntryKey: "character:c1",
        nextEntryKey: null,
        leavingTwoPane: true,
      })
    ).toBe(true);

    // Leaving two-pane view (e.g., Search All / clearing global search) guards even when entry key stays equal.
    expect(
      shouldGuardCodexNavigation({
        hasUnsavedCodexEditor: true,
        currentEntryKey: "character:c1",
        nextEntryKey: "character:c1",
        leavingTwoPane: true,
      })
    ).toBe(true);
  });

  it("allows clean navigation and same-entry re-focus without prompting", () => {
    expect(
      shouldGuardCodexNavigation({
        hasUnsavedCodexEditor: true,
        currentEntryKey: "character:c1",
        nextEntryKey: "character:c1",
      })
    ).toBe(false);

    expect(
      shouldGuardCodexNavigation({
        hasUnsavedCodexEditor: false,
        currentEntryKey: "character:c1",
        nextEntryKey: "character:c2",
        leavingTwoPane: true,
      })
    ).toBe(false);
  });

  it("resolves target entry keys for externalFocusRequest variants", () => {
    const loreNodes: LoreNode[] = [
      {
        id: "lore_42",
        world_id: "w1",
        title: "Ancient Pact",
        category: "history",
        content: "Details",
        entity_tags: ["pact"],
      },
    ];

    expect(
      resolveExternalFocusEntryKey(
        { kind: "character", characterId: "char-9", nonce: 1 },
        loreNodes
      )
    ).toBe("character:char-9");
    expect(
      resolveExternalFocusEntryKey(
        { kind: "persona", personaId: "pers-3", nonce: 2 },
        loreNodes
      )
    ).toBe("persona:pers-3");
    expect(
      resolveExternalFocusEntryKey(
        { kind: "location", locationId: "loc-7", nonce: 3 },
        loreNodes
      )
    ).toBe("location:loc-7");
    expect(
      resolveExternalFocusEntryKey({ loreId: "lore_42", nonce: 4 }, loreNodes)
    ).toBe("lore_42");
    expect(
      resolveExternalFocusEntryKey({ loreId: "missing", nonce: 5 }, loreNodes)
    ).toBeNull();
  });

  it("provides stable NavigationGuardModal prompt copy", () => {
    expect(CODEX_SCHEDULE_LEAVE_GUARD_PROMPT.confirmLabel).toBe("Discard & Switch");
    expect(CODEX_SCHEDULE_LEAVE_GUARD_PROMPT.cancelLabel).toBe("Stay");
  });
});
