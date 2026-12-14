import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import {
  SECRET_ROUTINE_LOCATION_SENTINEL,
  type CampaignStateBundle,
  type CharacterRecord,
  type LocationEdge,
  type LocationNode,
  type PersonaRecord,
  type WorldRecord,
} from "../../types";
import { CharacterBaseTab } from "../character/CharacterBaseTab";
import { CharacterDefaultRoutineSection } from "../character/CharacterDefaultRoutineSection";
import { sanitizeDefaultRoutineForSave } from "../character/characterInspectorHelpers";
import { AddCampaignCharacterModal } from "../inspector/AddCampaignCharacterModal";
import { NewCampaignSoloRow } from "../newCampaign/NewCampaignSoloRow";
import { buildCreateCampaignPayload } from "../newCampaign/newCampaignInitializers";
import {
  buildMaskedStep3RoutineDisplay,
  hasAnyInvalidStep3DraftRoutine,
  mergeEditedStep3RoutineEntries,
  parseSuggestedStep3Routine,
  resolveEffectiveSoloRoutine,
} from "../newCampaign/step3RoutineHelpers";
import {
  reconcileStateOnWorldChange,
  sanitizeDraftRoutine,
} from "../newCampaignHelpers";
import {
  copyRoutineFromSource,
  getEligibleRoutineSources,
} from "../../utils/scheduleImportHelpers";

const HUB: LocationNode = {
  id: "w1_hub",
  world_id: "w1",
  name: "Station Hub",
  summary: "Main hub",
  description: "Arrival plaza.",
  environmental_tags: [],
  is_starting_location: true,
  is_character_starting_location: false,
};

const CAFE: LocationNode = {
  id: "w1_cafe",
  world_id: "w1",
  name: "Corner Cafe",
  summary: "Cafe",
  description: "Coffee bar.",
  environmental_tags: [],
  is_starting_location: false,
  is_character_starting_location: true,
};

const OFFICE: LocationNode = {
  id: "w1_office",
  world_id: "w1",
  name: "Ops Office",
  summary: "Office",
  description: "Consoles.",
  environmental_tags: [],
  is_starting_location: false,
  is_character_starting_location: false,
};

const VAULT: LocationNode = {
  id: "w1_vault",
  world_id: "w1",
  name: "Secret Vault",
  summary: "Hidden vault",
  description: "Secret backroom.",
  environmental_tags: [],
  is_starting_location: false,
  is_character_starting_location: false,
};

const VAULT_B: LocationNode = {
  id: "w1_vault_b",
  world_id: "w1",
  name: "Inner Sanctum",
  summary: "Second secret room",
  description: "Deep chamber.",
  environmental_tags: [],
  is_starting_location: false,
  is_character_starting_location: false,
};

const EDGES: LocationEdge[] = [
  {
    id: "e_hub_cafe",
    world_id: "w1",
    from_location_id: HUB.id,
    to_location_id: CAFE.id,
    direction_label: "East",
    compass_direction: "E",
    distance_meters: 400,
    speed_modifier: 1,
    obstacles: [],
    is_blocked: false,
    is_secret: false,
  },
  {
    id: "e_cafe_office",
    world_id: "w1",
    from_location_id: CAFE.id,
    to_location_id: OFFICE.id,
    direction_label: "North",
    compass_direction: "N",
    distance_meters: 400,
    speed_modifier: 1,
    obstacles: [],
    is_blocked: false,
    is_secret: false,
  },
  {
    id: "e_office_vault",
    world_id: "w1",
    from_location_id: OFFICE.id,
    to_location_id: VAULT.id,
    direction_label: "Hatch",
    compass_direction: "N",
    distance_meters: 200,
    speed_modifier: 1,
    obstacles: [],
    is_blocked: false,
    is_secret: true,
  },
  {
    id: "e_vault_sanctum",
    world_id: "w1",
    from_location_id: VAULT.id,
    to_location_id: VAULT_B.id,
    direction_label: "Trapdoor",
    compass_direction: "N",
    distance_meters: 200,
    speed_modifier: 1,
    obstacles: [],
    is_blocked: false,
    is_secret: true,
  },
];

