import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { WorkspaceGmProposal } from "../../types";
import { WorkspaceGmChangeRow } from "../workspaceGm/WorkspaceGmChangeRow";
import { WorkspaceGmProposalCard } from "../workspaceGm/WorkspaceGmProposalCard";
import changeRowRaw from "../workspaceGm/WorkspaceGmChangeRow.tsx?raw";

function makeProposal(
  overrides: Partial<WorkspaceGmProposal> = {}
): WorkspaceGmProposal {
  return {
    proposal_id: "wprop_ui_1",
    domain: "asset",
    target_kind: "character",
    operation: "update",
    target_id: "char_1",
    target_label: "Mira Vance",
    summary: "Sharpen tagline and add harbor tags.",
    will_fork_cow: true,
    campaigns_using: 2,
    base_snapshot_hash: "snap123",
    status: "pending",
    applied_change_ids: [],
    changes: [
      {
        change_id: "chg_01",
        field_path: "tagline",
        op: "set",
        label: "Tagline",
        value_kind: "string",
        before: "Dock runner",
        after: "Veteran harbor smuggler",
        editable_inline: true,
        rationale: "Highlights experience",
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
        rationale: "Match Harbor setting",
        item_status: "pending",
      },
    ],
    ...overrides,
  };
}

describe("WorkspaceGmProposalCard & WorkspaceGmChangeRow", () => {
  it("renders pending checklist card with Before/After diffs, CoW notice, and Apply Selected button", () => {
    const html = renderToStaticMarkup(
      <WorkspaceGmProposalCard
        messageId="msg_1"
        proposal={makeProposal()}
        errorMessage={null}
      />
    );
    expect(html).toContain("Mira Vance");
    expect(html).toContain("Pending Review");
    expect(html).toContain("Copy-on-Write copy");
    expect(html).toContain("2 campaigns");
    expect(html).toContain("Dock runner");
    expect(html).toContain("Veteran harbor smuggler");
    expect(html).toContain("Select all");
    expect(html).toContain("Apply Selected (2)");
    expect(html).toContain("Dismiss");

    const noteCreateHtml = renderToStaticMarkup(
      <WorkspaceGmProposalCard
        messageId="msg_note"
        proposal={makeProposal({
          domain: "note",
          target_kind: "note",
          operation: "create",
          target_id: null,
          target_label: "Session Log",
          will_fork_cow: true,
          campaigns_using: 2,
        })}
      />
    );
    expect(noteCreateHtml).toContain("Session Log");
    expect(noteCreateHtml).not.toContain("Copy-on-Write copy");
  });

  it("renders dirty-modal conflict alert Banner and hides actions when resolved", () => {
    const conflictHtml = renderToStaticMarkup(
      <WorkspaceGmProposalCard
        messageId="msg_1"
        proposal={makeProposal({ will_fork_cow: false, campaigns_using: 0 })}
        errorMessage="You have unsaved edits open in Character Inspector for this character."
      />
    );
    expect(conflictHtml).toContain("role=\"alert\"");
    expect(conflictHtml).toContain("Character Inspector");

    const appliedHtml = renderToStaticMarkup(
      <WorkspaceGmProposalCard
        messageId="msg_1"
        proposal={makeProposal({
          status: "partially_applied",
          applied_target_id: "char_cow_2",
          applied_change_ids: ["chg_01"],
          changes: [
            { ...makeProposal().changes[0], item_status: "applied" },
            { ...makeProposal().changes[1], item_status: "skipped" },
          ],
        })}
      />
    );
    expect(appliedHtml).toContain("Partially Applied");
    expect(appliedHtml).toContain("char_cow_2");
    expect(appliedHtml).toContain("Applied");
    expect(appliedHtml).toContain("Skipped");
    expect(appliedHtml).not.toContain("Apply Selected");
  });

  it("uses TagChipsInput rather than comma-joined <input> for string_list inline editing", () => {
    expect(changeRowRaw).toContain("TagChipsInput");
    expect(changeRowRaw).not.toMatch(/\.join\(["']\s*,\s*["']\)/);

    const rowHtml = renderToStaticMarkup(
      <WorkspaceGmChangeRow
        change={makeProposal().changes[1]}
        isPendingCard
        isSelected
        isBusy={false}
        editedMap={{}}
        onToggleSelected={() => {}}
        onUpdateEditedValue={() => {}}
      />
    );
    expect(rowHtml).toContain("harbor");
    expect(rowHtml).toContain("Before");
    expect(rowHtml).toContain("After");
  });
});
