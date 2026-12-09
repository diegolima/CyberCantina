import { describe, expect, it } from "vitest";
import type { WorkspaceGmProposal } from "../../types";
import {
  buildEditedValuesPayload,
  checkOpenModalDirtyConflict,
  clearSelectedChangeIds,
  formatProposalTargetKindLabel,
  formatProposalValueSummary,
  getDefaultSelectedChangeIds,
  getEffectiveChangeValue,
  mergeObjectSubfieldEdit,
  selectAllChangeIds,
  toggleChangeId,
} from "../workspaceGmProposalHelpers";

function makeProposal(
  overrides: Partial<WorkspaceGmProposal> = {}
): WorkspaceGmProposal {
  return {
    proposal_id: "wprop_test_1",
    domain: "asset",
    target_kind: "character",
    operation: "update",
    target_id: "char_1",
    target_label: "Mira",
    summary: "Polish tagline and personality tags.",
    will_fork_cow: false,
    campaigns_using: 0,
    base_snapshot_hash: "abc123",
    status: "pending",
    applied_change_ids: [],
    changes: [
      {
        change_id: "chg_01",
        field_path: "tagline",
        op: "set",
        label: "Tagline",
        value_kind: "string",
        before: "Old tagline",
        after: "Smuggler of Iron Harbor",
        editable_inline: true,
        rationale: "Sharper role hook",
        item_status: "pending",
      },
      {
        change_id: "chg_02",
        field_path: "tags",
        op: "set",
        label: "Tags",
        value_kind: "string_list",
        before: ["smuggler"],
        after: ["smuggler", "harbor"],
        editable_inline: true,
        rationale: "Better filtering",
        item_status: "pending",
      },
      {
        change_id: "chg_03",
        field_path: "memory_shards",
        op: "add_item",
        label: "Add Memory Shard: Drydock",
        target_id: "shard_new",
        value_kind: "object",
        before: null,
        after: {
          id: "shard_new",
          title: "Drydock Fire",
          content: "Lost her skiff.",
          keywords: ["fire"],
        },
        editable_inline: true,
        rationale: "Backstory anchor",
        item_status: "pending",
      },
    ],
    ...overrides,
  };
}

describe("workspaceGmProposalHelpers", () => {
  it("supports selection toggles, select all, and clear", () => {
    const prop = makeProposal();
    expect(getDefaultSelectedChangeIds(prop)).toEqual([
      "chg_01",
      "chg_02",
      "chg_03",
    ]);
    expect(toggleChangeId(["chg_01", "chg_02"], "chg_02")).toEqual(["chg_01"]);
    expect(toggleChangeId(["chg_01"], "chg_03")).toEqual(["chg_01", "chg_03"]);
    expect(selectAllChangeIds(prop)).toEqual(["chg_01", "chg_02", "chg_03"]);
    expect(clearSelectedChangeIds()).toEqual([]);
  });

  it("merges allowlisted inline object edits while stripping blocked subfields & unselected changes", () => {
    const prop = makeProposal();
    const mergedObj = mergeObjectSubfieldEdit(
      prop.changes[2].after,
      {},
      "chg_03",
      "title",
      "Drydock Inferno"
    );
    expect(mergedObj.title).toBe("Drydock Inferno");

    // Non-allowlisted subfield must be ignored
    const blockedObj = mergeObjectSubfieldEdit(
      mergedObj,
      { chg_03: mergedObj },
      "chg_03",
      "world_id",
      "evil_world"
    );
    expect(blockedObj.world_id).toBeUndefined();

    const editedMap = {
      chg_01: "Master Smuggler",
      chg_02: ["smuggler", "harbor", "pilot"],
      chg_03: { ...mergedObj, id: "hijack_id", title: "Drydock Inferno" },
    };
    const payload = buildEditedValuesPayload(
      ["chg_01", "chg_03"],
      editedMap,
      prop.changes
    );
    expect(payload).toEqual({
      chg_01: "Master Smuggler",
      chg_03: { title: "Drydock Inferno", content: "Lost her skiff.", keywords: ["fire"] },
    });
    expect(getEffectiveChangeValue(prop.changes[0], editedMap)).toBe(
      "Master Smuggler"
    );
  });

  it("enforces dirty-modal blocking per modal & blocks any note proposal when Notes is dirty", () => {
    const baseOpen = {
      world: { isOpen: false, entityId: null, isDirty: false },
      character: { isOpen: false, entityId: null, isDirty: false },
      persona: { isOpen: false, entityId: null, isDirty: false },
      notes: { isOpen: false, isDirty: false },
    };

    const charProp = makeProposal({ target_kind: "character", target_id: "char_1" });
    expect(checkOpenModalDirtyConflict(charProp, baseOpen)).toBeNull();
    expect(
      checkOpenModalDirtyConflict(charProp, {
        ...baseOpen,
        character: { isOpen: true, entityId: "char_1", isDirty: true },
      })
    ).toContain("Character Inspector");
    expect(
      checkOpenModalDirtyConflict(charProp, {
        ...baseOpen,
        character: { isOpen: true, entityId: "char_OTHER", isDirty: true },
      })
    ).toBeNull();

    // Any note create or update proposal must be blocked whenever NotesModal is open & dirty
    const createNoteProp = makeProposal({
      domain: "note",
      target_kind: "note",
      operation: "create",
      target_id: null,
      target_label: "New Note",
    });
    expect(
      checkOpenModalDirtyConflict(createNoteProp, {
        ...baseOpen,
        notes: { isOpen: true, isDirty: true },
      })
    ).toContain("Notes");
    expect(
      checkOpenModalDirtyConflict(createNoteProp, {
        ...baseOpen,
        notes: { isOpen: true, isDirty: false },
      })
    ).toBeNull();
  });

  it("formats target labels and value summaries cleanly", () => {
    expect(formatProposalTargetKindLabel("world")).toBe("World");
    expect(formatProposalTargetKindLabel("note")).toBe("Note");
    expect(formatProposalValueSummary(["a", "b"])).toBe("a, b");
    expect(formatProposalValueSummary(false)).toBe("Disabled (false)");
  });
});
