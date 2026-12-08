import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import scheduleEditorSource from "../party/ScheduleEditor.tsx?raw";
import spatialTopologyViewSource from "../SpatialTopologyView.tsx?raw";
import scheduleTabSource from "../world/codexCharacter/CampaignCharacterScheduleTab.tsx?raw";
import worldInspectorModalSource from "../world/WorldInspectorModal.tsx?raw";
import useWorldInspectorStateSource from "../world/inspector/useWorldInspectorState.ts?raw";
import { resolveWorldInspectorEscapeHandler } from "../world/inspector/useWorldInspectorState";
import { WorldInspectorFooter } from "../world/inspector/WorldInspectorChrome";
import { saveWorldInspectorChanges } from "../world/inspector/worldInspectorActions";
import type { ScheduleSaveResult } from "../party/ScheduleEditor";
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
    campaignWorldLoreDirty: false,
    campaignMapDirty: false,
    codexScheduleDirty: false,
    isDirty: false,
    codexScheduleSaveRef: { current: null },
    campaignMapSaveRef: { current: null },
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
    setCampaignMapDirty: vi.fn(),
    setCodexScheduleDirty: vi.fn(),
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
      const scheduleSave = vi.fn<() => Promise<ScheduleSaveResult>>().mockResolvedValue({ ok: true });
      const onSaveCampaignWorldSettings = vi.fn();
      const setCodexScheduleDirty = vi.fn();
      const setJustSaved = vi.fn();
      const onSaved = vi.fn();

      const params = makeSaveParams({
        closeAfter,
        codexScheduleDirty: true,
        isDirty: false,
        codexScheduleSaveRef: { current: scheduleSave },
        onSaveCampaignWorldSettings,
        setCodexScheduleDirty,
        setJustSaved,
        onSaved,
      });

      const ok = await saveWorldInspectorChanges(params);
      expect(ok).toBe(true);
      expect(scheduleSave).toHaveBeenCalledTimes(1);
      expect(onSaveCampaignWorldSettings).not.toHaveBeenCalled();
      expect(setCodexScheduleDirty).toHaveBeenCalledWith(false);
      expect(setJustSaved).toHaveBeenCalledWith(true);
      expect(onSaved).toHaveBeenCalledWith(BASE_WORLD, closeAfter);
    }
  });

  it("blocks Save & Close, switches to codex, and surfaces exact schedule error when schedule save fails", async () => {
    const errorText = "Every Routine stop must have a valid HH:MM time.";
    const scheduleSave = vi
      .fn<() => Promise<ScheduleSaveResult>>()
      .mockResolvedValue({ ok: false, error: errorText });
    const setActiveTab = vi.fn();
    const setError = vi.fn();
    const setCodexScheduleDirty = vi.fn();
    const onSaved = vi.fn();

    const params = makeSaveParams({
      closeAfter: true,
      activeTab: "base",
      codexScheduleDirty: true,
      codexScheduleSaveRef: { current: scheduleSave },
      setActiveTab,
      setError,
      setCodexScheduleDirty,
      onSaved,
    });

    const ok = await saveWorldInspectorChanges(params);
    expect(ok).toBe(false);
    expect(setActiveTab).toHaveBeenCalledWith("codex");
    expect(setError).toHaveBeenCalledWith(errorText);
    expect(setCodexScheduleDirty).not.toHaveBeenCalled();
    expect(onSaved).not.toHaveBeenCalled();
  });

  it("fails safely when codexScheduleDirty is true but no scheduleSaveRef handler is mounted", async () => {
    const setActiveTab = vi.fn();
    const setError = vi.fn();
    const onSaved = vi.fn();

    const params = makeSaveParams({
      closeAfter: true,
      codexScheduleDirty: true,
      codexScheduleSaveRef: { current: null },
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
    expect(onSaved).not.toHaveBeenCalled();
  });

  it("saves dirty campaign map via campaignMapSaveRef and blocks close on failure", async () => {
    const mapSaveOk = vi.fn<() => Promise<boolean>>().mockResolvedValue(true);
    const setCampaignMapDirty = vi.fn();
    const onSavedOk = vi.fn();

    const okResult = await saveWorldInspectorChanges(
      makeSaveParams({
        closeAfter: true,
        campaignMapDirty: true,
        campaignMapSaveRef: { current: mapSaveOk },
        setCampaignMapDirty,
        onSaved: onSavedOk,
      })
    );
    expect(okResult).toBe(true);
    expect(mapSaveOk).toHaveBeenCalledTimes(1);
    expect(setCampaignMapDirty).toHaveBeenCalledWith(false);
    expect(onSavedOk).toHaveBeenCalledWith(BASE_WORLD, true);

    const mapSaveFail = vi.fn<() => Promise<boolean>>().mockResolvedValue(false);
    const setActiveTab = vi.fn();
    const setError = vi.fn();
    const setCampaignMapDirtyFail = vi.fn();
    const onSavedFail = vi.fn();

    const failResult = await saveWorldInspectorChanges(
      makeSaveParams({
        closeAfter: true,
        activeTab: "codex",
        campaignMapDirty: true,
        campaignMapSaveRef: { current: mapSaveFail },
        setActiveTab,
        setError,
        setCampaignMapDirty: setCampaignMapDirtyFail,
        onSaved: onSavedFail,
      })
    );
    expect(failResult).toBe(false);
    expect(setActiveTab).toHaveBeenCalledWith("map");
    expect(setError).toHaveBeenCalledWith(
      "Unable to save map changes. Review the error banner on the Map tab."
    );
    expect(setCampaignMapDirtyFail).not.toHaveBeenCalled();
    expect(onSavedFail).not.toHaveBeenCalled();
  });

  it("runs schedule save before campaign world settings when both are dirty", async () => {
    const callOrder: string[] = [];
    const failingScheduleSave = vi.fn<() => Promise<ScheduleSaveResult>>().mockImplementation(async () => {
      callOrder.push("schedule");
      return { ok: false, error: "Invalid schedule" };
    });
    const settingsSaveFail = vi.fn().mockImplementation(async () => {
      callOrder.push("settings");
    });

    const blocked = await saveWorldInspectorChanges(
      makeSaveParams({
        codexScheduleDirty: true,
        isDirty: true,
        codexScheduleSaveRef: { current: failingScheduleSave },
        onSaveCampaignWorldSettings: settingsSaveFail,
      })
    );
    expect(blocked).toBe(false);
    expect(callOrder).toEqual(["schedule"]);
    expect(settingsSaveFail).not.toHaveBeenCalled();

    callOrder.length = 0;
    const passingScheduleSave = vi.fn<() => Promise<ScheduleSaveResult>>().mockImplementation(async () => {
      callOrder.push("schedule");
      return { ok: true };
    });
    const settingsSaveOk = vi.fn().mockImplementation(async () => {
      callOrder.push("settings");
    });

    const succeeded = await saveWorldInspectorChanges(
      makeSaveParams({
        codexScheduleDirty: true,
        isDirty: true,
        codexScheduleSaveRef: { current: passingScheduleSave },
        onSaveCampaignWorldSettings: settingsSaveOk,
      })
    );
    expect(succeeded).toBe(true);
    expect(callOrder).toEqual(["schedule", "settings"]);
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

  it("wires imperative save handles from WorldInspectorModal to ScheduleEditor and SpatialTopologyView", () => {
    expect(worldInspectorModalSource).toContain("campaignMapSaveRef={s.campaignMapSaveRef}");
    expect(worldInspectorModalSource).toContain("scheduleSaveRef: s.codexScheduleSaveRef");
    expect(scheduleTabSource).toContain("saveHandleRef={scheduleContext?.scheduleSaveRef}");
    expect(scheduleEditorSource).toContain("saveHandleRef?: React.MutableRefObject");
    expect(scheduleEditorSource).toContain("if (saveHandleRef.current === runner)");
    expect(spatialTopologyViewSource).toContain("saveHandleRef?: React.MutableRefObject");
    expect(spatialTopologyViewSource).toContain("if (saveHandleRef.current === runner)");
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
