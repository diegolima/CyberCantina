import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import scheduleEditorSource from "../party/ScheduleEditor.tsx?raw";
import spatialTopologyViewSource from "../SpatialTopologyView.tsx?raw";
import scheduleTabSource from "../world/codexCharacter/CampaignCharacterScheduleTab.tsx?raw";
import mapAndBaseTabsSource from "../world/inspector/WorldInspectorBaseAndMapTabs.tsx?raw";
import worldCodexTabSource from "../world/WorldCodexTab.tsx?raw";
import worldInspectorModalSource from "../world/WorldInspectorModal.tsx?raw";
import useWorldInspectorStateSource from "../world/inspector/useWorldInspectorState.ts?raw";
import { resolveWorldInspectorEscapeHandler } from "../world/inspector/useWorldInspectorState";
import { WorldCodexTab } from "../world/WorldCodexTab";
import { WorldInspectorFooter } from "../world/inspector/WorldInspectorChrome";
import {
  createWorldSheetDirtyRegistryStore,
  type WorldSheetSaveResult,
} from "../world/inspector/worldSheetDirtyRegistry";
import { saveWorldInspectorChanges } from "../world/inspector/worldInspectorActions";
import type { WorldRecord } from "../../types";

const BASE_WORLD: WorldRecord = {
  id: "world_test_1",
  name: "Test World",
  created_at: "2026-12-06T00:00:00Z",
  global_rules: {
    genre: "Slice of Life",
    tone: "Grounded",
    setting_overview: "Modern academy.",
    tech_or_magic_rules: "Everyday realism.",
    starting_timestamp: "2026-12-07 08:30",
    describe_on_first_visit: true,
    auto_spawn_props_on_search_crit: false,
    auto_extract_party_routines: false,
  },
  containers: [],
  locations: [],
  edges: [],
  lore_nodes: [],
};

function makeSaveParams(
  overrides: Partial<Parameters<typeof saveWorldInspectorChanges>[0]> = {}
): Parameters<typeof saveWorldInspectorChanges>[0] {
  return {
    closeAfter: false,
    mode: "campaign",
    isCampaignMode: true,
    world: BASE_WORLD,
    activeWorldId: BASE_WORLD.id,
    activeTab: "codex",
    name: BASE_WORLD.name,
    globalRules: BASE_WORLD.global_rules,
    containers: [],
    locations: [],
    edges: [],
    loreNodes: [],
    pendingWorldLoreTagDrafts: {},
    unsupportedFields: {},
    stagedUnsupportedDeletes: new Set(),
    campaignUnlockLore: false,
    dirtyRegistry: createWorldSheetDirtyRegistryStore(),
    isDirty: false,
    campaignDescribeFirstVisit: true,
    campaignAutoSpawnOnSearchCrit: false,
    campaignAutoExtractPartyRoutines: false,
    focusNonceRef: { current: 0 },
    onSaveCampaignWorldSettings: vi.fn(),
    onSaveCampaignWorldLore: vi.fn(),
    onSaved: vi.fn(),
    setActiveTab: vi.fn(),
    setCodexFocusRequest: vi.fn(),
    setError: vi.fn(),
    setSaving: vi.fn(),
    setCampaignWorldLoreDirty: vi.fn(),
    setPendingWorldLoreTagDrafts: vi.fn(),
    setIsDirty: vi.fn(),
    setJustSaved: vi.fn(),
    setLoreNodes: vi.fn(),
    setContainers: vi.fn(),
    setLocations: vi.fn(),
    setStagedUnsupportedDeletes: vi.fn(),
    syncStateFromSavedWorld: vi.fn(),
    ...overrides,
  };
}

