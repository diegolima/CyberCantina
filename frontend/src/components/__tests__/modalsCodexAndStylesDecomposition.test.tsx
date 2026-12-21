import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import agentChangesModalRaw from "../inspector/AgentChangesModal.tsx?raw";
import newCampaignModalRaw from "../NewCampaignModal.tsx?raw";
import partyManagementModalRaw from "../party/PartyManagementModal.tsx?raw";
import modelConfigWizardModalRaw from "../providers/wizard/ModelConfigWizardModal.tsx?raw";
import branchGraphCanvasRaw from "../story/BranchGraphCanvas.tsx?raw";
import worldCodexTabRaw from "../world/WorldCodexTab.tsx?raw";
import worldInspectorModalRaw from "../world/WorldInspectorModal.tsx?raw";
import type {
  AppSettings,
  CampaignStateBundle,
  CharacterRecord,
  CharacterStateSnapshot,
  LocationNode,
  LoreNode,
  PersonaRecord,
  TurnNodeRecord,
  WorldRecord,
  WorldStateSnapshot,
} from "../../types";
import { AgentChangesModal } from "../inspector/AgentChangesModal";
import {
  CAMPAIGN_PREFIXES,
  NewCampaignModal,
  resolveDefaultNarrativeVoice,
  resolveInitialCharacterIds,
  resolveInitialPersonaId,
  resolveInitialWorldId,
} from "../NewCampaignModal";
import { clampRoutineSpeed } from "../newCampaign/newCampaignInitializers";
import { PartyManagementModal } from "../party/PartyManagementModal";
import { ModelConfigWizardModal } from "../providers/wizard/ModelConfigWizardModal";
import { computeWizardReviewSummary } from "../providers/wizard/wizardApplyActions";
import { extractErrorMessage } from "../providers/wizard/wizardConnectionActions";
import type { WizardConnectionSnapshot } from "../providers/wizard/wizardTypes";
import { BranchGraphCanvas } from "../story/BranchGraphCanvas";
import {
  clampLines,
  formatEpisodeRange,
  truncateInline,
} from "../story/branchGraph/branchGraphTextHelpers";
import { WorldCodexTab } from "../world/WorldCodexTab";
import { WorldInspectorModal } from "../world/WorldInspectorModal";

const LOC_MAIN: LocationNode = {
  id: "loc-main",
  world_id: "w-1",
  name: "Cantina Main",
  summary: "Primary docking hall.",
  description: "Rain and neon over wet synth-stone.",
  environmental_tags: ["hub"],
  is_starting_location: true,
  starting_message: "Steam rises from the grates.",
};

const WORLD: WorldRecord = {
  id: "w-1",
  name: "Night Sector",
  global_rules: {
    genre: "Cyberpunk",
    tone: "Noir",
    setting_overview: "Rainy megacity.",
    tech_or_magic_rules: "Chrome and decks.",
    starting_timestamp: "2094-11-14 20:00",
  },
  containers: [],
  locations: [LOC_MAIN],
  edges: [],
  lore_nodes: [],
  media: [],
  pending_deletion: false,
  created_at: "2026-01-01T00:00:00Z",
};

const CHAR_KIRA: CharacterRecord = {
  id: "char-kira",
  version: 1,
  world_id: "w-1",
  name: "Kira Vance",
  tagline: "Ex-corp fixer",
  physical_appearance: "Chrome-trimmed trenchcoat",
  core_persona: "Composed fixer",
  communication_style: ["dry"],
  quirks_flaws: [],
  moral_code: ["Pragmatic"],
  baseline_psyche: {
    mood_label: "Alert",
    valence: 0.1,
    arousal: 0.3,
    core_drive: "Close the deal",
    core_fear: "Betrayal",
    default_want: "Read the room",
    default_plan: "Watch the door",
  },
  voice_anchors: [],
  equipped: [],
  inventory: [],
  memory_shards: [],
  initial_message: "You're right on time.",
  tags: [],
  creator: "test",
  creator_notes: "",
  portraits: {},
  gallery: [],
  pending_deletion: false,
  created_at: "2026-01-01T00:00:00Z",
};

