import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type {
  CharacterRecord,
  WorkspaceGmMentionCandidate,
  WorkspaceGmMessage,
  WorkspaceGmStatusResponse,
  WorldRecord,
} from "../../types";
import type { UseWorkspaceGmReturn } from "../../hooks/useWorkspaceGm";
import type { WorkspaceModalSyncBindings } from "../../hooks/useWorkspaceModalSync";
import { WorkspaceGmDrawer } from "../workspaceGm/WorkspaceGmDrawer";
import { WorkspaceGmMentionPopover } from "../workspaceGm/WorkspaceGmMentionPopover";
import { WorldCastQuickEditor } from "../world/WorldCastQuickEditor";
import { WorldCastTab } from "../world/WorldCastTab";
import {
  buildBundledCastWorkspaceGmProps,
  clearWorldAndBundledActiveContext,
} from "../world/inspector/worldCastWorkspaceGmProps";

function makeWorld(bundled_cast_count = 2): WorldRecord {
  return {
    id: "w_1",
    name: "Kowloon Pier",
    global_rules: {
      genre: "Cyberpunk Noir",
      tone: "Gritty",
      setting_overview: "Rain-slicked docks.",
      tech_or_magic_rules: "Low-level cybernetics.",
      starting_timestamp: "2025-01-01 18:00",
    },
    locations: [
      {
        id: "loc_hub",
        world_id: "w_1",
        name: "Pier Hub",
        summary: "Main dock",
        description: "Lanterns sway above wet concrete.",
        environmental_tags: [],
        is_starting_location: true,
        is_visited: true,
        lore_nodes: [],
      },
    ],
    edges: [],
    lore_nodes: [],
    bundled_cast_count,
    created_at: "2025-01-01T00:00:00Z",
  };
}

function makeBundledChar(): CharacterRecord {
  return {
    id: "char_b1",
    name: "Old Man Chen",
    tagline: "Noodle vendor",
    core_persona: "Observant dock cook.",
    character_scope: "world_bundled",
    world_id: "w_1",
    address_aliases: ["vendor", "cook"],
    equipped: [],
    inventory: [],
    voice_anchors: [],
    baseline_psyche: {
      mood_label: "Neutral",
      valence: 0,
      arousal: 0,
      core_drive: "",
      core_fear: "",
      default_want: "",
      default_plan: "",
    },
    initial_message: "",
    tags: ["docks"],
    creator: "",
    creator_notes: "",
    portraits: {},
    gallery: [],
    memory_shards: [],
    version: 1,
    created_at: "2025-01-01T00:00:00Z",
  };
}

function makeStatus(): WorkspaceGmStatusResponse {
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
  };
}