describe("WorldInspectorModal campaign sub-editor saves", () => {
  it("saves dirty codex character schedule on Save Changes and Save & Close without redundant settings PATCH", async () => {
    for (const closeAfter of [false, true]) {
      const scheduleSave = vi
        .fn<() => Promise<WorldSheetSaveResult>>()
        .mockResolvedValue({ ok: true });
      const dirtyRegistry = createWorldSheetDirtyRegistryStore();
      dirtyRegistry.register("codex-schedule", {
        tab: "codex",
        priority: 10,
        label: "Character Schedule",
        missingHandlerError:
          "Unable to save character schedule right now. Return to the character's Schedule tab and click Save Schedule.",
        saveErrorFallback: "Fix the highlighted character schedule issue before saving.",
        isDirty: true,
        getSaveHandler: () => scheduleSave,
      });
      const onSaveCampaignWorldSettings = vi.fn();
      const setJustSaved = vi.fn();
      const onSaved = vi.fn();

      const params = makeSaveParams({
        closeAfter,
        dirtyRegistry,
        isDirty: false,
        onSaveCampaignWorldSettings,
        setJustSaved,
        onSaved,
      });

      const ok = await saveWorldInspectorChanges(params);
      expect(ok).toBe(true);
      expect(scheduleSave).toHaveBeenCalledTimes(1);
      expect(onSaveCampaignWorldSettings).not.toHaveBeenCalled();
      expect(dirtyRegistry.isDirty("codex-schedule")).toBe(false);
      expect(setJustSaved).toHaveBeenCalledWith(true);
      expect(onSaved).toHaveBeenCalledWith(BASE_WORLD, closeAfter);
    }
  });

  it("blocks Save & Close, switches to codex, and surfaces exact schedule error when schedule save fails", async () => {
    const errorText = "Every Routine stop must have a valid HH:MM time.";
    const scheduleSave = vi
      .fn<() => Promise<WorldSheetSaveResult>>()
      .mockResolvedValue({ ok: false, error: errorText });
    const dirtyRegistry = createWorldSheetDirtyRegistryStore();
    dirtyRegistry.register("codex-schedule", {
      tab: "codex",
      priority: 10,
      label: "Character Schedule",
      missingHandlerError:
        "Unable to save character schedule right now. Return to the character's Schedule tab and click Save Schedule.",
      saveErrorFallback: "Fix the highlighted character schedule issue before saving.",
      isDirty: true,
      getSaveHandler: () => scheduleSave,
    });
    const setActiveTab = vi.fn();
    const setError = vi.fn();
    const onSaved = vi.fn();

    const params = makeSaveParams({
      closeAfter: true,
      activeTab: "base",
      dirtyRegistry,
      setActiveTab,
      setError,
      onSaved,
    });

    const ok = await saveWorldInspectorChanges(params);
    expect(ok).toBe(false);
    expect(setActiveTab).toHaveBeenCalledWith("codex");
    expect(setError).toHaveBeenCalledWith(errorText);
    expect(dirtyRegistry.isDirty("codex-schedule")).toBe(true);
    expect(onSaved).not.toHaveBeenCalled();
  });

  it("fails safely when codex-schedule is dirty in registry but no save handler is mounted", async () => {
    const dirtyRegistry = createWorldSheetDirtyRegistryStore();
    dirtyRegistry.register("codex-schedule", {
      tab: "codex",
      priority: 10,
      label: "Character Schedule",
      missingHandlerError:
        "Unable to save character schedule right now. Return to the character's Schedule tab and click Save Schedule.",
      saveErrorFallback: "Fix the highlighted character schedule issue before saving.",
      isDirty: true,
      getSaveHandler: () => null,
    });
    const setActiveTab = vi.fn();
    const setError = vi.fn();
    const onSaved = vi.fn();

    const params = makeSaveParams({
      closeAfter: true,
      dirtyRegistry,
      setActiveTab,
      setError,
      onSaved,
    });

    const ok = await saveWorldInspectorChanges(params);
    expect(ok).toBe(false);
    expect(setActiveTab).toHaveBeenCalledWith("codex");
    expect(setError).toHaveBeenCalledWith(
      "Unable to save character schedule right now. Return to the character's Schedule tab and click Save Schedule."
    );
    expect(dirtyRegistry.isDirty("codex-schedule")).toBe(true);
    expect(onSaved).not.toHaveBeenCalled();
  });

  it("saves dirty campaign map via registered campaign-map handler and blocks close on failure", async () => {
    const mapSaveOk = vi
      .fn<() => Promise<WorldSheetSaveResult>>()
      .mockResolvedValue({ ok: true });
    const okRegistry = createWorldSheetDirtyRegistryStore();
    okRegistry.register("campaign-map", {
      tab: "map",
      priority: 20,
      label: "Map",
      missingHandlerError:
        "Unable to save map changes right now. Switch to the Map tab and click Save Map.",
      saveErrorFallback:
        "Unable to save map changes. Review the error banner on the Map tab.",
      isDirty: true,
      getSaveHandler: () => mapSaveOk,
    });
    const onSavedOk = vi.fn();

    const okResult = await saveWorldInspectorChanges(
      makeSaveParams({
        closeAfter: true,
        dirtyRegistry: okRegistry,
        onSaved: onSavedOk,
      })
    );
    expect(okResult).toBe(true);
    expect(mapSaveOk).toHaveBeenCalledTimes(1);
    expect(okRegistry.isDirty("campaign-map")).toBe(false);
    expect(onSavedOk).toHaveBeenCalledWith(BASE_WORLD, true);

    const mapSaveFail = vi
      .fn<() => Promise<WorldSheetSaveResult>>()
      .mockResolvedValue({ ok: false });
    const failRegistry = createWorldSheetDirtyRegistryStore();
    failRegistry.register("campaign-map", {
      tab: "map",
      priority: 20,
      label: "Map",
      missingHandlerError:
        "Unable to save map changes right now. Switch to the Map tab and click Save Map.",
      saveErrorFallback:
        "Unable to save map changes. Review the error banner on the Map tab.",
      isDirty: true,
      getSaveHandler: () => mapSaveFail,
    });
    const setActiveTab = vi.fn();
    const setError = vi.fn();
    const onSavedFail = vi.fn();

    const failResult = await saveWorldInspectorChanges(
      makeSaveParams({
        closeAfter: true,
        activeTab: "codex",
        dirtyRegistry: failRegistry,
        setActiveTab,
        setError,
        onSaved: onSavedFail,
      })
    );
    expect(failResult).toBe(false);
    expect(setActiveTab).toHaveBeenCalledWith("map");
    expect(setError).toHaveBeenCalledWith(
      "Unable to save map changes. Review the error banner on the Map tab."
    );
    expect(failRegistry.isDirty("campaign-map")).toBe(true);
    expect(onSavedFail).not.toHaveBeenCalled();
  });

  it("runs schedule save before map save, campaign world settings, and lore when all are dirty", async () => {
    const callOrder: string[] = [];
    const failRegistry = createWorldSheetDirtyRegistryStore();
    failRegistry.register("codex-schedule", {
      tab: "codex",
      priority: 10,
      label: "Schedule",
      missingHandlerError: "missing schedule",
      saveErrorFallback: "schedule failed",
      isDirty: true,
      getSaveHandler: () => async () => {
        callOrder.push("schedule");
        return { ok: false, error: "Invalid schedule" };
      },
    });
    failRegistry.register("campaign-map", {
      tab: "map",
      priority: 20,
      label: "Map",
      missingHandlerError: "missing map",
      saveErrorFallback: "map failed",
      isDirty: true,
      getSaveHandler: () => async () => {
        callOrder.push("map");
        return { ok: true };
      },
    });
    const settingsSaveFail = vi.fn().mockImplementation(async () => {
      callOrder.push("settings");
    });

    const blocked = await saveWorldInspectorChanges(
      makeSaveParams({
        dirtyRegistry: failRegistry,
        isDirty: true,
        onSaveCampaignWorldSettings: settingsSaveFail,
      })
    );
    expect(blocked).toBe(false);
    expect(callOrder).toEqual(["schedule"]);
    expect(settingsSaveFail).not.toHaveBeenCalled();

    callOrder.length = 0;
    const passRegistry = createWorldSheetDirtyRegistryStore();
    passRegistry.register("campaign-map", {
      tab: "map",
      priority: 20,
      label: "Map",
      missingHandlerError: "missing map",
      saveErrorFallback: "map failed",
      isDirty: true,
      getSaveHandler: () => async () => {
        callOrder.push("map");
        return { ok: true };
      },
    });
    passRegistry.register("codex-schedule", {
      tab: "codex",
      priority: 10,
      label: "Schedule",
      missingHandlerError: "missing schedule",
      saveErrorFallback: "schedule failed",
      isDirty: true,
      getSaveHandler: () => async () => {
        callOrder.push("schedule");
        return { ok: true };
      },
    });
    passRegistry.register("campaign-world-lore", {
      tab: "codex",
      priority: 30,
      label: "World Codex Lore",
      missingHandlerError: "missing lore",
      saveErrorFallback: "lore failed",
      isDirty: true,
      getSaveHandler: () => async () => ({ ok: true }),
    });
    const settingsSaveOk = vi.fn().mockImplementation(async () => {
      callOrder.push("settings");
    });
    const loreSaveOk = vi.fn().mockImplementation(async () => {
      callOrder.push("lore");
    });
    const setCampaignWorldLoreDirty = vi.fn();
    const setPendingWorldLoreTagDrafts = vi.fn();

    const succeeded = await saveWorldInspectorChanges(
      makeSaveParams({
        dirtyRegistry: passRegistry,
        campaignUnlockLore: true,
        isDirty: true,
        onSaveCampaignWorldSettings: settingsSaveOk,
        onSaveCampaignWorldLore: loreSaveOk,
        setCampaignWorldLoreDirty,
        setPendingWorldLoreTagDrafts,
      })
    );
    expect(succeeded).toBe(true);
    expect(callOrder).toEqual(["schedule", "map", "settings", "lore"]);
    expect(passRegistry.hasAnyDirty()).toBe(false);
    expect(setCampaignWorldLoreDirty).toHaveBeenCalledWith(false);
    expect(setPendingWorldLoreTagDrafts).toHaveBeenCalledWith({});
  });

  it("aborts invalid campaign-world-lore pre-validation and missing map handler pre-flight before running savers", async () => {
    const loreReg = createWorldSheetDirtyRegistryStore();
    const schedFn = vi.fn<() => Promise<WorldSheetSaveResult>>().mockResolvedValue({ ok: true });
    const mapFn = vi.fn<() => Promise<WorldSheetSaveResult>>().mockResolvedValue({ ok: true });
    loreReg.register("codex-schedule", {
      tab: "codex",
      priority: 10,
      label: "Schedule",
      missingHandlerError: "missing sched",
      saveErrorFallback: "sched fail",
      isDirty: true,
      getSaveHandler: () => schedFn,
    });
    loreReg.register("campaign-map", {
      tab: "map",
      priority: 20,
      label: "Map",
      missingHandlerError: "missing map",
      saveErrorFallback: "map fail",
      isDirty: true,
      getSaveHandler: () => mapFn,
    });
    loreReg.register("campaign-world-lore", {
      tab: "codex",
      priority: 30,
      label: "Lore",
      missingHandlerError: "missing lore",
      saveErrorFallback: "lore fail",
      isDirty: true,
      getSaveHandler: () => async () => ({ ok: true }),
    });
    const setActiveTab = vi.fn();
    const setError = vi.fn();
    const badOk = await saveWorldInspectorChanges(
      makeSaveParams({
        dirtyRegistry: loreReg,
        campaignUnlockLore: true,
        activeTab: "map",
        loreNodes: [
          {
            id: "lore_invalid",
            world_id: BASE_WORLD.id,
            title: "",
            category: "history",
            content: "Body",
            entity_tags: [],
          },
        ],
        setActiveTab,
        setError,
      })
    );
    expect(badOk).toBe(false);
    expect(setActiveTab).toHaveBeenCalledWith("codex");
    expect(setError).toHaveBeenCalledWith(expect.stringContaining("requires a title"));
    expect(schedFn).not.toHaveBeenCalled();
    expect(mapFn).not.toHaveBeenCalled();
    expect(loreReg.isDirty("codex-schedule")).toBe(true);
    expect(loreReg.isDirty("campaign-map")).toBe(true);
    expect(loreReg.isDirty("campaign-world-lore")).toBe(true);

    // Trap 4 end-to-end: missing map handler aborts pre-flight BEFORE invoking codex-schedule saver.
    const trap4Reg = createWorldSheetDirtyRegistryStore();
    trap4Reg.register("codex-schedule", {
      tab: "codex",
      priority: 10,
      label: "Schedule",
      missingHandlerError: "missing sched",
      saveErrorFallback: "sched fail",
      isDirty: true,
      getSaveHandler: () => schedFn,
    });
    trap4Reg.register("campaign-map", {
      tab: "map",
      priority: 20,
      label: "Map",
      missingHandlerError: "Unable to save map changes right now. Switch to the Map tab and click Save Map.",
      saveErrorFallback: "map fail",
      isDirty: true,
      getSaveHandler: () => null,
    });
    const trap4Tab = vi.fn();
    const trap4Err = vi.fn();
    const trap4Ok = await saveWorldInspectorChanges(
      makeSaveParams({
        dirtyRegistry: trap4Reg,
        setActiveTab: trap4Tab,
        setError: trap4Err,
      })
    );
    expect(trap4Ok).toBe(false);
    expect(trap4Tab).toHaveBeenCalledWith("map");
    expect(trap4Err).toHaveBeenCalledWith(
      "Unable to save map changes right now. Switch to the Map tab and click Save Map."
    );
    expect(schedFn).not.toHaveBeenCalled();
    expect(trap4Reg.isDirty("codex-schedule")).toBe(true);
    expect(trap4Reg.isDirty("campaign-map")).toBe(true);
  });

  it("renders Save Changes footer on mobile codex when sub-editor is dirty and hides when clean", () => {
    const dirtyHtml = renderToStaticMarkup(
      <WorldInspectorFooter
        mode="campaign"
        isCampaignMode={true}
        isDirty={false}
        effectiveIsDirty={true}
        hasSubEditorDirty={true}
        justSaved={false}
        saving={false}
        exportingWorld={false}
        locationsCount={2}
        mapHasBlockingErrors={false}
        isMutatingLocked={false}
        activeTab="codex"
        onRequestClose={vi.fn()}
        onOpenExport={vi.fn()}
        onSave={vi.fn().mockResolvedValue(true)}
      />
    );
    expect(dirtyHtml).toContain("Save Changes");
    expect(dirtyHtml).not.toContain("modal-footer--hide-mobile-readonly");
    expect(dirtyHtml).toContain("Unsaved campaign changes ready to save.");

    const cleanHtml = renderToStaticMarkup(
      <WorldInspectorFooter
        mode="campaign"
        isCampaignMode={true}
        isDirty={false}
        effectiveIsDirty={false}
        hasSubEditorDirty={false}
        justSaved={false}
        saving={false}
        exportingWorld={false}
        locationsCount={2}
        mapHasBlockingErrors={false}
        isMutatingLocked={false}
        activeTab="codex"
        onRequestClose={vi.fn()}
        onOpenExport={vi.fn()}
        onSave={vi.fn().mockResolvedValue(true)}
      />
    );
    expect(cleanHtml).toContain("modal-footer--hide-mobile-readonly");
    expect(cleanHtml).not.toContain("Save Changes");
  });

  it("wires WorldSheetDirtyProvider, context-free save handles, and NavigationGuardModal", () => {
    expect(worldInspectorModalSource).toContain("<WorldSheetDirtyProvider store={s.dirtyRegistry}>");
    expect(worldInspectorModalSource).toContain("hasSubEditorDirty={s.dirtySnapshot.hasAnyDirty}");
    expect(worldInspectorModalSource).toMatch(/scheduleContext=\{\s*s\.isCampaignMode\s*\?\s*\{/);
    expect(scheduleTabSource).toContain('id: "codex-schedule"');
    expect(scheduleTabSource).toContain("saveHandleRef={scheduleSaveRef}");
    expect(mapAndBaseTabsSource).toContain('id: "campaign-map"');
    expect(mapAndBaseTabsSource).toContain("saveHandleRef={isCampaignMode ? mapSaveRef : undefined}");
    expect(worldCodexTabSource).toContain("<NavigationGuardModal");
    expect(worldCodexTabSource).toContain('id: "codex-item-leave-guard"');
    expect(worldCodexTabSource).toContain("priority: 25");
    expect(worldCodexTabSource).not.toContain("s.setGlobalQuery(");
    expect(worldCodexTabSource).not.toContain("s.setActiveSection(");
    expect(scheduleEditorSource).toContain("saveHandleRef?: React.MutableRefObject");
    expect(scheduleEditorSource).toContain("if (saveHandleRef.current === runner)");
    expect(scheduleEditorSource).not.toMatch(/WorldSheetDirtyContext|worldSheetDirtyRegistry/);
    expect(spatialTopologyViewSource).toContain("saveHandleRef?: React.MutableRefObject");
    expect(spatialTopologyViewSource).toContain("if (saveHandleRef.current === runner)");
    expect(spatialTopologyViewSource).not.toMatch(/WorldSheetDirtyContext|worldSheetDirtyRegistry/);
  });

  it("renders WorldCodexTab safely via Node SSR without an enclosing dirty provider", () => {
    const html = renderToStaticMarkup(
      <WorldCodexTab
        worldId={BASE_WORLD.id}
        isActive={true}
        isCampaignMode={true}
        loreNodes={[]}
        pendingWorldLoreTagDrafts={{}}
        containers={[]}
        locations={[]}
        onUpdateLoreNodes={vi.fn()}
        onUpdatePendingTagDrafts={vi.fn()}
        onMarkDirty={vi.fn()}
        onOpenOnMap={vi.fn()}
      />
    );
    expect(html).toContain("World Codex (0)");
  });

  it("routes Escape to handleReturnToCodex when world-sheet-map-return is active on map tab", () => {
    const returnToCodex = vi.fn();
    const requestClose = vi.fn();

    const onMapWithReturn = resolveWorldInspectorEscapeHandler({
      activeTab: "map",
      hasMapReturnContext: true,
      onReturnToCodex: returnToCodex,
      onRequestClose: requestClose,
    });
    onMapWithReturn();
    expect(returnToCodex).toHaveBeenCalledTimes(1);
    expect(requestClose).not.toHaveBeenCalled();

    const onMapWithoutReturn = resolveWorldInspectorEscapeHandler({
      activeTab: "map",
      hasMapReturnContext: false,
      onReturnToCodex: returnToCodex,
      onRequestClose: requestClose,
    });
    onMapWithoutReturn();
    expect(requestClose).toHaveBeenCalledTimes(1);

    const onCodexWithReturn = resolveWorldInspectorEscapeHandler({
      activeTab: "codex",
      hasMapReturnContext: true,
      onReturnToCodex: returnToCodex,
      onRequestClose: requestClose,
    });
    onCodexWithReturn();
    expect(requestClose).toHaveBeenCalledTimes(2);

    expect(useWorldInspectorStateSource).toContain("resolveWorldInspectorEscapeHandler({");
  });
});