const PERSONA: PersonaRecord = {
  id: "pers-1",
  owner_id: "user-1",
  name: "Deck Runner",
  tagline: "Freelance netrunner",
  age: "29",
  age_is_secret: false,
  build_and_height: "Lean, 175cm",
  physical_appearance: "Mirrored visors",
  distinctive_features: [],
  persona_bio: "Operates out of Sector 4.",
  equipped: [],
  inventory: [],
  lore_entries: [],
  portrait_url: null,
  gallery: [],
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
};

function makeTurn(id: string, parentId: string | null, depth: number): TurnNodeRecord {
  const ws: WorldStateSnapshot = {
    turn_id: id,
    world_timestamp: `2094-11-14 20:${String(depth).padStart(2, "0")}`,
    active_location_id: LOC_MAIN.id,
    scene_flags: [],
    campaign_elapsed_minutes: depth * 5,
    visited_location_ids: [LOC_MAIN.id],
    parties: [],
  };
  const cs: CharacterStateSnapshot = {
    turn_id: id,
    character_id: CHAR_KIRA.id,
    current_location_id: LOC_MAIN.id,
    mood_label: "Alert",
    valence: 0.1,
    arousal: 0.3,
    active_want: "Read the room",
    active_plan: "Watch the door",
    relationship_notes: {},
    equipped: [],
    inventory: [],
  };
  return {
    id,
    campaign_id: "camp-1",
    parent_turn_id: parentId,
    depth_index: depth,
    user_message: depth === 0 ? "" : `Turn prompt ${id}`,
    actor_id: CHAR_KIRA.id,
    raw_prose: `Narrative prose for ${id}.`,
    cognition: {
      recall: "",
      feeling: "Alert",
      want: "Read the room",
      plan: "Watch the door",
      valence: 0.1,
      arousal: 0.3,
    },
    pre_turn: {
      user_sentiment: "neutral",
      subtext_interpretation: "",
      mentioned_entities: [],
      memory_search_queries: [],
      spatial_intent: "stay",
      mechanics_check: {
        requires_roll: false,
        action_description: "",
        skill_or_approach: "",
        difficulty_class: 10,
        relevant_modifier: 0,
      },
      active_speaker_id: CHAR_KIRA.id,
      speaker_order: [CHAR_KIRA.id],
    },
    post_turn: {
      elapsed_minutes: 5,
      transition_type: "stay",
      notable_event_summary: "Initial rendezvous",
      scene_flags_updated: [],
    },
    world_snapshot: ws,
    character_state: cs,
    character_states: { [CHAR_KIRA.id]: cs },
    recalled_items: [],
    created_at: `2026-01-01T00:${String(depth).padStart(2, "0")}:00Z`,
  };
}

function makeBundle(): CampaignStateBundle {
  const t0 = makeTurn("t0", null, 0);
  const t1 = makeTurn("t1", "t0", 1);
  return {
    campaign: {
      id: "camp-1",
      name: "Operation Glass Horizon",
      world_id: WORLD.id,
      character_id: CHAR_KIRA.id,
      participant_character_ids: [CHAR_KIRA.id],
      active_leaf_turn_id: t1.id,
      created_at: "2026-01-01T00:00:00Z",
    },
    active_branch_turns: [t0, t1],
    all_turn_nodes: [t0, t1],
    current_world_snapshot: t1.world_snapshot,
    current_character_state: t1.character_state!,
    character_states: t1.character_states,
    character_records: { [CHAR_KIRA.id]: CHAR_KIRA },
    present_character_ids: [CHAR_KIRA.id],
    active_location: LOC_MAIN,
    neighbor_locations: [],
    visible_locations: [LOC_MAIN],
    visible_edges: [],
    episodic_chunks: [],
  };
}

