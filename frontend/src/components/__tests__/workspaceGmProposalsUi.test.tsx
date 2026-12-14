import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { WorkspaceGmProposal } from "../../types";
import { WorkspaceGmChangeRow } from "../workspaceGm/WorkspaceGmChangeRow";
import {
  WorkspaceGmProposalCard,
  shouldWorkspaceProposalBeExpanded,
} from "../workspaceGm/WorkspaceGmProposalCard";
import proposalCardRaw from "../workspaceGm/WorkspaceGmProposalCard.tsx?raw";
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
    expect(html).toContain("wgm-prop-row--selected");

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

    const bundledHtml = renderToStaticMarkup(
      <WorkspaceGmProposalCard
        messageId="msg_bundled"
        proposal={makeProposal({
          target_kind: "character",
          target_scope: "world_bundled",
          target_world_id: "w_1",
          target_world_name: "Neon Harbor",
        })}
      />
    );
    expect(bundledHtml).toContain("World Cast · Neon Harbor");
  });

  it("renders dirty-modal conflict alert, collapsed resolved history default, and expanded resolved item fills", () => {
    const conflictHtml = renderToStaticMarkup(
      <WorkspaceGmProposalCard
        messageId="msg_1"
        proposal={makeProposal({ will_fork_cow: false, campaigns_using: 0 })}
        errorMessage="You have unsaved edits open in Character Inspector for this character."
      />
    );
    expect(conflictHtml).toContain("role=\"alert\"");
    expect(conflictHtml).toContain("Character Inspector");

    const partialProposal = makeProposal({
      status: "partially_applied",
      applied_target_id: "char_cow_2",
      applied_change_ids: ["chg_01"],
      changes: [
        { ...makeProposal().changes[0], item_status: "applied" },
        { ...makeProposal().changes[1], item_status: "skipped" },
      ],
    });

    const collapsedHtml = renderToStaticMarkup(
      <WorkspaceGmProposalCard messageId="msg_1" proposal={partialProposal} />
    );
    expect(collapsedHtml).toContain("wgm-proposal-card--collapsed");
    expect(collapsedHtml).toContain('aria-expanded="false"');
    expect(collapsedHtml).toContain("Partially Applied (1/2)");
    expect(collapsedHtml).toContain("CoW copy");
    expect(collapsedHtml).not.toContain("Dock runner");
    expect(collapsedHtml).not.toContain("Apply Selected");

    const expandedHtml = renderToStaticMarkup(
      <WorkspaceGmProposalCard
        messageId="msg_1"
        proposal={partialProposal}
        defaultExpanded
      />
    );
    expect(expandedHtml).toContain('aria-expanded="true"');
    expect(expandedHtml).toContain("wgm-proposal-card--partially_applied");
    expect(expandedHtml).toContain("wgm-prop-row--applied");
    expect(expandedHtml).toContain("wgm-prop-row--skipped");
    expect(expandedHtml).toContain("char_cow_2");
    expect(expandedHtml).toContain("Applied");
    expect(expandedHtml).toContain("Skipped");
    expect(expandedHtml).not.toContain("Apply Selected");

    const dismissedHtml = renderToStaticMarkup(
      <WorkspaceGmProposalCard
        messageId="msg_1"
        proposal={makeProposal({
          status: "dismissed",
          changes: makeProposal().changes.map((c) => ({
            ...c,
            item_status: "skipped",
          })),
        })}
        defaultExpanded
      />
    );
    expect(dismissedHtml).toContain("wgm-proposal-card--dismissed");
    expect(dismissedHtml).toContain("Dismissed");
    expect(dismissedHtml).toContain("wgm-prop-row--skipped");
  });

  it("uses TagChipsInput rather than comma-joined <input> for string_list inline editing and marks unchecked pending rows", () => {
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
    expect(rowHtml).toContain("wgm-prop-row--selected");
    expect(rowHtml).toContain("harbor");
    expect(rowHtml).toContain("Before");
    expect(rowHtml).toContain("After");

    const uncheckedRowHtml = renderToStaticMarkup(
      <WorkspaceGmChangeRow
        change={makeProposal().changes[1]}
        isPendingCard
        isSelected={false}
        isBusy={false}
        editedMap={{}}
        onToggleSelected={() => {}}
        onUpdateEditedValue={() => {}}
      />
    );
    expect(uncheckedRowHtml).toContain("wgm-prop-row--unchecked");
    expect(uncheckedRowHtml).toContain("Skipping");
  });

  it("auto-collapses WorkspaceGmProposalCard across all terminal statuses while honoring defaultExpanded", () => {
    expect(shouldWorkspaceProposalBeExpanded("pending")).toBe(true);
    expect(shouldWorkspaceProposalBeExpanded("applied")).toBe(false);
    expect(shouldWorkspaceProposalBeExpanded("partially_applied")).toBe(false);
    expect(shouldWorkspaceProposalBeExpanded("dismissed")).toBe(false);
    expect(shouldWorkspaceProposalBeExpanded("applied", true)).toBe(true);
    expect(shouldWorkspaceProposalBeExpanded("pending", false)).toBe(false);
    expect(proposalCardRaw).toContain("[proposal.proposal_id, proposal.status]");

    const appliedCollapsedHtml = renderToStaticMarkup(
      <WorkspaceGmProposalCard
        messageId="msg_applied"
        proposal={makeProposal({
          status: "applied",
          applied_target_id: "char_cow_3",
          applied_change_ids: ["chg_01", "chg_02"],
          changes: makeProposal().changes.map((c) => ({
            ...c,
            item_status: "applied",
          })),
        })}
      />
    );
    expect(appliedCollapsedHtml).toContain("wgm-proposal-card--collapsed");
    expect(appliedCollapsedHtml).toContain('aria-expanded="false"');
    expect(appliedCollapsedHtml).toContain("Applied (2/2)");
    expect(appliedCollapsedHtml).toContain("CoW copy");
  });
});
