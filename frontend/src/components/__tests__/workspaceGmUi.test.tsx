import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type {
  WorkspaceGmAvailability,
  WorkspaceGmMessage,
  WorkspaceGmStatusResponse,
  WorldRecord,
} from "../../types";
import { WorldInspectorHeaderAndTabs } from "../world/inspector/WorldInspectorChrome";
import { WorkspaceGmDrawer } from "../workspaceGm/WorkspaceGmDrawer";
import { WorkspaceGmTriggerButton } from "../workspaceGm/WorkspaceGmTriggerButton";

const TEST_WORLD: WorldRecord = {
  id: "world_1",
  name: "New Meridian",
  global_rules: {
    genre: "Cyberpunk",
    tone: "Noir",
    setting_overview: "Neon rain and corporate monoliths.",
    tech_or_magic_rules: "Chrome and ICE.",
    starting_timestamp: "2099-01-01 21:00",
  },
  created_at: "2026-01-01T00:00:00Z",
  containers: [],
  locations: [],
  edges: [],
  lore_nodes: [],
};

function makeStatus(overrides: Partial<WorkspaceGmStatusResponse> = {}): WorkspaceGmStatusResponse {
  return {
    available: true,
    reason_code: "ok",
    detail: "Ready",
    gm_model_role: "primary",
    gm_model_name: "gpt-test",
    gm_temperature: 0.7,
    gm_max_tokens: 1024,
    gm_tools_enabled: true,
    provider_id: "prov",
    provider_type: "openai_compatible",
    provider_transport: "server",
    relay_connected: false,
    ...overrides,
  };
}

function makeDrawerProps(overrides: Record<string, unknown> = {}) {
  const noop = vi.fn();
  const textareaRef = { current: null } as unknown as React.RefObject<HTMLTextAreaElement>;
  const messages: WorkspaceGmMessage[] = [
    {
      id: "msg_gm_1",
      user_id: "u1",
      role: "assistant",
      content: "Check CARE bonding rules before editing.",
      mentions: [],
      sources: [
        { kind: "mechanic", id: "gm-neuromancer", label: "GM Talk (Neuromancer)" },
        { kind: "world", id: "world_1", label: "New Meridian" },
      ],
      proposals: [],
      created_at: "2026-01-01T00:00:00Z",
    },
  ];
  return {
    isOpen: true,
    isClosing: false,
    isOverlay: false,
    drawerWidth: 420,
    minWidth: 340,
    maxWidth: 760,
    isResizing: false,
    onResizePointerDown: noop,
    onResizeDoubleClick: noop,
    onResizeKeyDown: noop,
    activeContext: { kind: "world" as const, id: "world_1", label: "New Meridian" },
    messages,
    status: makeStatus(),
    isLoading: false,
    isStreaming: false,
    streamingText: "",
    streamingSources: [],
    toolStatus: null,
    toolNotice: null,
    error: null,
    clearConfirm: false,
    isClearing: false,
    copiedId: null,
    expandedSources: { msg_gm_1: true },
    draftText: "",
    pinnedMentions: [],
    mentionTrigger: null,
    mentionPopoverOpen: false,
    mentionItems: [],
    mentionLoading: false,
    mentionSelectedIndex: 0,
    textareaRef,
    onClose: noop,
    onClearActiveContext: noop,
    onClearChat: noop,
    onCopyMessage: noop,
    onToggleSources: noop,
    onOpenMechanicsHelp: noop,
    onDismissToolNotice: noop,
    onDismissError: noop,
    onSendMessage: noop,
    onStopStreaming: noop,
    onDraftChange: noop,
    onDraftCursorChange: noop,
    onSelectCategory: noop,
    onSelectCandidate: noop,
    onPopCategoryToBrowse: () => false,
    onDismissMentionPopover: noop,
    onSetMentionSelectedIndex: noop,
    onRemovePinnedMention: noop,
    onInsertAtTrigger: noop,
    ...overrides,
  };
}

