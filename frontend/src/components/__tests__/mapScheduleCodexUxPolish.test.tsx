import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import liveInspectorSource from "../LiveInspector.tsx?raw";
import mapLocationPickerSource from "../map/MapLocationPickerModal.tsx?raw";
import codexDetailPaneSource from "../world/codex/CodexDetailPane.tsx?raw";
import { MapLocationPickerModal } from "../map/MapLocationPickerModal";
import { CampaignCharacterRelocateRow } from "../world/codexCharacter/CampaignCharacterRelocateRow";
import { CampaignCharacterScheduleTab } from "../world/codexCharacter/CampaignCharacterScheduleTab";
import { CodexDossierHeader } from "../world/codexCharacter/CodexDossierHeader";
import { WorldInspectorMapTab } from "../world/inspector/WorldInspectorBaseAndMapTabs";
import type {
  CharacterRecord,
  CharacterStateSnapshot,
  LocationEdge,
  LocationNode,
  PersonaRecord,
} from "../../types";

const LOC_HUB: LocationNode = {
  id: "loc_hub",
  world_id: "w1",
  name: "Courtyard",
  summary: "Open campus quad",
  description: "Paved walkways.",
  environmental_tags: ["quad"],
  is_starting_location: true,
};

const LOC_DORM: LocationNode = {
  id: "loc_dorm",
  world_id: "w1",
  name: "Dorm E-4",
  summary: "Quiet dorm wing",
  description: "Fluorescent halls.",
  environmental_tags: ["dorm"],
  is_starting_location: false,
};

const LOC_SECRET: LocationNode = {
  id: "loc_secret",
  world_id: "w1",
  name: "Hidden Attic",
  summary: "Sealed loft",
  description: "Dusty rafters.",
  environmental_tags: ["secret"],
  is_starting_location: false,
};

const EDGES_HUB_TO_DORM: LocationEdge[] = [
  {
    id: "edge_hub_dorm",
    world_id: "w1",
    from_location_id: LOC_HUB.id,
    to_location_id: LOC_DORM.id,
    direction_label: "North",
    compass_direction: "N",
    distance_meters: 80,
    is_secret: false,
    speed_modifier: 1,
    obstacles: [],
    is_blocked: false,
  },
  {
    id: "edge_dorm_secret",
    world_id: "w1",
    from_location_id: LOC_DORM.id,
    to_location_id: LOC_SECRET.id,
    direction_label: "Trapdoor",
    compass_direction: "N",
    distance_meters: 10,
    is_secret: true,
    speed_modifier: 1,
    obstacles: [],
    is_blocked: false,
  },
];

const LILLY: CharacterRecord = {
  id: "char_lilly",
  version: 1,
  name: "Lilly",
  tagline: "The quiet observer from the back row",
  species: "Human",
  sex: "Female",
  pronouns: "she/her",
  age: "17",
  physical_appearance: "Short girl with glasses.",
  core_persona: "Observant",
  communication_style: ["Soft-spoken"],
  quirks_flaws: ["Shy"],
  moral_code: ["Kind"],
  baseline_psyche: {
    mood_label: "Calm",
    valence: 0.1,
    arousal: 0.3,
    core_drive: "Belong",
    core_fear: "humiliation",
    default_want: "Study quietly",
    default_plan: "Read",
    temperament: {
      archetype: "balanced",
      relational_inertia: 0.5,
      negativity_ratio: 1.0,
      theta_pos_base: 0.35,
      theta_neg_base: 0.35,
      composure_resilience: 0.5,
    },
  },
  voice_anchors: [],
  equipped: [],
  inventory: [],
  memory_shards: [],
  initial_message: "",
  tags: ["shy", "cute", "short", "blonde-hair", "glasses"],
  creator: "test",
  creator_notes: "",
  portraits: {},
  gallery: [],
  created_at: "2026-01-01T00:00:00Z",
};

const LILLY_STATE: CharacterStateSnapshot = {
  turn_id: "t1",
  character_id: LILLY.id,
  current_location_id: LOC_DORM.id,
  mood_label: "Calm",
  valence: 0.1,
  arousal: 0.3,
  active_want: "Study",
  active_plan: "Read",
  relationship_notes: {},
  equipped: [],
  inventory: [],
  unlocked_persona_keys: [],
  persona_knowledge_provenance: {},
  movement_plan: null,
};