describe("Increment #8 decomposition compatibility, helpers, SSR contracts, and CSS cascade", () => {
  it("preserves public exports on all 7 compatibility shells", () => {
    expect(typeof AgentChangesModal).toBe("function");
    expect(typeof PartyManagementModal).toBe("function");
    expect(typeof ModelConfigWizardModal).toBe("function");
    expect(typeof BranchGraphCanvas).toBe("function");
    expect(typeof WorldCodexTab).toBe("function");
    expect(typeof WorldInspectorModal).toBe("function");
    expect(typeof NewCampaignModal).toBe("function");
    expect(Array.isArray(CAMPAIGN_PREFIXES)).toBe(true);
    expect(CAMPAIGN_PREFIXES.length).toBeGreaterThan(0);
    expect(typeof resolveInitialWorldId).toBe("function");
    expect(typeof resolveInitialPersonaId).toBe("function");
    expect(typeof resolveInitialCharacterIds).toBe("function");
    expect(typeof resolveDefaultNarrativeVoice).toBe("function");
  });

  it("executes extracted pure helpers accurately (newCampaignInitializers, branchGraphTextHelpers, computeWizardReviewSummary)", () => {
    expect(clampRoutineSpeed("bad")).toBe(1.0);
    expect(clampRoutineSpeed("0")).toBe(1.0);
    expect(clampRoutineSpeed("0.1")).toBe(0.25);
    expect(clampRoutineSpeed("42")).toBe(10);
    expect(resolveInitialWorldId([WORLD], "w-1")).toBe("w-1");
    expect(resolveInitialPersonaId([PERSONA], "pers-1")).toBe("pers-1");
    expect(resolveInitialCharacterIds([CHAR_KIRA], "char-kira")).toEqual(["char-kira"]);
    expect(resolveDefaultNarrativeVoice(1, "character")).toBe("first_person");
    expect(resolveDefaultNarrativeVoice(2, "character")).toBe("storyteller");

    expect(clampLines("Alpha beta gamma delta", 10, 2)).toEqual(["Alpha beta", "gamma…"]);
    expect(truncateInline("  hello   world  ", 20)).toBe("hello world");
    expect(truncateInline("abcdef", 4)).toBe("abc…");
    expect(
      formatEpisodeRange({
        id: "ep-1",
        episodeIndex: 1,
        primaryChunkId: "chunk-1",
        startDepth: 2,
        endDepth: 2,
        turnIds: ["t2"],
        narrativeTurnCount: 1,
        waypointCount: 0,
        intersectsActiveBranch: false,
        containsActiveLeaf: false,
        hiddenSwipeCount: 0,
        outgoingBranchCount: 1,
        summaryVariants: [],
        isInProgressOnActive: false,
        bookmarkCount: 0,
        bookmarkedTurnIds: [],
      })
    ).toBe("Turn 2");

    const cloudSnap: WizardConnectionSnapshot = {
      providerId: "prov-cloud",
      providerName: "OpenRouter",
      providerType: "openrouter",
      presetId: "openrouter",
      baseUrl: "https://openrouter.ai/api/v1",
      chatModels: ["anthropic/claude-sonnet-4"],
      modelsInfo: [],
      protocol: "openai_compat",
      reusedExisting: false,
      isLocal: false,
    };
    const appSettings = {
      model_routing: { enabled: true },
    } as unknown as AppSettings;

    const summary = computeWizardReviewSummary({
      scope: "system",
      zeroInstall: false,
      assistantMode: "same_provider",
      actorModel: "anthropic/claude-sonnet-4",
      effectiveWebGpuSnapshot: null,
      effectiveCloudSnapshot: cloudSnap,
      effectiveLocalSnapshot: null,
      selectedHealthyOllama: null,
      healthyOllamaModels: [],
      healthyOllamaModelsInfo: [],
      appSettings,
      profileSettings: null,
    });
    expect(summary.budgetProfile).toBe("cloud");
    expect(summary.actorType).toBe("openrouter");
    expect(summary.recommendedDispatch).toBe("parallel");
    expect(summary.routingEnabled).toBe(true);
    expect(summary.actorContextCapLabel).toBeNull();
  });

  it("renders BranchGraphCanvas toolbar and detail bar strictly outside <svg> and avoids foreignObject", () => {
    const html = renderToStaticMarkup(
      <BranchGraphCanvas
        bundle={makeBundle()}
        onZoomToTurn={vi.fn()}
        onSwitchTimeline={vi.fn()}
        onBranchFromTurn={vi.fn()}
      />
    );
    expect(html).not.toContain("<foreignObject");
    const svgClose = html.indexOf("</svg>");
    const detailBar = html.indexOf("branch-graph-detail-bar");
    expect(svgClose).toBeGreaterThan(-1);
    expect(detailBar).toBeGreaterThan(svgClose);
    expect(html.indexOf("branch-graph-toolbar")).toBeGreaterThan(-1);
    expect(html.indexOf("branch-graph-toolbar")).toBeLessThan(html.indexOf("<svg"));
  });

  it("preserves WorldCodexTab hub grid, Game Mechanics isolation, and search group header", () => {
    const lore: LoreNode[] = [
      {
        id: "l1",
        world_id: WORLD.id,
        title: "Syndicate Vault",
        category: "faction",
        content: "Hidden courier hub.",
        entity_tags: ["syndicate"],
      },
    ];
    const hubHtml = renderToStaticMarkup(
      <WorldCodexTab
        worldId={WORLD.id}
        isActive={true}
        isCampaignMode={false}
        loreNodes={lore}
        pendingWorldLoreTagDrafts={{}}
        containers={[]}
        locations={[LOC_MAIN]}
        onUpdateLoreNodes={vi.fn()}
        onUpdatePendingTagDrafts={vi.fn()}
        onMarkDirty={vi.fn()}
        onOpenOnMap={vi.fn()}
      />
    );
    expect(hubHtml).toContain("World Codex (1)");
    expect(hubHtml).toContain("codex-hub-grid");

    const searchHtml = renderToStaticMarkup(
      <WorldCodexTab
        worldId={WORLD.id}
        isActive={true}
        isCampaignMode={false}
        initialGlobalQuery="CARE"
        loreNodes={lore}
        pendingWorldLoreTagDrafts={{}}
        containers={[]}
        locations={[LOC_MAIN]}
        onUpdateLoreNodes={vi.fn()}
        onUpdatePendingTagDrafts={vi.fn()}
        onMarkDirty={vi.fn()}
        onOpenOnMap={vi.fn()}
      />
    );
    expect(searchHtml).toContain("codex-pill-divider");
    expect(searchHtml).toContain("codex-search-group-header");
    expect(searchHtml).toContain("Game Mechanics (");
  });

  it("smoke-renders AgentChangesModal, PartyManagementModal, and NewCampaignModal shells", () => {
    const bundle = makeBundle();
    const clerkHtml = renderToStaticMarkup(
      <AgentChangesModal
        target={{ turnId: "t1", agentKey: "clerk" }}
        bundle={bundle}
        onClose={vi.fn()}
      />
    );
    expect(clerkHtml).toContain("Turn #1");

    const charHtml = renderToStaticMarkup(
      <AgentChangesModal
        target={{ turnId: "t1", agentKey: CHAR_KIRA.id }}
        bundle={bundle}
        onClose={vi.fn()}
      />
    );
    expect(charHtml).toContain("Kira Vance");

    const partyHtml = renderToStaticMarkup(
      <PartyManagementModal
        isOpen={true}
        onClose={vi.fn()}
        parties={[]}
        activeLocationId={LOC_MAIN.id}
        locations={[LOC_MAIN]}
        presentCharacterIds={[CHAR_KIRA.id]}
        characterRecords={{ [CHAR_KIRA.id]: CHAR_KIRA }}
        characterStates={bundle.character_states ?? {}}
        onSubmitPartyTurn={vi.fn()}
        onOverrideCharacterLocation={vi.fn()}
        onCreateNpcParty={vi.fn()}
        onDisbandNpcParty={vi.fn()}
      />
    );
    expect(partyHtml).toContain("Your Party");

    const newCampHtml = renderToStaticMarkup(
      <NewCampaignModal
        worlds={[WORLD]}
        characters={[CHAR_KIRA]}
        personas={[PERSONA]}
        onClose={vi.fn()}
        onCreate={vi.fn()}
      />
    );
    expect(newCampHtml).toContain("Launch Campaign");
  });

  it("verifies styles.css declares @layer ordering, imports all 48 split partials in order, removes legacy files, and keeps every partial <= 900 LOC", async () => {
    const nodeFsSpecifier = "node:fs";
    const fs = (await import(/* @vite-ignore */ nodeFsSpecifier)) as {
      readFileSync: (fileUrl: URL, encoding: "utf-8") => string;
      readdirSync: (dirUrl: URL) => string[];
    };
    const manifest = fs.readFileSync(new URL("../../styles.css", import.meta.url), "utf-8");
    const layerDeclMatch = manifest.match(/^@layer\s+([^;]+);/m);
    expect(layerDeclMatch?.[1].split(",").map((s) => s.trim())).toEqual([
      "tokens",
      "base",
      "primitives",
      "features",
      "responsive",
    ]);

    const importMatches = Array.from(
      manifest.matchAll(/@import\s+"\.\/styles\/([^"]+)"\s+layer\(([^)]+)\);/g)
    );
    const imports = importMatches.map((m) => m[1]);
    const layers = importMatches.map((m) => m[2].trim());

    const expectedEntries: Array<[string, string]> = [
      ["00-tokens.css", "tokens"],
      ["01-base-and-shell.css", "base"],
      ["02-primitives.css", "primitives"],
      ["03-sidebar.css", "features"],
      ["04a-chat-stage-and-turns.css", "features"],
      ["04e-arrival-and-pass-time.css", "features"],
      ["04b-choices-cognition-and-dice.css", "features"],
      ["04f-agent-pills-and-telemetry.css", "features"],
      ["04c-whispers-and-context-health.css", "features"],
      ["04g-turn-routing-popover.css", "features"],
      ["04d-prose-diagnostics.css", "features"],
      ["04h-prose-tweak-and-replace.css", "features"],
      ["05a-composer-and-wand.css", "features"],
      ["05d-mentions-and-slash.css", "features"],
      ["05b-gm-talk-drawer.css", "features"],
      ["05c-gm-proposals-and-routing.css", "features"],
      ["05e-workspace-gm-drawer.css", "features"],
      ["05f-workspace-gm-proposals.css", "features"],
      ["05g-gm-chapter-proposals.css", "features"],
      ["05h-gm-character-proposals.css", "features"],
      ["05i-viewpoint-switch-drawer.css", "features"],
      ["06a-inspector-panel-and-lore.css", "features"],
      ["06b-map-links-stance-and-schedule.css", "features"],
      ["07a-modals-forms-and-auth.css", "features"],
      ["07b-guards-seed-and-add-character.css", "features"],
      ["07c-save-world-from-campaign.css", "features"],
      ["08-notes.css", "features"],
      ["09a-providers-deck.css", "features"],
      ["09e-model-deck-and-pickers.css", "features"],
      ["09b-situational-routing.css", "features"],
      ["09c-model-config-wizard.css", "features"],
      ["09f-model-wizard-reuse-and-pull.css", "features"],
      ["09d-prose-samplers.css", "features"],
      ["10-home.css", "features"],
      ["11a-prompt-presets.css", "features"],
      ["11c-admin-comms-banner.css", "features"],
      ["11b-admin-messages.css", "features"],
      ["12a-world-codex-browser.css", "features"],
      ["12b-codex-character-and-mechanics.css", "features"],
      ["13a-parties-and-map-search.css", "features"],
      ["13e-map-canvas-controls.css", "features"],
      ["13b-spatial-consistency.css", "features"],
      ["13f-clock-routines.css", "features"],
      ["13g-travel-passage-settings.css", "features"],
      ["13c-map-location-picker.css", "features"],
      ["13d-appointments.css", "features"],
      ["14a-story-and-branch-graph.css", "features"],
      ["14c-bookmarks-and-major-events.css", "features"],
      ["14b-campaign-chapters.css", "features"],
      ["14d-chapter-markdown-and-editor.css", "features"],
      ["15a-responsive-shell-and-mobile.css", "responsive"],
      ["15b-responsive-phone-and-a11y.css", "responsive"],
    ];

    expect(imports).toEqual(expectedEntries.map(([name]) => name));
    expect(layers).toEqual(expectedEntries.map(([, layer]) => layer));
    expect(layers.slice(-2)).toEqual(["responsive", "responsive"]);

    const removedLegacy = [
      "04-chat-and-turns.css",
      "04a-chat-stage-and-arrival.css",
      "04c-whispers-telemetry-and-routing.css",
      "05-composer-and-slash.css",
      "05a-composer-mentions-and-slash.css",
      "06-inspector-and-lore.css",
      "07-modals-and-forms.css",
      "09-providers-and-models.css",
      "09a-providers-and-model-deck.css",
      "11-prompts-and-admin.css",
      "12-world-codex.css",
      "13-parties-and-map-search.css",
      "13a-parties-and-map-controls.css",
      "13b-spatial-consistency-and-routines.css",
      "14-story-and-bookmarks.css",
      "14a-branch-graph-and-bookmarks.css",
      "15-responsive.css",
    ];
    const filesOnDisk = fs
      .readdirSync(new URL("../../styles/", import.meta.url))
      .filter((f) => f.endsWith(".css"));
    for (const legacy of removedLegacy) {
      expect(filesOnDisk).not.toContain(legacy);
    }
    for (const [partial] of expectedEntries) {
      expect(filesOnDisk).toContain(partial);
      const loc = fs
        .readFileSync(new URL(`../../styles/${partial}`, import.meta.url), "utf-8")
        .replace(/\r?\n$/, "")
        .split(/\r?\n/).length;
      expect(loc).toBeLessThanOrEqual(900);
    }

    const css05b = fs.readFileSync(new URL("../../styles/05b-gm-talk-drawer.css", import.meta.url), "utf-8");
    expect(css05b).toContain(".btn.gm-clear-btn--confirm:hover:not(:disabled)");
    expect(css05b).toContain(".btn.gm-try-at-btn:hover:not(:disabled)");

    const auditScriptSpecifier = "../../../scripts/audit-css.mjs";
    const { validateStylesheetManifest } = (await import(
      /* @vite-ignore */ auditScriptSpecifier
    )) as {
      validateStylesheetManifest: (
        manifestCss: string,
        styleFilesOnDisk?: string[]
      ) => { errors: string[]; imports: string[]; layers: string[] };
    };

    expect(validateStylesheetManifest(manifest, filesOnDisk).errors).toEqual([]);
    expect(
      validateStylesheetManifest(
        `@import "./styles/00-tokens.css" layer(tokens);\n@import "./styles/15a.css" layer(responsive);`,
        ["00-tokens.css", "15a.css"]
      ).errors.join("\n")
    ).toMatch(/appears before initial/);
    expect(
      validateStylesheetManifest(
        `@layer base, tokens, primitives, features, responsive;\n@import "./styles/15a.css" layer(responsive);`,
        ["15a.css"]
      ).errors.join("\n")
    ).toMatch(/must match exact order/);
    expect(
      validateStylesheetManifest(
        `@layer tokens, base, primitives, features, responsive;\n@layer tokens, base, primitives, features, responsive;\n@import "./styles/15a.css" layer(responsive);`,
        ["15a.css"]
      ).errors.join("\n")
    ).toMatch(/Duplicate @layer/);
    expect(
      validateStylesheetManifest(
        `@layer tokens, base, primitives, features, responsive {}\n@import "./styles/15a.css" layer(responsive);`,
        ["15a.css"]
      ).errors.join("\n")
    ).toMatch(/@layer block/);
    expect(
      validateStylesheetManifest(
        `@layer tokens, base, primitives, features, responsive, ;\n@import "./styles/15a.css" layer(responsive);`,
        ["15a.css"]
      ).errors.join("\n")
    ).toMatch(/must match exact order/);
    expect(
      validateStylesheetManifest(
        `@layer tokens, base, primitives, features, responsive;\n@import "./styles/00-tokens.css";`,
        ["00-tokens.css"]
      ).errors.join("\n")
    ).toMatch(/Unlayered @import/);
    expect(
      validateStylesheetManifest(
        `@layer tokens, base, primitives, features, responsive;\n@import "./styles/03-sidebar.css" layer(features);\n@import "./styles/01.css" layer(base);\n@import "./styles/15a.css" layer(responsive);`,
        ["03-sidebar.css", "01.css", "15a.css"]
      ).errors.join("\n")
    ).toMatch(/Out-of-order layer\(base\)/);
    expect(
      validateStylesheetManifest(
        `@layer tokens, base, primitives, features, responsive;\n@import "./styles/03-sidebar.css" layer(features);`,
        ["03-sidebar.css"]
      ).errors.join("\n")
    ).toMatch(/Final @import .* layer\(responsive\)/);
    expect(
      validateStylesheetManifest(
        `@layer tokens, base, primitives, features, responsive;\n@import "./styles/03-sidebar.css" layer(unknown);\n@import "./styles/15a.css" layer(responsive);`,
        ["03-sidebar.css", "15a.css"]
      ).errors.join("\n")
    ).toMatch(/Unknown layer "unknown"/);
    expect(
      validateStylesheetManifest(
        `@layer tokens, base, primitives, features, responsive;\n@import url("./styles/15a.css" layer(responsive);`,
        ["15a.css"]
      ).errors.join("\n")
    ).toMatch(/Malformed @import/);
    expect(
      validateStylesheetManifest(
        `@layer tokens, base, primitives, features, responsive;\n@import "./styles/15a.css") layer(responsive);`,
        ["15a.css"]
      ).errors.join("\n")
    ).toMatch(/Malformed @import|Unlayered @import/);
    expect(
      validateStylesheetManifest(
        `@layer tokens, base, primitives, features, responsive;\nbody { color: red; }\n@import "./styles/15a.css" layer(responsive);`,
        ["15a.css"]
      ).errors.join("\n")
    ).toMatch(/Unlayered top-level rule/);
    expect(
      validateStylesheetManifest(
        `@layer tokens, base, primitives, features, responsive;\n@import "./styles/15a.css" layer(responsive);`,
        ["15a.css", "orphan.css"]
      ).errors.join("\n")
    ).toMatch(/Orphan CSS partial/);
  });

  it("extractErrorMessage safely handles Error instances, plain message objects, and non-error values", () => {
    expect(extractErrorMessage(new Error("boom"))).toBe("boom");
    expect(extractErrorMessage(new Error(""))).toBeNull();
    expect(extractErrorMessage({ message: "plain obj" })).toBe("plain obj");
    expect(extractErrorMessage({ message: "" })).toBeNull();
    expect(extractErrorMessage("string failure")).toBeNull();
    expect(extractErrorMessage(null)).toBeNull();
  });

  it("keeps all 7 decomposed shell components within their FRD LOC caps", () => {
    const shellCaps: Array<[string, string, number]> = [
      ["components/inspector/AgentChangesModal.tsx", agentChangesModalRaw, 180],
      ["components/party/PartyManagementModal.tsx", partyManagementModalRaw, 350],
      ["components/providers/wizard/ModelConfigWizardModal.tsx", modelConfigWizardModalRaw, 480],
      ["components/story/BranchGraphCanvas.tsx", branchGraphCanvasRaw, 350],
      ["components/world/WorldCodexTab.tsx", worldCodexTabRaw, 350],
      ["components/world/WorldInspectorModal.tsx", worldInspectorModalRaw, 450],
      ["components/NewCampaignModal.tsx", newCampaignModalRaw, 400],
    ];
    for (const [relPath, sourceRaw, maxLoc] of shellCaps) {
      const loc = sourceRaw.split("\n").length;
      expect(loc, `${relPath} exceeded FRD cap (${loc} > ${maxLoc})`).toBeLessThanOrEqual(maxLoc);
    }
  });
});
