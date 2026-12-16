import { describe, expect, it } from "vitest";
import type { WorkspaceGmChangeItem, WorkspaceGmProposal } from "../../types";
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
    expect(formatProposalTargetKindLabel("settings_section")).toBe("Settings");
    expect(formatProposalValueSummary(["a", "b"])).toBe("a, b");
    expect(formatProposalValueSummary(false)).toBe("Disabled (false)");
    expect(formatProposalValueSummary(0)).toBe("0");
    expect(
      formatProposalValueSummary({ provider_id: "prov_ollama", model: "qwen2.5:14b" })
    ).toBe("prov_ollama / qwen2.5:14b");
  });

  it("handles number, nullable, enum, boolean non-editable, and profile/admin dirty conflicts", () => {
    const cfgProp = makeProposal({
      domain: "config",
      target_kind: "settings_section",
      target_id: "gm_settings",
      target_label: "Global Neuromancer Defaults",
      changes: [
        {
          change_id: "chg_temp",
          field_path: "gm_temperature",
          op: "set",
          label: "Temperature",
          value_kind: "number",
          before: 0.5,
          after: 0.35,
          min_value: 0,
          max_value: 2,
          nullable: false,
          editable_inline: true,
          rationale: "Focused",
          item_status: "pending",
        },
        {
          change_id: "chg_ctx",
          field_path: "chapter_context_size",
          op: "set",
          label: "Chapter Context Size",
          value_kind: "number",
          before: 16384,
          after: 32768,
          min_value: 4096,
          max_value: 131072,
          nullable: true,
          editable_inline: true,
          rationale: "Larger context",
          item_status: "pending",
        },
        {
          change_id: "chg_role",
          field_path: "gm_model_role",
          op: "set",
          label: "GM Role",
          value_kind: "string",
          before: "primary",
          after: "clerk",
          allowed_values: ["primary", "clerk"],
          editable_inline: true,
          rationale: "Faster",
          item_status: "pending",
        },
        {
          change_id: "chg_tools",
          field_path: "gm_tools_enabled",
          op: "set",
          label: "GM Tools Enabled",
          value_kind: "boolean",
          before: false,
          after: true,
          editable_inline: false,
          rationale: "Enable tools",
          item_status: "pending",
        },
      ],
    });

    const edited = buildEditedValuesPayload(
      ["chg_temp", "chg_ctx", "chg_role", "chg_tools"],
      {
        chg_temp: Number.NaN,
        chg_ctx: null,
        chg_role: "invalid_enum",
        chg_tools: false,
      },
      cfgProp.changes
    );
    expect(edited).toEqual({ chg_ctx: null });

    const validEdited = buildEditedValuesPayload(
      ["chg_temp", "chg_role"],
      { chg_temp: 0.4, chg_role: "primary" },
      cfgProp.changes
    );
    expect(validEdited).toEqual({ chg_temp: 0.4, chg_role: "primary" });

    const dirtyBase = {
      world: { isOpen: false, entityId: null, isDirty: false },
      character: { isOpen: false, entityId: null, isDirty: false },
      persona: { isOpen: false, entityId: null, isDirty: false },
      notes: { isOpen: false, isDirty: false },
      profile: { isOpen: true, isDirty: false },
      admin: { isOpen: true, isDirty: true },
    };
    expect(checkOpenModalDirtyConflict(cfgProp, dirtyBase)).toContain("Admin Panel");

    const userCfgProp = makeProposal({
      domain: "config",
      target_kind: "settings_section",
      target_id: "user_model_settings",
      target_label: "User Model & Memory Settings",
    });
    expect(checkOpenModalDirtyConflict(userCfgProp, dirtyBase)).toBeNull();
    expect(
      checkOpenModalDirtyConflict(userCfgProp, {
        ...dirtyBase,
        profile: { isOpen: true, isDirty: true },
      })
    ).toContain("Profile Preferences");

    // World, Persona, and Note (update) dirty-editor conflicts + nullable string clear
    const worldProp = makeProposal({
      target_kind: "world",
      target_id: "world_9",
      target_label: "Ironveil",
    });
    expect(
      checkOpenModalDirtyConflict(worldProp, {
        ...dirtyBase,
        world: { isOpen: true, entityId: "world_9", isDirty: true },
      })
    ).toContain("World");
    expect(
      checkOpenModalDirtyConflict(worldProp, {
        ...dirtyBase,
        world: { isOpen: true, entityId: "world_other", isDirty: true },
      })
    ).toBeNull();

    const personaProp = makeProposal({
      target_kind: "persona",
      target_id: "per_2",
      target_label: "Captain",
    });
    expect(
      checkOpenModalDirtyConflict(personaProp, {
        ...dirtyBase,
        persona: { isOpen: true, entityId: "per_2", isDirty: true },
      })
    ).toContain("Persona");

    const noteUpdateProp = makeProposal({
      domain: "note",
      target_kind: "note",
      operation: "update",
      target_id: "note_4",
      target_label: "Dock Log",
    });
    expect(
      checkOpenModalDirtyConflict(noteUpdateProp, {
        ...dirtyBase,
        notes: { isOpen: true, isDirty: true },
      })
    ).toContain("Notes");

    const nullableStrChg: WorkspaceGmChangeItem = {
      change_id: "chg_fallback",
      field_path: "model_routing.fallback_rule_id",
      op: "set",
      label: "Fallback Rule",
      value_kind: "string",
      before: "r1",
      after: "r2",
      nullable: true,
      editable_inline: true,
      rationale: "Clear fallback",
      item_status: "pending",
    };
    expect(
      buildEditedValuesPayload(["chg_fallback"], { chg_fallback: "" }, [nullableStrChg])
    ).toEqual({ chg_fallback: null });
    expect(
      buildEditedValuesPayload(["chg_fallback"], { chg_fallback: null }, [nullableStrChg])
    ).toEqual({ chg_fallback: null });
  });

  it("blocks matching bundled character proposals and parent world proposals when bundled cast editor is dirty", () => {
    const bundledCharProp = makeProposal({
      target_kind: "character",
      target_id: "char_local_1",
      target_label: "Old Jin",
      target_scope: "world_bundled",
      target_world_id: "world_1",
      target_world_name: "Neon Harbor",
    });
    const parentWorldProp = makeProposal({
      target_kind: "world",
      target_id: "world_1",
      target_label: "Neon Harbor",
    });
    const dirtyBundledState = {
      world: { isOpen: true, entityId: "world_1", isDirty: false },
      character: { isOpen: false, entityId: null, isDirty: false },
      bundledCharacter: {
        isOpen: true,
        entityId: "char_local_1",
        worldId: "world_1",
        surface: "quick_edit" as const,
        isDirty: true,
      },
      persona: { isOpen: false, entityId: null, isDirty: false },
      notes: { isOpen: false, isDirty: false },
    };

    expect(checkOpenModalDirtyConflict(bundledCharProp, dirtyBundledState)).toContain(
      "supporting cast"
    );
    expect(checkOpenModalDirtyConflict(parentWorldProp, dirtyBundledState)).toContain(
      "supporting cast"
    );
    expect(
      checkOpenModalDirtyConflict(parentWorldProp, {
        ...dirtyBundledState,
        bundledCharacter: {
          ...dirtyBundledState.bundledCharacter,
          isDirty: false,
        },
      })
    ).toBeNull();

    const createBundledProp = makeProposal({
      operation: "create",
      target_kind: "character",
      target_id: null,
      target_scope: "world_bundled",
      target_world_id: "world_1",
      target_label: "New Harbor Guard",
    });
    expect(
      checkOpenModalDirtyConflict(createBundledProp, dirtyBundledState)
    ).toBeNull();
  });
});