const PERSONA: PersonaRecord = {
  id: "persona_1",
  owner_id: "u1",
  name: "Alex",
  tagline: "Night-shift archivist",
  species: "Human",
  sex: "Non-binary",
  pronouns: "they/them",
  age: "22",
  age_is_secret: false,
  tags: ["curious", "night-owl"],
  equipped: [],
  inventory: [],
  lore_entries: [],
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
};

async function readStyleFile(filename: string): Promise<string> {
  const fsSpec = "node:fs";
  const fs = (await import(/* @vite-ignore */ fsSpec)) as {
    readFileSync: (path: URL, encoding: string) => string;
  };
  return fs.readFileSync(new URL(`../../styles/${filename}`, import.meta.url), "utf8");
}

describe("Map, Schedule & Codex UX Polish Regressions", () => {
  it("renders CodexDossierHeader with 3-line ordering for Character & Persona", () => {
    const charHtml = renderToStaticMarkup(
      <CodexDossierHeader
        kind="character"
        character={LILLY}
        isPrimary={true}
        isPresent={false}
        elsewhereLocationName={LOC_DORM.name}
        mapFocusTarget={{ kind: "location", id: LOC_DORM.id }}
        onOpenOnMap={() => {}}
      />
    );

    const statusIdx = charHtml.indexOf("Primary Character");
    const locIdx = charHtml.indexOf("Elsewhere: Dorm E-4");
    const tempIdx = charHtml.indexOf("Balanced Realist");
    const demoRowIdx = charHtml.indexOf("codex-badge-row--demographics");
    const speciesIdx = charHtml.indexOf(">Human<");
    const sexIdx = charHtml.indexOf(">Female<");
    const pronounsIdx = charHtml.indexOf(">she/her<");
    const ageIdx = charHtml.indexOf("Age: 17");
    const tagsRowIdx = charHtml.indexOf("codex-char-header-tags");
    const tagIdx = charHtml.indexOf(">shy<");

    expect(statusIdx).toBeGreaterThan(-1);
    expect(statusIdx).toBeLessThan(locIdx);
    expect(locIdx).toBeLessThan(tempIdx);
    expect(tempIdx).toBeLessThan(demoRowIdx);
    expect(demoRowIdx).toBeLessThan(speciesIdx);
    expect(speciesIdx).toBeLessThan(sexIdx);
    expect(sexIdx).toBeLessThan(pronounsIdx);
    expect(pronounsIdx).toBeLessThan(ageIdx);
    expect(ageIdx).toBeLessThan(tagsRowIdx);
    expect(tagsRowIdx).toBeLessThan(tagIdx);
    expect(charHtml).toContain("codex-location-pill-btn");

    const personaHtml = renderToStaticMarkup(
      <CodexDossierHeader kind="persona" persona={PERSONA} />
    );
    expect(personaHtml.indexOf("Player Persona")).toBeLessThan(
      personaHtml.indexOf("codex-badge-row--demographics")
    );
    expect(personaHtml.indexOf("codex-badge-row--demographics")).toBeLessThan(
      personaHtml.indexOf("codex-char-header-tags")
    );
    expect(personaHtml).toContain("they/them");
    expect(personaHtml).toContain("night-owl");
  });

  it("defines global button primitives, location pill font-family, routine sizing, and elevated picker z-index in CSS", async () => {
    const baseCss = await readStyleFile("01-base-and-shell.css");
    expect(baseCss).toContain(".btn-primary");
    expect(baseCss).toContain(".btn-secondary");
    expect(baseCss).toContain(".btn-sm");
    expect(baseCss).toContain(".btn-xs");
    expect(baseCss).toContain(".icon-btn-sm");

    const codexCss = await readStyleFile("12b-codex-character-and-mechanics.css");
    const pillRuleMatch = codexCss.match(/\.codex-location-pill-btn\s*\{[^}]*\}/);
    expect(pillRuleMatch?.[0]).toContain("font-family: inherit");
    expect(pillRuleMatch?.[0]).not.toMatch(/\bfont:\s*inherit/);

    const routineCss = await readStyleFile("13f-clock-routines.css");
    expect(routineCss).toContain(".routine-days-select");
    expect(routineCss).toContain("height: 30px");

    const pickerCss = await readStyleFile("13c-map-location-picker.css");
    expect(pickerCss).toContain("calc(var(--z-modal) + 200)");
  });

  it("renders MapLocationPickerModal with .modal-panel, .btn styling, confirmLabel, warningBanner, and origin block", () => {
    const html = renderToStaticMarkup(
      <MapLocationPickerModal
        isOpen={true}
        pickerMode="single"
        title="Relocate Lilly"
        confirmLabel="Move Here"
        warningBanner={<span>Leaves current party.</span>}
        disallowOriginConfirmation={true}
        originLocationId={LOC_DORM.id}
        playerLocationId={LOC_HUB.id}
        initialSelectedLocationIds={[LOC_DORM.id]}
        locations={[LOC_HUB, LOC_DORM]}
        containers={[]}
        edges={[]}
        unlockLore={false}
        onConfirmSingle={() => {}}
        onCancel={() => {}}
      />
    );

    expect(html).toContain("modal-panel map-picker-modal");
    expect(html).toContain("btn btn-primary btn-sm");
    expect(html).toContain("btn btn-secondary btn-sm");
    expect(html).toContain("Move Here");
    expect(html).toContain("Leaves current party.");
    expect(html).toContain("map-picker-warning-banner");
    expect(html).toMatch(/<button[^>]*disabled[^>]*>.*Move Here<\/button>/);
  });

  it("renders Codex -> Map return bar, kept-mounted hidden Schedule tab, and 1-step Move relocate trigger", () => {
    const mapTabHtml = renderToStaticMarkup(
      <WorldInspectorMapTab
        activeTab="map"
        mode="campaign"
        isCampaignMode={true}
        worldId="w1"
        activeWorldId="w1"
        name="Campus"
        globalRules={{
          genre: "Slice of Life",
          tone: "Grounded",
          setting_overview: "Modern academy.",
          tech_or_magic_rules: "Everyday realism.",
          starting_timestamp: "2026-12-07 08:30",
        }}
        effectiveContainers={[]}
        effectiveLocations={[LOC_HUB, LOC_DORM]}
        effectiveEdges={[]}
        activeLocationId={LOC_HUB.id}
        campaignUnlockLore={false}
        isMutatingLocked={false}
        revealedLoreIds={[]}
        revealedEdgeIds={[]}
        revealedPropIds={[]}
        parties={[]}
        characterStates={{ [LILLY.id]: LILLY_STATE }}
        characterRecords={{ [LILLY.id]: LILLY }}
        worldTimestamp="2026-12-07 08:30"
        loreNodes={[]}
        activePersona={PERSONA}
        campaignCharacters={[]}
        visitedContainerIds={[]}
        media={[]}
        externalMapFocus={null}
        mapReturnLabel="Lilly"
        onReturnToCodex={() => {}}
        isDirty={false}
        saving={false}
        onCreateStarterLocation={() => {}}
        onOpenReimagine={() => {}}
        onSaveMapEditor={async () => true}
        onRequestClose={() => {}}
        onChangeGraph={() => {}}
        onOpenInternalMechanicsHelp={() => {}}
      />
    );
    expect(mapTabHtml).toContain("world-map-return-bar");
    expect(mapTabHtml).toContain("Return to Lilly");

    const hiddenScheduleHtml = renderToStaticMarkup(
      <CampaignCharacterScheduleTab
        character={LILLY}
        state={LILLY_STATE}
        locations={[LOC_HUB, LOC_DORM]}
        unlockLore={false}
        isMutatingLocked={false}
        isActive={false}
      />
    );
    expect(hiddenScheduleHtml).toContain("display:none");

    const relocateRowHtml = renderToStaticMarkup(
      <CampaignCharacterRelocateRow
        characterId={LILLY.id}
        characterName={LILLY.name}
        currentLocationId={LOC_DORM.id}
        partyRole="npc_party"
        partyName="Study Group"
        locations={[LOC_HUB, LOC_DORM]}
        isMutatingLocked={false}
        onRelocateCharacter={() => {}}
      />
    );
    expect(relocateRowHtml).toContain("Move…");
    expect(relocateRowHtml).toContain("Study Group");
    expect(relocateRowHtml).not.toContain("<select");
  });

  it("filters secret origin locations in Player Mode and enables Move Here when another reachable location is selected", () => {
    const html = renderToStaticMarkup(
      <MapLocationPickerModal
        isOpen={true}
        pickerMode="single"
        title="Relocate Lilly"
        confirmLabel="Move Here"
        disallowOriginConfirmation={true}
        originLocationId={LOC_SECRET.id}
        playerLocationId={LOC_HUB.id}
        initialSelectedLocationIds={[LOC_DORM.id]}
        locations={[LOC_HUB, LOC_DORM, LOC_SECRET]}
        containers={[]}
        edges={EDGES_HUB_TO_DORM}
        unlockLore={false}
        onConfirmSingle={() => {}}
        onCancel={() => {}}
      />
    );

    expect(html).not.toContain(LOC_SECRET.name);
    expect(html).toContain("Hidden");
    expect(html).toContain(LOC_DORM.name);
    const confirmBtn =
      html.match(/<button[^>]*class="btn btn-primary btn-sm"[^>]*>[\s\S]*?Move Here<\/button>/)?.[0] ??
      "";
    expect(confirmBtn).not.toBe("");
    expect(confirmBtn).not.toMatch(/^<button[^>]*disabled/);
  });

  it("omits demographics and tag rows in CodexDossierHeader when empty", () => {
    const emptyChar: CharacterRecord = {
      ...LILLY,
      species: "",
      sex: "",
      pronouns: "",
      age: "",
      tags: [],
    };
    const charHtml = renderToStaticMarkup(
      <CodexDossierHeader kind="character" character={emptyChar} isPrimary={false} />
    );
    expect(charHtml).not.toContain("codex-badge-row--demographics");
    expect(charHtml).not.toContain("codex-char-header-tags");

    const emptyPersona: PersonaRecord = {
      ...PERSONA,
      species: "",
      sex: "",
      pronouns: "",
      age: "",
      tags: [],
    };
    const personaHtml = renderToStaticMarkup(
      <CodexDossierHeader kind="persona" persona={emptyPersona} />
    );
    expect(personaHtml).not.toContain("codex-badge-row--demographics");
    expect(personaHtml).not.toContain("codex-char-header-tags");
  });

  it("enforces source contracts for LiveInspector dirty guard, 4-path origin confirmation guard, and CodexDetailPane schedule context parity", () => {
    expect(liveInspectorSource).toContain("onClose={requestPlainFullMapClose}");
    expect(liveInspectorSource).toContain("onRequestClose={requestPlainFullMapClose}");
    expect(liveInspectorSource).toContain("navHistory?.guardPrompt");
    expect(liveInspectorSource).toContain("pendingFullMapAfterCloseRef.current = null;");

    const canConfirmCalls = mapLocationPickerSource.match(/canConfirmSingle\(/g)?.length ?? 0;
    expect(canConfirmCalls).toBeGreaterThanOrEqual(4);
    expect(mapLocationPickerSource).toContain("createPortal(modalMarkup, document.body)");
    expect(mapLocationPickerSource).toMatch(
      /className="modal-backdrop map-picker-backdrop"[\s\S]*?onClick=\{\(e\)\s*=>\s*\{[\s\S]*?e\.stopPropagation\(\);[\s\S]*?requestClose\(\);/
    );
    expect(mapLocationPickerSource).toMatch(
      /if \(!isImeComposing\(e\) && e\.key === "Enter"\)\s*\{\s*e\.preventDefault\(\);\s*e\.stopPropagation\(\);\s*if \(searchResults\.length > 0\)/
    );

    const scheduleCtxPasses =
      codexDetailPaneSource.match(/scheduleContext=\{scheduleContext\}/g)?.length ?? 0;
    expect(scheduleCtxPasses).toBeGreaterThanOrEqual(2);
    expect(codexDetailPaneSource).not.toContain("onScheduleDirtyChange");
  });
});
