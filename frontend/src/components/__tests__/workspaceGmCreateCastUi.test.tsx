import ReactDOMServer from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { WorkspaceGmProposal } from "../../types";
import { WorkspaceGmProposalCard } from "../workspaceGm/WorkspaceGmProposalCard";
import {
  clearSelectedChangeIds,
  toggleChangeId,
} from "../../utils/workspaceGmProposalHelpers";
import modalSyncSource from "../../hooks/useWorkspaceModalSync.ts?raw";

function makeCreateProposal(): WorkspaceGmProposal {
  return {
    proposal_id: "wprop_create_1",
    domain: "asset",
    target_kind: "character",
    operation: "create",
    target_id: null,
    target_label: "Dockhand Pip",
    target_scope: "world_bundled",
    target_world_id: "world_1",
    target_world_name: "Neon Harbor",
    summary: "Create Dockhand Pip at Pier 7.",
    will_fork_cow: false,
    campaigns_using: 0,
    base_snapshot_hash: "hash_1",
    status: "pending",
    applied_change_ids: [],
    changes: [
      {
        change_id: "chg_1",
        field_path: "name",
        op: "set",
        label: "Character Name",
        value_kind: "string",
        before: null,
        after: "Dockhand Pip",
        editable_inline: true,
        rationale: "Required",
        item_status: "pending",
      },
      {
        change_id: "chg_2",
        field_path: "tagline",
        op: "set",
        label: "Tagline",
        value_kind: "string",
        before: null,
        after: "Alert pier runner",
        editable_inline: true,
        rationale: "Required",
        item_status: "pending",
      },
      {
        change_id: "chg_3",
        field_path: "core_persona",
        op: "set",
        label: "Core Persona",
        value_kind: "multiline",
        before: null,
        after: "Knows every crane schedule by heart.",
        editable_inline: true,
        rationale: "Required",
        item_status: "pending",
      },
      {
        change_id: "chg_4",
        field_path: "voice_anchors",
        op: "add_item",
        label: "Voice Anchor · At pier",
        value_kind: "object",
        before: null,
        after: { context: "At pier", snippet: "Keep your boots dry, cap'n." },
        editable_inline: true,
        rationale: "Voice sample",
        item_status: "pending",
      },
    ],
  };
}

describe("Workspace GM world cast creation UI & sync", () => {
  it("locks required creation fields and renders object items without [object Object]", () => {
    const proposal = makeCreateProposal();
    const html = ReactDOMServer.renderToStaticMarkup(
      <WorkspaceGmProposalCard
        messageId="msg_1"
        proposal={proposal}
      />
    );

    expect(html).toContain("World Cast · Neon Harbor");
    expect(html).toContain(">New<");
    expect(html).toContain("At pier: Keep your boots dry, cap&#x27;n.");
    expect(html).not.toContain("[object Object]");
    // Required fields (name, tagline, core_persona) render disabled checkboxes
    expect(html).toMatch(/disabled=""[^>]*aria-label="Select Character Name"/);
    expect(html).toMatch(/disabled=""[^>]*aria-label="Select Tagline"/);
    expect(html).toMatch(/disabled=""[^>]*aria-label="Select Core Persona"/);
    expect(html).not.toMatch(/disabled=""[^>]*aria-label="Select Voice Anchor/);

    // Helper enforcement prevents toggling off or clearing required fields
    expect(toggleChangeId(["chg_1", "chg_4"], "chg_1", proposal)).toEqual([
      "chg_1",
      "chg_4",
    ]);
    expect(clearSelectedChangeIds(proposal)).toEqual(["chg_1", "chg_2", "chg_3"]);
  });

  it("updates worldCast and refreshWorlds without bumping bundledCharacter on operation === 'create'", () => {
    expect(modalSyncSource).toContain('resp.proposal.operation === "create"');
    expect(modalSyncSource).toContain(
      '...(isCreate ? {} : { bundledCharacter: nextBundledRev })'
    );
  });
});