describe("WorkspaceGmDrawer", () => {
  it("renders Workspace header, pinned active context pill, and interactive mechanic chips when onOpenMechanicsHelp is provided", () => {
    const html = renderToStaticMarkup(<WorkspaceGmDrawer {...makeDrawerProps()} />);
    expect(html).toContain("Neuromancer · Workspace");
    expect(html).toContain("Pinned:");
    expect(html).toContain("New Meridian");
    expect(html).toContain("(world)");
    expect(html).not.toContain("Read-Only Advisory Mode");
    expect(html).toContain("class=\"gm-source-chip gm-source-chip--interactive\"");
    expect(html).toContain("mechanic: GM Talk (Neuromancer)");
  });

  it("renders Read-Only Advisory banner when gm_tools_enabled is false and non-interactive span for mechanic chips when onOpenMechanicsHelp is omitted", () => {
    const html = renderToStaticMarkup(
      <WorkspaceGmDrawer
        {...makeDrawerProps({
          status: makeStatus({ gm_tools_enabled: false }),
          onOpenMechanicsHelp: undefined,
        })}
      />
    );
    expect(html).toContain("Read-Only Advisory Mode");
    expect(html).toContain("<span class=\"gm-source-chip\">mechanic: GM Talk (Neuromancer)</span>");
    expect(html).not.toContain("gm-source-chip--interactive");
  });

  it("renders dismissable inline error card inside the chat feed alongside preserved user messages and retry/edit actions", () => {
    const preservedUserMsg: WorkspaceGmMessage = {
      id: "temp_user_1",
      user_id: "u1",
      role: "user",
      content: "Update all five harbor location descriptions.",
      mentions: [],
      sources: [],
      proposals: [],
      created_at: "2026-01-01T00:00:05Z",
    };
    const html = renderToStaticMarkup(
      <WorkspaceGmDrawer
        {...makeDrawerProps({
          messages: [preservedUserMsg],
          error: "Connection to Neuromancer was interrupted before the response completed.",
          canRetryFailedMessage: true,
          onRetryFailedMessage: vi.fn(),
          onEditFailedMessage: vi.fn(),
        })}
      />
    );
    const messagesStart = html.indexOf("wgm-messages");
    const errorIdx = html.indexOf("gm-inline-error-card");
    const composerIdx = html.indexOf("wgm-composer");
    expect(messagesStart).toBeGreaterThan(-1);
    expect(errorIdx).toBeGreaterThan(messagesStart);
    expect(errorIdx).toBeLessThan(composerIdx);
    expect(html).not.toContain("gm-error-banner");
    expect(html).toContain("Update all five harbor location descriptions.");
    expect(html).toContain('aria-label="Dismiss error"');
    expect(html).toContain("Retry");
    expect(html).toContain("Edit in input");
  });

  it("renders left-edge resize separator and retract chevron on desktop, and omits resize handle on mobile overlay", () => {
    const desktopHtml = renderToStaticMarkup(
      <WorkspaceGmDrawer
        {...makeDrawerProps({
          isOverlay: false,
          drawerWidth: 512,
          minWidth: 340,
          maxWidth: 760,
          isResizing: true,
        })}
      />
    );
    expect(desktopHtml).toContain('role="separator"');
    expect(desktopHtml).toContain('aria-orientation="vertical"');
    expect(desktopHtml).toContain('aria-valuenow="512"');
    expect(desktopHtml).toContain("wgm-drawer--resizing");
    expect(desktopHtml).toContain("wgm-resize-handle--active");
    expect(desktopHtml).toContain('aria-label="Retract Workspace Neuromancer"');
    expect(desktopHtml).not.toContain("Expand Workspace Drawer");

    const overlayHtml = renderToStaticMarkup(
      <WorkspaceGmDrawer
        {...makeDrawerProps({
          isOverlay: true,
          isClosing: true,
        })}
      />
    );
    expect(overlayHtml).not.toContain('role="separator"');
    expect(overlayHtml).toContain("wgm-drawer--closing");
    expect(overlayHtml).toContain('aria-label="Close Workspace Neuromancer"');
  });
});