describe("World Cast Neuromancer UI & CSS regressions", () => {
  it("renders workspaceGmTrigger in WorldCastQuickEditor strictly when editingChar !== null", () => {
    const world = makeWorld();
    const bundledChar = makeBundledChar();
    const trigger = <button type="button">Ask Neuromancer</button>;

    const editHtml = renderToStaticMarkup(
      <WorldCastQuickEditor
        world={world}
        editingChar={bundledChar}
        saving={false}
        error={null}
        workspaceGmTrigger={trigger}
        onCancel={vi.fn()}
        onSubmit={vi.fn(async () => {})}
      />
    );
    expect(editHtml).toContain("Edit Cast Member: Old Man Chen");
    expect(editHtml).toContain("Ask Neuromancer");

    const createHtml = renderToStaticMarkup(
      <WorldCastQuickEditor
        world={world}
        editingChar={null}
        saving={false}
        error={null}
        workspaceGmTrigger={trigger}
        onCancel={vi.fn()}
        onSubmit={vi.fn(async () => {})}
      />
    );
    expect(createHtml).toContain("Add Supporting Character");
    expect(createHtml).not.toContain("Ask Neuromancer");
  });

  it("renders item.badge when provided in WorkspaceGmMentionPopover and falls back to item.kind", () => {
    const items: WorkspaceGmMentionCandidate[] = [
      {
        kind: "character",
        id: "char_b1",
        label: "Old Man Chen",
        subtitle: "Noodle vendor",
        badge: "World Cast · Kowloon Pier",
      },
      {
        kind: "character",
        id: "char_lib",
        label: "Mira Vance",
        subtitle: "Investigator",
      },
    ];

    const html = renderToStaticMarkup(
      <WorkspaceGmMentionPopover
        trigger={{
          mode: "category",
          category: "characters",
          query: "",
          tokenStart: 0,
          tokenEnd: 12,
        }}
        items={items}
        loading={false}
        selectedIndex={0}
        onHoverIndex={vi.fn()}
        onSelectCategory={vi.fn()}
        onSelectCandidate={vi.fn()}
      />
    );

    expect(html).toContain("World Cast · Kowloon Pier");
    expect(html).toContain(">character<");
  });

  it("renders World Cast · <world_name> in WorkspaceGmDrawer pinned context pill", () => {
    const noop = vi.fn();
    const textareaRef = {
      current: null,
    } as unknown as React.RefObject<HTMLTextAreaElement>;
    const messages: WorkspaceGmMessage[] = [];

    const html = renderToStaticMarkup(
      <WorkspaceGmDrawer
        isOpen
        activeContext={{
          kind: "character",
          id: "char_b1",
          label: "Old Man Chen",
          world_id: "w_1",
          world_name: "Kowloon Pier",
        }}
        messages={messages}
        status={makeStatus()}
        isLoading={false}
        isStreaming={false}
        streamingText=""
        streamingSources={[]}
        toolStatus={null}
        toolNotice={null}
        error={null}
        clearConfirm={false}
        isClearing={false}
        copiedId={null}
        expandedSources={{}}
        draftText=""
        pinnedMentions={[]}
        mentionTrigger={null}
        mentionPopoverOpen={false}
        mentionItems={[]}
        mentionLoading={false}
        mentionSelectedIndex={0}
        textareaRef={textareaRef}
        onClose={noop}
        onClearActiveContext={noop}
        onClearChat={noop}
        onCopyMessage={noop}
        onToggleSources={noop}
        onOpenMechanicsHelp={noop}
        onDismissToolNotice={noop}
        onDismissError={noop}
        onSendMessage={noop}
        onStopStreaming={noop}
        onDraftChange={noop}
        onDraftCursorChange={noop}
        onSelectCategory={noop}
        onSelectCandidate={noop}
        onPopCategoryToBrowse={() => false}
        onDismissMentionPopover={noop}
        onSetMentionSelectedIndex={noop}
        onRemovePinnedMention={noop}
        onInsertAtTrigger={noop}
      />
    );

    expect(html).toContain("Old Man Chen");
    expect(html).toContain("(World Cast · Kowloon Pier)");
  });

  it("renders WorldCastTab cleanly in inspector mode with Neuromancer sync props", () => {
    const world = makeWorld();
    const bundledChar = makeBundledChar();

    const html = renderToStaticMarkup(
      <WorldCastTab
        isActive
        mode="inspector"
        world={world}
        isDirty={false}
        onWorldMutated={vi.fn()}
        renderBundledCharWorkspaceGmTrigger={(char, targetWorld) => (
          <button type="button">{`Trigger ${char.name} (${targetWorld.name})`}</button>
        )}
        onRestoreWorldWorkspaceGmContext={vi.fn()}
        onRemapBundledCharWorkspaceGmContext={vi.fn()}
        onBundledCharModalStateChange={vi.fn()}
        bundledCastSyncRevision={2}
        lastBundledCharacterSync={{
          rev: 2,
          oldId: bundledChar.id,
          updatedChar: bundledChar,
          worldId: world.id,
          forked: false,
        }}
      />
    );

    expect(html).toContain("Supporting locals &amp; NPCs bundled with");
    expect(html).toContain("Add Supporting Character");
  });

  it("resets nested modal backdrop right-padding in 05e-workspace-gm-drawer.css", async () => {
    const fsSpec = "node:fs";
    const fs = (await import(/* @vite-ignore */ fsSpec)) as {
      readFileSync: (path: URL, encoding: string) => string;
    };
    const css = fs.readFileSync(
      new URL("../../styles/05e-workspace-gm-drawer.css", import.meta.url),
      "utf8"
    );

    expect(css).toContain(
      ".app-shell--workspace-gm-open .modal-backdrop .modal-backdrop"
    );
    expect(css).toContain("padding-right: 0;");
  });

  it("guards context restoration, clears child bundled pins on world close, and forwards worldCastSyncRevision", () => {
    const setActiveContext = vi.fn();
    const clearActiveContextIfMatch = vi.fn();
    const remapActiveContextId = vi.fn();

    const makeGmStub = (
      activeContext: UseWorkspaceGmReturn["activeContext"]
    ): UseWorkspaceGmReturn =>
      ({
        activeContext,
        setActiveContext,
        clearActiveContextIfMatch,
        remapActiveContextId,
      }) as unknown as UseWorkspaceGmReturn;

    const modalSync = {
      syncRevisions: {
        world: 1,
        worldCast: 4,
        character: 0,
        bundledCharacter: 2,
        persona: 0,
        note: 0,
        profile: 0,
        admin: 0,
      },
      lastBundledCharacterSync: null,
      onBundledCharModalStateChange: vi.fn(),
    } as unknown as WorkspaceModalSyncBindings;

    // 1. Restores parent World ONLY when pinned to matching bundled character of that world
    const propsMatching = buildBundledCastWorkspaceGmProps(
      makeGmStub({
        kind: "character",
        id: "char_b1",
        label: "Old Man Chen",
        world_id: "w_1",
        world_name: "Kowloon Pier",
      }),
      modalSync,
      () => null
    );
    expect(propsMatching.worldCastSyncRevision).toBe(4);
    expect(propsMatching.bundledCastSyncRevision).toBe(2);
    propsMatching.onRestoreWorldWorkspaceGmContext?.(
      { id: "w_1", name: "Kowloon Pier" },
      "char_b1"
    );
    expect(setActiveContext).toHaveBeenCalledWith({
      kind: "world",
      id: "w_1",
      label: "Kowloon Pier",
    });

    // 2. Does NOT clobber an unrelated Note pin or wrong character ID
    setActiveContext.mockClear();
    const propsUnrelated = buildBundledCastWorkspaceGmProps(
      makeGmStub({ kind: "note", id: "note_1", label: "Session Notes" }),
      modalSync,
      () => null
    );
    propsUnrelated.onRestoreWorldWorkspaceGmContext?.(
      { id: "w_1", name: "Kowloon Pier" },
      "char_b1"
    );
    expect(setActiveContext).not.toHaveBeenCalled();

    // 3. clearWorldAndBundledActiveContext clears child bundled character pin when closing WorldInspectorModal
    clearWorldAndBundledActiveContext(
      makeGmStub({
        kind: "character",
        id: "char_b1",
        label: "Old Man Chen",
        world_id: "w_1",
        world_name: "Kowloon Pier",
      }),
      "w_1"
    );
    expect(clearActiveContextIfMatch).toHaveBeenCalledWith("world", "w_1");
    expect(clearActiveContextIfMatch).toHaveBeenCalledWith("character", "char_b1");

    // 4. clearWorldAndBundledActiveContext leaves other-world character pins untouched
    clearActiveContextIfMatch.mockClear();
    clearWorldAndBundledActiveContext(
      makeGmStub({
        kind: "character",
        id: "char_other",
        label: "Other NPC",
        world_id: "w_other",
        world_name: "Other World",
      }),
      "w_1"
    );
    expect(clearActiveContextIfMatch).toHaveBeenCalledWith("world", "w_1");
    expect(clearActiveContextIfMatch).not.toHaveBeenCalledWith("character", "char_other");
  });
});