function makeWorld(
  id = "w1",
  timestamp = "2084-06-15 08:00",
  locs: LocationNode[] = [HUB, CAFE, OFFICE, VAULT, VAULT_B]
): WorldRecord {
  return {
    id,
    name: id === "w1" ? "Clock Sector" : "Other Sector",
    global_rules: {
      genre: "Cyberpunk",
      tone: "Noir",
      setting_overview: "Sector",
      tech_or_magic_rules: "Standard",
      starting_timestamp: timestamp,
    },
    containers: [],
    locations: locs.map((l) => ({ ...l, world_id: id })),
    edges: id === "w1" ? EDGES : [],
    lore_nodes: [],
    media: [],
    pending_deletion: false,
    created_at: "2026-01-01T00:00:00Z",
  };
}

function makeCharacter(overrides: Partial<CharacterRecord> = {}): CharacterRecord {
  return {
    id: overrides.id ?? "c_mira",
    world_id: overrides.world_id === undefined ? "w1" : overrides.world_id,
    default_starting_location_id: overrides.default_starting_location_id ?? CAFE.id,
    default_routine:
      overrides.default_routine === undefined
        ? {
            routine_entries: [
              {
                target_time: "08:00",
                location_id: CAFE.id,
                label: "Morning shift",
                days_of_week: [0, 1, 2, 3, 4],
              },
              {
                target_time: "14:00",
                location_id: VAULT.id,
                label: "Secret Ledger",
              },
              {
                target_time: "22:00",
                location_id: VAULT_B.id,
                label: "Sanctum Meet",
              },
            ],
            unit_speed_modifier: 1.25,
            known_secret_links: [
              { from_location_id: OFFICE.id, to_location_id: VAULT.id, bidirectional: true },
            ],
            bypass_blocked_links: [],
          }
        : overrides.default_routine,
    name: overrides.name ?? "Mira",
    tagline: "Night courier",
    character_bio: "Knows every passage.",
    core_persona: "Calm and observant.",
    initial_message: "Careful.",
    inventory: [],
    voice_anchors: [],
    baseline_psyche: {
      mood_label: "Focused",
      valence: 0,
      arousal: 0.3,
      core_drive: "Deliver",
      core_fear: "Exposure",
      default_want: "Observe",
      default_plan: "Patrol",
    },
    memory_shards: [],
    tags: [],
    creator: "test",
    creator_notes: "",
    portraits: {},
    gallery: [],
    version: 1,
    created_at: "2026-01-01T00:00:00Z",
  };
}

