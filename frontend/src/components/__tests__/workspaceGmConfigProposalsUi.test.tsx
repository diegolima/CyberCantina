import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { SettingsUpdateResponse, WorkspaceGmChangeItem, WorkspaceGmProposal } from "../../types";
import { stripSettingsUpdateMeta } from "../auth/AdminModal";
import { WorkspaceGmChangeRow } from "../workspaceGm/WorkspaceGmChangeRow";
import { WorkspaceGmProposalCard } from "../workspaceGm/WorkspaceGmProposalCard";
import changeRowRaw from "../workspaceGm/WorkspaceGmChangeRow.tsx?raw";

function makeConfigProposal(): WorkspaceGmProposal {
  const changes: WorkspaceGmChangeItem[] = [
    {
      change_id: "chg_pair",
      field_path: "actor_profile.provider_model",
      op: "set",
      label: "Global Actor Provider & Model",
      value_kind: "object",
      before: { provider_id: "prov_1", model: "llama3.1:8b" },
      after: { provider_id: "prov_1", model: "qwen2.5:14b" },
      editable_inline: false,
      rationale: "Better long-form consistency",
      item_status: "pending",
    },
    {
      change_id: "chg_bool",
      field_path: "gm_tools_enabled",
      op: "set",
      label: "Neuromancer Native Tools",
      value_kind: "boolean",
      before: false,
      after: true,
      editable_inline: false,
      rationale: "Allow workspace tool calls",
      item_status: "pending",
    },
    {
      change_id: "chg_role",
      field_path: "gm_model_role",
      op: "set",
      label: "Neuromancer Model Role",
      value_kind: "string",
      before: "primary",
      after: "clerk",
      allowed_values: ["primary", "clerk"],
      editable_inline: true,
      rationale: "Fast triage",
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
      rationale: "Room for longer chapters",
      item_status: "pending",
    },
  ];
  return {
    proposal_id: "wprop_cfg_1",
    domain: "config",
    target_kind: "settings_section",
    operation: "update",
    target_id: "global_models",
    target_label: "Global Models & Chapter Defaults",
    summary: "Tune actor model, context window, and GM role.",
    will_fork_cow: false,
    campaigns_using: 0,
    base_snapshot_hash: "cfghash1",
    base_version: 2,
    status: "pending",
    applied_change_ids: [],
    changes,
  };
}

describe("Config proposal UI cards & inline rows", () => {
  it("renders coupled provider_model read-only diff and Edit button only for editable items", () => {
    const prop = makeConfigProposal();
    const html = renderToStaticMarkup(
      <WorkspaceGmProposalCard messageId="msg_cfg" proposal={prop} />
    );
    expect(html).toContain("Global Models &amp; Chapter Defaults");
    expect(html).toContain("prov_1 / llama3.1:8b");
    expect(html).toContain("prov_1 / qwen2.5:14b");
    expect(html).toContain("Enabled (true)");
    expect(html).not.toContain("Edit Neuromancer Native Tools");
    expect(html).not.toContain("Edit Global Actor Provider &amp; Model");
    expect(html).toContain("Edit Neuromancer Model Role");
    expect(html).toContain("Edit Chapter Context Size");
  });

  it("includes number, nullable clear checkbox, and select editor branches in WorkspaceGmChangeRow", () => {
    expect(changeRowRaw).toContain('change.value_kind === "number"');
    expect(changeRowRaw).toContain("Clear / Inherit default");
    expect(changeRowRaw).toContain("<select");
    expect(changeRowRaw).toContain('change.value_kind !== "boolean"');

    const rowHtml = renderToStaticMarkup(
      <WorkspaceGmChangeRow
        change={makeConfigProposal().changes[3]}
        isPendingCard
        isSelected
        isBusy={false}
        editedMap={{}}
        onToggleSelected={() => {}}
        onUpdateEditedValue={() => {}}
      />
    );
    expect(rowHtml).toContain("32768");
  });

  it("strips response-only metadata in stripSettingsUpdateMeta and supports nullable string Clear control", () => {
    const mockUpdated = {
      settings_revision: 5,
      gm_model_role: "clerk",
      embedding_reindex_required: true,
      stale_embedding_entries: 3,
    } as unknown as SettingsUpdateResponse;
    const cleaned = stripSettingsUpdateMeta(mockUpdated);
    expect("embedding_reindex_required" in cleaned).toBe(false);
    expect("stale_embedding_entries" in cleaned).toBe(false);
    expect(cleaned.settings_revision).toBe(5);
    expect(changeRowRaw).toContain("numberDraft");
    expect(changeRowRaw).toContain("isNullableStringClear");
  });
});
