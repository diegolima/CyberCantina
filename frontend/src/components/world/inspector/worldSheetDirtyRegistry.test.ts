import { describe, expect, it, vi } from "vitest";
import {
  CLEAN_DIRTY_SNAPSHOT,
  createWorldSheetDirtyRegistryStore,
} from "./worldSheetDirtyRegistry";

describe("createWorldSheetDirtyRegistryStore", () => {
  it("memoizes getSnapshot when dirty state has not changed", () => {
    const store = createWorldSheetDirtyRegistryStore();
    const initial = store.getSnapshot();
    expect(initial).toBe(CLEAN_DIRTY_SNAPSHOT);

    const listener = vi.fn();
    const unsubscribeListener = store.subscribe(listener);

    const unregisterMap = store.register("campaign-map", {
      tab: "map",
      priority: 20,
      label: "Map",
      missingHandlerError: "missing map",
      saveErrorFallback: "map failed",
      isDirty: false,
      getSaveHandler: () => async () => ({ ok: true }),
    });

    // Clean registration keeps CLEAN_DIRTY_SNAPSHOT reference without notifying.
    expect(store.getSnapshot()).toBe(CLEAN_DIRTY_SNAPSHOT);
    expect(listener).not.toHaveBeenCalled();

    store.setDirty("campaign-map", true);
    const dirtySnap1 = store.getSnapshot();
    expect(dirtySnap1.hasAnyDirty).toBe(true);
    expect(dirtySnap1.dirtyIds).toEqual(["campaign-map"]);
    expect(dirtySnap1.isDirty("campaign-map")).toBe(true);
    expect(listener).toHaveBeenCalledTimes(1);

    // Redundant setDirty(true) is a no-op and keeps exact snapshot reference.
    store.setDirty("campaign-map", true);
    expect(store.getSnapshot()).toBe(dirtySnap1);
    expect(listener).toHaveBeenCalledTimes(1);

    store.setDirty("campaign-map", false);
    expect(store.getSnapshot()).toBe(CLEAN_DIRTY_SNAPSHOT);
    expect(listener).toHaveBeenCalledTimes(2);

    unregisterMap();
    unsubscribeListener();
  });

  it("token-guards unregister so stale cleanup cannot erase a newer registration", () => {
    const store = createWorldSheetDirtyRegistryStore();

    const unregisterOld = store.register("codex-schedule", {
      tab: "codex",
      priority: 10,
      label: "Old Schedule",
      missingHandlerError: "missing old",
      saveErrorFallback: "old failed",
      isDirty: false,
      getSaveHandler: () => async () => ({ ok: true }),
    });

    const unregisterNew = store.register("codex-schedule", {
      tab: "codex",
      priority: 10,
      label: "New Schedule",
      missingHandlerError: "missing new",
      saveErrorFallback: "new failed",
      isDirty: true,
      getSaveHandler: () => async () => ({ ok: true }),
    });

    // Simulate out-of-order cleanup from previous mount.
    unregisterOld();
    expect(store.isDirty("codex-schedule")).toBe(true);
    expect(store.getDirtyEntries().map((e) => e.label)).toEqual(["New Schedule"]);

    unregisterNew();
    expect(store.isDirty("codex-schedule")).toBe(false);
    expect(store.getSnapshot()).toBe(CLEAN_DIRTY_SNAPSHOT);
  });

  it("runs pre-flight missing-handler validation before invoking any saver", async () => {
    const store = createWorldSheetDirtyRegistryStore();
    const order: string[] = [];
    const onFocusTab = vi.fn();

    store.register("codex-schedule", {
      tab: "codex",
      priority: 10,
      label: "Schedule",
      missingHandlerError: "missing schedule handler",
      saveErrorFallback: "schedule failed",
      isDirty: true,
      getSaveHandler: () => async () => {
        order.push("codex-schedule");
        return { ok: true };
      },
    });
    store.register("campaign-map", {
      tab: "map",
      priority: 20,
      label: "Map",
      missingHandlerError: "missing map handler",
      saveErrorFallback: "map failed",
      isDirty: true,
      getSaveHandler: () => null,
    });

    const res = await store.saveAllDirty({ onFocusTab });
    expect(res).toEqual({ ok: false, error: "missing map handler" });
    expect(onFocusTab).toHaveBeenCalledWith("map");
    expect(order).toEqual([]);
    expect(store.isDirty("codex-schedule")).toBe(true);
    expect(store.isDirty("campaign-map")).toBe(true);
  });

  it("executes dirty savers by ascending priority, supports filters, and preserves dirty state on failure", async () => {
    const store = createWorldSheetDirtyRegistryStore();
    const order: string[] = [];
    const onFocusTab = vi.fn();
    let failMap = true;

    store.register("campaign-world-lore", {
      tab: "codex",
      priority: 30,
      label: "Lore",
      missingHandlerError: "missing lore",
      saveErrorFallback: "lore failed",
      isDirty: true,
      getSaveHandler: () => async () => {
        order.push("campaign-world-lore");
        return { ok: true };
      },
    });
    store.register("campaign-map", {
      tab: "map",
      priority: 20,
      label: "Map",
      missingHandlerError: "missing map",
      saveErrorFallback: "map failed fallback",
      isDirty: true,
      getSaveHandler: () => async () => {
        order.push("campaign-map");
        return failMap ? { ok: false } : { ok: true };
      },
    });
    store.register("codex-schedule", {
      tab: "codex",
      priority: 10,
      label: "Schedule",
      missingHandlerError: "missing schedule",
      saveErrorFallback: "schedule failed",
      isDirty: true,
      getSaveHandler: () => async () => {
        order.push("codex-schedule");
        return { ok: true };
      },
    });

    const firstAttempt = await store.saveAllDirty({
      onFocusTab,
      filter: (entry) => entry.id !== "campaign-world-lore",
    });

    expect(firstAttempt).toEqual({ ok: false, error: "map failed fallback" });
    expect(order).toEqual(["codex-schedule", "campaign-map"]);
    expect(onFocusTab).toHaveBeenCalledWith("map");
    expect(store.isDirty("codex-schedule")).toBe(false);
    expect(store.isDirty("campaign-map")).toBe(true);
    expect(store.isDirty("campaign-world-lore")).toBe(true);

    failMap = false;
    const secondAttempt = await store.saveAllDirty({
      onFocusTab,
      filter: (entry) => entry.id !== "campaign-world-lore",
    });
    expect(secondAttempt).toEqual({ ok: true });
    expect(store.isDirty("campaign-map")).toBe(false);
    expect(store.isDirty("campaign-world-lore")).toBe(true);
  });
});