describe("Pre-populated Character Default Routines UI & Step 3", () => {
  it("renders CharacterDefaultRoutineSection in CharacterBaseTab with disabled hints and single pace control", () => {
    const world = makeWorld();
    const char = makeCharacter();

    const linkedHtml = renderToStaticMarkup(
      <CharacterBaseTab
        characterId={char.id}
        worlds={[world]}
        data={{
          name: char.name,
          world_id: world.id,
          default_starting_location_id: CAFE.id,
          default_routine: char.default_routine,
          tagline: char.tagline,
        }}
      />
    );
    expect(linkedHtml).toContain("Default Daily Routine");
    expect(linkedHtml).toContain("3 stops");
    expect(linkedHtml).toContain("1 override");
    // RoutineStopsEditor renders with hideSpeedControl=true so only TravelSettingsPanel shows Pace
    expect(linkedHtml).toContain("Travel &amp; Passage Settings");

    const standaloneHtml = renderToStaticMarkup(
      <CharacterBaseTab
        worlds={[world]}
        data={{
          name: char.name,
          world_id: null,
          default_routine: null,
          tagline: char.tagline,
        }}
      />
    );
    expect(standaloneHtml).toContain("Not configured");

    const staleHtml = renderToStaticMarkup(
      <CharacterBaseTab
        worlds={[makeWorld("w1", "2084-06-15 08:00", [HUB, CAFE])]}
        data={{
          name: char.name,
          world_id: "w1",
          default_starting_location_id: CAFE.id,
          default_routine: char.default_routine,
          tagline: char.tagline,
        }}
      />
    );
    expect(staleHtml).toContain("removed locations and will be pruned on save");
  });

  it("preserves days_of_week and non-secret-reachable pool across Step 3 helpers", () => {
    const w1 = makeWorld();
    const char = makeCharacter();
    const sanitized = sanitizeDraftRoutine(
      {
        routine_entries: [
          { target_time: "09:00", location_id: CAFE.id, label: "Weekdays", days_of_week: [0, 1, 2, 3, 4] },
          { target_time: "09:00", location_id: HUB.id, label: "Weekends", days_of_week: [5, 6] },
        ],
        unit_speed_modifier: 1.0,
        inherit_default_link_overrides: true,
      },
      new Set([HUB.id, CAFE.id, OFFICE.id])
    );
    expect(sanitized?.routine_entries).toHaveLength(2);
    expect(sanitized?.routine_entries[0].days_of_week).toEqual([0, 1, 2, 3, 4]);
    expect(sanitized?.routine_entries[1].days_of_week).toEqual([5, 6]);
    expect(sanitized?.inherit_default_link_overrides).toBe(true);

    // reconcileStateOnWorldChange keeps non-spawn visible OFFICE stop while stripping secret VAULT
    const reconciled = reconcileStateOnWorldChange({
      world: w1,
      charLocationMap: {},
      draftNpcParties: [],
      charRoutines: {
        [char.id]: {
          routine_entries: [
            { target_time: "09:00", location_id: OFFICE.id, days_of_week: [0, 1, 2, 3, 4] },
            { target_time: "22:00", location_id: VAULT.id },
          ],
          unit_speed_modifier: 1.0,
        },
      },
    });
    expect(reconciled.charRoutines[char.id]?.routine_entries).toEqual([
      { target_time: "09:00", location_id: OFFICE.id, label: null, days_of_week: [0, 1, 2, 3, 4] },
    ]);

    // hasAnyInvalidStep3DraftRoutine accepts weekday vs weekend at same HH:MM and rejects intersecting days
    expect(
      hasAnyInvalidStep3DraftRoutine({
        canConfigureStartingRoutines: true,
        showNpcBuilder: false,
        npcBuilderRoutine: null,
        draftNpcParties: [],
        effectiveSoloRoutines: {
          [char.id]: {
            routine_entries: sanitized!.routine_entries,
            unit_speed_modifier: sanitized!.unit_speed_modifier ?? 1.0,
            inherit_default_link_overrides: sanitized!.inherit_default_link_overrides,
          },
        },
      })
    ).toBe(false);
    expect(
      hasAnyInvalidStep3DraftRoutine({
        canConfigureStartingRoutines: true,
        showNpcBuilder: false,
        npcBuilderRoutine: null,
        draftNpcParties: [],
        effectiveSoloRoutines: {
          [char.id]: {
            routine_entries: [
              { target_time: "09:00", location_id: CAFE.id, days_of_week: [0, 1, 2] },
              { target_time: "09:00", location_id: HUB.id, days_of_week: [2, 3, 4] },
            ],
            unit_speed_modifier: 1.0,
          },
        },
      })
    ).toBe(true);

    // sanitizeDefaultRoutineForSave prunes removed locations AND removed edge overrides
    const worldWithMissingEdge = {
      ...w1,
      edges: EDGES.filter((e) => e.id !== "e_office_vault"),
    };
    const prunedSave = sanitizeDefaultRoutineForSave(char.default_routine, worldWithMissingEdge);
    expect(prunedSave?.routine_entries).toHaveLength(3);
    expect(prunedSave?.known_secret_links).toEqual([]);

    // parseSuggestedStep3Routine keeps non-spawn visible OFFICE & days_of_week
    const suggested = parseSuggestedStep3Routine(
      [
        { target_time: "10:00", location_id: OFFICE.id, days_of_week: [0, 2, 4] },
        { target_time: "23:00", location_id: VAULT.id },
      ],
      new Set([HUB.id, CAFE.id, OFFICE.id])
    );
    expect(suggested).toHaveLength(1);
    expect(suggested[0].location_id).toBe(OFFICE.id);
    expect(suggested[0].days_of_week).toEqual([0, 2, 4]);
  });

  it("masks secret stops as ???? in Step 3, preserves remaining secret stop on partial delete, and strips on import", () => {
    const w1 = makeWorld();
    const w2 = makeWorld("w2", "2084-06-15 08:00", [HUB, CAFE, OFFICE]);
    const char = makeCharacter();
    const nonSecretIds = new Set([HUB.id, CAFE.id, OFFICE.id]);

    // Matching world inherits default; different world returns null
    const inherited = resolveEffectiveSoloRoutine(char, w1, true, undefined);
    expect(inherited).not.toBeNull();
    expect(inherited?.inherit_default_link_overrides).toBe(true);
    expect(resolveEffectiveSoloRoutine(char, w2, true, undefined)).toBeNull();

    // Masked display hides VAULT & VAULT_B location + label
    const masked = buildMaskedStep3RoutineDisplay(inherited, nonSecretIds);
    expect(masked.hasMaskedStops).toBe(true);
    expect(masked.displayEntries[1].location_id).toBe(SECRET_ROUTINE_LOCATION_SENTINEL);
    expect(masked.displayEntries[1].label).toBeNull();

    // Deleting 1 of 2 secret stops (14:00 VAULT) preserves the remaining secret stop (22:00 VAULT_B)
    const afterDeleteFirstSecret = mergeEditedStep3RoutineEntries(
      inherited!.routine_entries,
      [masked.displayEntries[0], masked.displayEntries[2]],
      nonSecretIds
    );
    expect(afterDeleteFirstSecret.map((e) => e.location_id)).toEqual([CAFE.id, VAULT_B.id]);

    // Step 3 row UI renders Default pill, ???? destination, hides Secret Ledger, and locks masked row time
    const soloRowHtml = renderToStaticMarkup(
      <NewCampaignSoloRow
        character={char}
        selectedWorld={w1}
        edges={EDGES}
        charLocationMap={{}}
        soloRoutine={inherited!}
        routineOverride={undefined}
        isRoutineOpen={true}
        isImportActive={false}
        suggestingKey={null}
        startLocId={HUB.id}
        startingLoc={HUB}
        charStartingLocs={[CAFE]}
        availableSpawnLocations={[HUB, CAFE]}
        nonSecretReachableLocations={[HUB, CAFE, OFFICE]}
        nonSecretReachableIds={nonSecretIds}
        canConfigureStartingRoutines={true}
        isSubmitting={false}
        step3CopySources={[]}
        onSetCharLocationMap={() => {}}
        onSetCharRoutines={() => {}}
        onSetRoutineSpeedDrafts={() => {}}
        onSetOpenRoutineKey={() => {}}
        onSetActiveImportKey={() => {}}
        onClearSuggestUiKey={() => {}}
        onRunRoutineSuggest={() => {}}
      />
    );
    expect(soloRowHtml).toContain(">Default<");
    expect(soloRowHtml).toContain(`aria-label="Clear routine for ${char.name}"`);
    expect(soloRowHtml).not.toContain(`aria-label="Restore default routine for ${char.name}"`);
    expect(soloRowHtml).toContain(">????<");
    expect(soloRowHtml).not.toContain("Secret Vault");
    expect(soloRowHtml).not.toContain("Secret Ledger");
    expect(soloRowHtml).not.toContain("Sanctum Meet");

    // When explicitly cleared (routineOverride=null), soloRow shows Restore and hides Default & Clear
    const clearedRowHtml = renderToStaticMarkup(
      <NewCampaignSoloRow
        character={char}
        selectedWorld={w1}
        edges={EDGES}
        charLocationMap={{}}
        soloRoutine={undefined}
        routineOverride={null}
        isRoutineOpen={false}
        isImportActive={false}
        suggestingKey={null}
        startLocId={HUB.id}
        startingLoc={HUB}
        charStartingLocs={[CAFE]}
        availableSpawnLocations={[HUB, CAFE]}
        nonSecretReachableLocations={[HUB, CAFE, OFFICE]}
        nonSecretReachableIds={nonSecretIds}
        canConfigureStartingRoutines={true}
        isSubmitting={false}
        step3CopySources={[]}
        onSetCharLocationMap={() => {}}
        onSetCharRoutines={() => {}}
        onSetRoutineSpeedDrafts={() => {}}
        onSetOpenRoutineKey={() => {}}
        onSetActiveImportKey={() => {}}
        onClearSuggestUiKey={() => {}}
        onRunRoutineSuggest={() => {}}
      />
    );
    expect(clearedRowHtml).not.toContain(
      'title="Character&#x27;s pre-populated default daily routine">Default<'
    );
    expect(clearedRowHtml).not.toContain(`aria-label="Clear routine for ${char.name}"`);
    expect(clearedRowHtml).toContain(`aria-label="Restore default routine for ${char.name}"`);

    // Step 3 copy/import strips secret stops
    const eligibleCopy = getEligibleRoutineSources({
      sources: [
        {
          unitKind: "solo",
          unitId: char.id,
          unitName: char.name,
          plan: { routine_entries: inherited!.routine_entries },
        },
      ],
      excludeUnitKind: "solo",
      excludeUnitId: "other",
      allowedLocationIds: nonSecretIds,
    });
    expect(eligibleCopy).toHaveLength(1);
    const copied = copyRoutineFromSource(eligibleCopy[0]);
    expect(copied.entries.map((e) => e.location_id)).toEqual([CAFE.id]);

    // buildCreateCampaignPayload omits solo routine when assigned to player party, includes when solo
    const soloPayload = buildCreateCampaignPayload({
      worldId: w1.id,
      worldName: w1.name,
      selectedWorld: w1,
      activePrefix: "Tales from",
      campaignName: "",
      selectableCharacters: [char],
      selectedCharIds: [char.id],
      startInPartyIds: [],
      draftNpcParties: [],
      availableSpawnLocations: [HUB, CAFE],
      nonSecretReachableIds: nonSecretIds,
      startLocId: HUB.id,
      charLocationMap: {},
      charRoutines: {},
      startFocus: "world",
      focusCharId: char.id,
      canConfigureStartingRoutines: true,
      effectiveNarrativeVoice: "storyteller",
    });
    expect("error" in soloPayload).toBe(false);
    if (!("error" in soloPayload)) {
      expect(soloPayload.character_routines?.[char.id]?.routine_entries).toHaveLength(3);
      expect(soloPayload.character_routines?.[char.id]?.inherit_default_link_overrides).toBe(true);
    }

    const partyPayload = buildCreateCampaignPayload({
      worldId: w1.id,
      worldName: w1.name,
      selectedWorld: w1,
      activePrefix: "Tales from",
      campaignName: "",
      selectableCharacters: [char],
      selectedCharIds: [char.id],
      startInPartyIds: [char.id],
      draftNpcParties: [],
      availableSpawnLocations: [HUB, CAFE],
      nonSecretReachableIds: nonSecretIds,
      startLocId: HUB.id,
      charLocationMap: {},
      charRoutines: {},
      startFocus: "world",
      focusCharId: char.id,
      canConfigureStartingRoutines: true,
      effectiveNarrativeVoice: "storyteller",
    });
    expect("error" in partyPayload).toBe(false);
    if (!("error" in partyPayload)) {
      expect(partyPayload.character_routines).toBeUndefined();
    }
  });

  it("renders pre-checked default routine toggle in AddCampaignCharacterModal without leaking secret stops", () => {
    const w1 = makeWorld();
    const char = makeCharacter();
    const otherChar = makeCharacter({ id: "c_other", name: "Vex", default_routine: null });
    const persona: PersonaRecord = {
      id: "p1",
      owner_id: "u1",
      name: "Player",
      age_is_secret: false,
      equipped: [],
      inventory: [],
      lore_entries: [],
      created_at: "2026-01-01T00:00:00Z",
      updated_at: "2026-01-01T00:00:00Z",
    };
    const makeBundle = (
      activeLocation: LocationNode,
      visibleLocations: LocationNode[]
    ): CampaignStateBundle =>
      ({
        campaign: {
          id: "camp_1",
          name: "Live",
          world_id: w1.id,
          character_id: otherChar.id,
          persona_id: persona.id,
          created_at: "2026-01-01T00:00:00Z",
        },
        world: w1,
        character: otherChar,
        persona,
        character_records: {},
        character_states: {},
        active_branch_turns: [],
        all_turn_nodes: [],
        active_location: activeLocation,
        visible_locations: visibleLocations,
        visible_edges: EDGES.filter((e) => !e.is_secret),
        current_world_snapshot: {
          turn_id: "t0",
          world_timestamp: "2084-06-15 08:00",
          active_location_id: activeLocation.id,
          scene_flags: [],
          visited_location_ids: [HUB.id],
          revealed_edge_ids: [],
          parties: [],
        },
        current_character_state: null,
        current_persona_turn_state: null,
        world_lore_nodes: [],
        neighbor_locations: [],
        episodic_chunks: [],
      }) as unknown as CampaignStateBundle;

    const sameRoomBundle = makeBundle(HUB, [HUB, CAFE, OFFICE]);
    const sameRoomHtml = renderToStaticMarkup(
      <AddCampaignCharacterModal
        isOpen={true}
        onClose={() => {}}
        bundle={sameRoomBundle}
        allCharacters={[otherChar, char]}
        worlds={[w1]}
        branchTurns={sameRoomBundle.active_branch_turns}
        initialCharacterId={char.id}
        isMutatingLocked={false}
        onSubmit={async () => {}}
      />
    );
    expect(sameRoomHtml).toContain("Apply character&#x27;s default daily routine (3 stops)");
    expect(sameRoomHtml).toContain("starts paused in current scene");
    expect(sameRoomHtml).not.toContain("Secret Vault");
    expect(sameRoomHtml).not.toContain("Secret Ledger");
    expect(sameRoomHtml).not.toContain("Sanctum Meet");

    // Off-screen join (active_location OFFICE outside visibleLocations [HUB, CAFE] so defaultLocationId falls back to HUB, isSameRoom=false)
    // Even with defaultAssignMovementPlan=true, applyDefaultRoutine wins and ScheduleEditor stays suppressed
    const offScreenBundle = makeBundle(OFFICE, [HUB, CAFE]);
    const offScreenHtml = renderToStaticMarkup(
      <AddCampaignCharacterModal
        isOpen={true}
        onClose={() => {}}
        bundle={offScreenBundle}
        allCharacters={[otherChar, char]}
        worlds={[w1]}
        branchTurns={offScreenBundle.active_branch_turns}
        initialCharacterId={char.id}
        defaultCustomizeOpen={true}
        defaultAssignMovementPlan={true}
        isMutatingLocked={false}
        onSubmit={async () => {}}
      />
    );
    expect(offScreenHtml).toContain("Apply character&#x27;s default daily routine (3 stops)");
    expect(offScreenHtml).not.toContain("starts paused in current scene");
    expect(offScreenHtml).toContain("Assign off-screen movement plan");
    expect(offScreenHtml).not.toContain("Configure at least one valid destination");
    expect(offScreenHtml).not.toContain("Secret Vault");
    expect(offScreenHtml).not.toContain("Secret Ledger");
    expect(offScreenHtml).not.toContain("Sanctum Meet");
  });

  it("renders MapLocationPickerModal trigger in CharacterDefaultRoutineSection when editable and grouped <optgroup>s in Base/Step 3 selects", () => {
    const contDistrict = {
      id: "cont_dist",
      world_id: "w1",
      name: "Lower Ward",
      description: "",
      environmental_tags: [],
      depth: 2 as const,
      parent_container_id: null,
    };
    const contInn = {
      id: "cont_inn",
      world_id: "w1",
      name: "Rusty Anchor",
      description: "",
      environmental_tags: [],
      depth: 1 as const,
      parent_container_id: "cont_dist",
    };
    const groupedWorld: WorldRecord = {
      ...makeWorld(),
      containers: [contDistrict, contInn],
      locations: [
        { ...HUB, container_id: "cont_dist" },
        { ...CAFE, container_id: "cont_inn" },
        { ...OFFICE, container_id: null },
      ],
    };

    // Editable CharacterDefaultRoutineSection wires onPickLocation (schedule-dest-btn) & safe removed fallback
    const editableRoutineHtml = renderToStaticMarkup(
      <CharacterDefaultRoutineSection
        characterId="char_1"
        characterName="Elena"
        linkedWorld={groupedWorld}
        defaultRoutine={{
          routine_entries: [
            { target_time: "08:00", location_id: CAFE.id, label: null, days_of_week: null },
            { target_time: "12:00", location_id: "removed_loc_uuid", label: null, days_of_week: null },
          ],
          unit_speed_modifier: 1,
          known_secret_links: [],
          bypass_blocked_links: [],
        }}
        onChange={() => {}}
      />
    );
    expect(editableRoutineHtml).toContain("schedule-dest-btn");
    expect(editableRoutineHtml).toContain("Unknown / Removed Location");
    expect(editableRoutineHtml).not.toContain("removed_loc_uuid");
    expect(editableRoutineHtml).toContain('title="Clear all routine stops"');

    // readOnly CharacterDefaultRoutineSection keeps fallback <select> disabled without map picker button
    const readOnlyRoutineHtml = renderToStaticMarkup(
      <CharacterDefaultRoutineSection
        characterId="char_1"
        characterName="Elena"
        linkedWorld={groupedWorld}
        readOnly
        defaultRoutine={{
          routine_entries: [
            { target_time: "08:00", location_id: CAFE.id, label: null, days_of_week: null },
          ],
          unit_speed_modifier: 1,
          known_secret_links: [],
          bypass_blocked_links: [],
        }}
        onChange={() => {}}
      />
    );
    expect(readOnlyRoutineHtml).not.toContain("schedule-dest-btn");
    expect(readOnlyRoutineHtml).toContain('<optgroup label="Lower Ward › Rusty Anchor">');

    // CharacterBaseTab Default Starting Location uses container <optgroup>s + preserves " (Start)" for world-bundled
    const baseTabHtml = renderToStaticMarkup(
      <CharacterBaseTab
        characterId="char_1"
        worlds={[groupedWorld]}
        data={{
          name: "Elena",
          character_scope: "world_bundled",
          world_id: groupedWorld.id,
          default_starting_location_id: CAFE.id,
          tagline: "Scout",
        }}
      />
    );
    expect(baseTabHtml).toContain('<optgroup label="Lower Ward">');
    expect(baseTabHtml).toContain('<optgroup label="Lower Ward › Rusty Anchor">');
    expect(baseTabHtml).toContain('<optgroup label="Top-Level / Standalone">');
    expect(baseTabHtml).toContain("Station Hub (Start)");

    // Non-world-bundled CharacterBaseTab uses container <optgroup>s for charStartLocations without " (Start)"
    const libraryBaseHtml = renderToStaticMarkup(
      <CharacterBaseTab
        characterId="char_lib"
        worlds={[groupedWorld]}
        data={{
          name: "Libra",
          character_scope: "library",
          world_id: groupedWorld.id,
          default_starting_location_id: CAFE.id,
          tagline: "Scout",
        }}
      />
    );
    expect(libraryBaseHtml).toContain('<optgroup label="Lower Ward › Rusty Anchor">');
    expect(libraryBaseHtml).toContain("Corner Cafe");
    expect(libraryBaseHtml).not.toContain("Corner Cafe (Start)");
    expect(libraryBaseHtml).not.toContain("Station Hub (Start)");

    // Step 3 NewCampaignSoloRow renders grouped <optgroup>s in fallback RoutineStopsEditor
    const step3SoloHtml = renderToStaticMarkup(
      <NewCampaignSoloRow
        character={makeCharacter()}
        selectedWorld={groupedWorld}
        edges={EDGES}
        charLocationMap={{ char_default_routine: CAFE.id }}
        soloRoutine={{
          routine_entries: [{ target_time: "09:00", location_id: CAFE.id, label: null }],
          unit_speed_modifier: 1,
        }}
        isRoutineOpen={true}
        isImportActive={false}
        suggestingKey={null}
        startLocId={HUB.id}
        charStartingLocs={[CAFE]}
        availableSpawnLocations={[HUB, CAFE]}
        nonSecretReachableLocations={groupedWorld.locations}
        canConfigureStartingRoutines={true}
        isSubmitting={false}
        step3CopySources={[]}
        onSetCharLocationMap={() => {}}
        onSetCharRoutines={() => {}}
        onSetRoutineSpeedDrafts={() => {}}
        onSetOpenRoutineKey={() => {}}
        onSetActiveImportKey={() => {}}
        onClearSuggestUiKey={() => {}}
        onRunRoutineSuggest={() => {}}
      />
    );
    expect(step3SoloHtml).toContain('<optgroup label="Lower Ward › Rusty Anchor">');
  });
});