describe("WorkspaceGmTriggerButton", () => {
  it("renders disabled trigger with admin hint and no Providers button action for non-admin without BYOP", () => {
    const availability: WorkspaceGmAvailability = {
      available: false,
      reasonCode: "provider_unreachable",
      reasonDetail: "Selected provider is unreachable.",
      actionKind: null,
    };
    const html = renderToStaticMarkup(
      <WorkspaceGmTriggerButton
        variant="home"
        availability={availability}
        onClick={vi.fn()}
        onOpenProviders={vi.fn()}
        onOpenGuidedSetup={vi.fn()}
      />
    );
    expect(html).toContain("disabled=\"\"");
    expect(html).toContain("Ask your administrator to configure a healthy model provider.");
    expect(html).not.toContain("Open Providers");
    expect(html).not.toContain("Guided Setup");
    expect(html).toContain("wgm-unavailable-info-btn");
  });

  it("renders Open Providers / Guided Setup hint for admin or BYOP user when provider configuration action is available", () => {
    const providersAvail: WorkspaceGmAvailability = {
      available: false,
      reasonCode: "provider_unreachable",
      reasonDetail: "Selected provider is unreachable.",
      actionKind: "providers",
    };
    const guidedAvail: WorkspaceGmAvailability = {
      available: false,
      reasonCode: "no_model",
      reasonDetail: "No primary GM model selected.",
      actionKind: "guided_setup",
    };
    const providersHtml = renderToStaticMarkup(
      <WorkspaceGmTriggerButton
        variant="modal-header"
        availability={providersAvail}
        onClick={vi.fn()}
        onOpenProviders={vi.fn()}
        onOpenGuidedSetup={vi.fn()}
      />
    );
    const guidedHtml = renderToStaticMarkup(
      <WorkspaceGmTriggerButton
        variant="home"
        availability={guidedAvail}
        onClick={vi.fn()}
        onOpenProviders={vi.fn()}
        onOpenGuidedSetup={vi.fn()}
      />
    );
    expect(providersHtml).toContain("Open Providers");
    expect(guidedHtml).toContain("Guided Setup");
  });

  it("renders background streaming indicator only when available, streaming, and retracted", () => {
    const readyAvail: WorkspaceGmAvailability = {
      available: true,
      reasonCode: "ok",
      reasonDetail: "Ready",
      actionKind: null,
    };
    const streamingRetractedHtml = renderToStaticMarkup(
      <WorkspaceGmTriggerButton
        variant="home"
        availability={readyAvail}
        isOpen={false}
        isStreaming={true}
        onClick={vi.fn()}
      />
    );
    expect(streamingRetractedHtml).toContain("wgm-trigger-streaming-dot");
    expect(streamingRetractedHtml).toContain("wgm-trigger--streaming");

    const streamingOpenHtml = renderToStaticMarkup(
      <WorkspaceGmTriggerButton
        variant="home"
        availability={readyAvail}
        isOpen={true}
        isStreaming={true}
        onClick={vi.fn()}
      />
    );
    expect(streamingOpenHtml).not.toContain("wgm-trigger-streaming-dot");
  });
});

describe("WorldInspectorHeaderAndTabs Workspace Neuromancer gating", () => {
  const baseProps = {
    titleId: "world-title",
    campaignUnlockLore: false,
    world: TEST_WORLD,
    activeTab: "base" as const,
    mediaImageCount: 0,
    locationCount: 0,
    invalidLocationLoreCount: 0,
    loreCount: 0,
    invalidWorldLoreCount: 0,
    unsupportedKeysCount: 0,
    stagedUnsupportedDeletesCount: 0,
    onSelectTab: vi.fn(),
    onRequestClose: vi.fn(),
    workspaceGmTrigger: (
      <span data-testid="wgm-world-trigger">WorkspaceTriggerMarker</span>
    ),
  };

  it("renders workspaceGmTrigger only in inspector mode and omits it in campaign and wizard modes", () => {
    const inspectorHtml = renderToStaticMarkup(
      <WorldInspectorHeaderAndTabs
        {...baseProps}
        mode="inspector"
        isCampaignMode={false}
      />
    );
    const campaignHtml = renderToStaticMarkup(
      <WorldInspectorHeaderAndTabs
        {...baseProps}
        mode="campaign"
        isCampaignMode={true}
      />
    );
    const wizardHtml = renderToStaticMarkup(
      <WorldInspectorHeaderAndTabs
        {...baseProps}
        mode="wizard"
        isCampaignMode={false}
      />
    );
    expect(inspectorHtml).toContain("WorkspaceTriggerMarker");
    expect(campaignHtml).not.toContain("WorkspaceTriggerMarker");
    expect(wizardHtml).not.toContain("WorkspaceTriggerMarker");
  });
});
