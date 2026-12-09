import type { WorldTab } from "../../../types/appShell";

/** Known sub-editor identifiers inside WorldInspectorModal, open to future extensions. */
export type WorldSheetEditorId =
  | "codex-schedule"
  | "campaign-map"
  | "campaign-world-lore"
  | (string & {});

/** Uniform outcome returned by a registered sub-editor save handler. */
export interface WorldSheetSaveResult {
  ok: boolean;
  error?: string;
}

/** Registration descriptor supplied by a mounted World Sheet sub-editor. */
export interface WorldSheetSubEditorRegistration {
  tab: WorldTab;
  priority: number;
  label: string;
  missingHandlerError: string;
  saveErrorFallback: string;
  isDirty: boolean;
  /** Lazily resolves the live save handler so pre-flight checks detect unmounted refs. */
  getSaveHandler: () => (() => Promise<WorldSheetSaveResult>) | null;
}

/** Snapshot entry exposed for deterministic priority-ordered inspection and saving. */
export interface WorldSheetRegisteredEntry extends WorldSheetSubEditorRegistration {
  id: WorldSheetEditorId;
}

/** Referentially stable dirty summary consumed via useSyncExternalStore. */
export interface WorldSheetDirtySnapshot {
  dirtyIds: readonly WorldSheetEditorId[];
  hasAnyDirty: boolean;
  isDirty: (id: WorldSheetEditorId) => boolean;
}

export interface WorldSheetSaveAllOptions {
  onFocusTab?: (tab: WorldTab) => void;
  filter?: (entry: WorldSheetRegisteredEntry) => boolean;
}

interface InternalEntry extends WorldSheetRegisteredEntry {
  token: symbol;
}

const EMPTY_DIRTY_IDS: readonly WorldSheetEditorId[] = Object.freeze([]);

/** Shared immutable clean snapshot used outside providers and during SSR rendering. */
export const CLEAN_DIRTY_SNAPSHOT: WorldSheetDirtySnapshot = Object.freeze({
  dirtyIds: EMPTY_DIRTY_IDS,
  hasAnyDirty: false,
  isDirty: () => false,
});

function compareEntriesByPriorityAndId(
  a: { priority: number; id: WorldSheetEditorId },
  b: { priority: number; id: WorldSheetEditorId }
): number {
  if (a.priority !== b.priority) {
    return a.priority - b.priority;
  }
  return a.id < b.id ? -1 : a.id > b.id ? 1 : 0;
}

function areStringArraysEqual(
  a: readonly WorldSheetEditorId[],
  b: readonly WorldSheetEditorId[]
): boolean {
  if (a.length !== b.length) return false;
  for (let i = 0; i < a.length; i++) {
    if (a[i] !== b[i]) return false;
  }
  return true;
}

/**
 * Creates a modal-scoped registry tracking sub-editor dirty state and
 * coordinating two-pass priority-ordered saves.
 */
export function createWorldSheetDirtyRegistryStore() {
  const entries = new Map<WorldSheetEditorId, InternalEntry>();
  const listeners = new Set<() => void>();
  let cachedSnapshot: WorldSheetDirtySnapshot = CLEAN_DIRTY_SNAPSHOT;

  const notify = () => {
    for (const listener of Array.from(listeners)) {
      listener();
    }
  };

  const rebuildSnapshotIfChanged = (): boolean => {
    const sortedDirtyIds = Array.from(entries.values())
      .filter((entry) => entry.isDirty)
      .sort(compareEntriesByPriorityAndId)
      .map((entry) => entry.id);

    if (areStringArraysEqual(sortedDirtyIds, cachedSnapshot.dirtyIds)) {
      return false;
    }

    if (sortedDirtyIds.length === 0) {
      cachedSnapshot = CLEAN_DIRTY_SNAPSHOT;
      return true;
    }

    const dirtySet = new Set(sortedDirtyIds);
    const frozenIds = Object.freeze(sortedDirtyIds);
    cachedSnapshot = Object.freeze({
      dirtyIds: frozenIds,
      hasAnyDirty: true,
      isDirty: (id: WorldSheetEditorId) => dirtySet.has(id),
    });
    return true;
  };

  const register = (
    id: WorldSheetEditorId,
    registration: WorldSheetSubEditorRegistration
  ): (() => void) => {
    const token = Symbol(String(id));
    entries.set(id, {
      ...registration,
      id,
      token,
    });
    if (rebuildSnapshotIfChanged()) {
      notify();
    }
    return () => {
      const current = entries.get(id);
      if (!current || current.token !== token) {
        return;
      }
      entries.delete(id);
      if (rebuildSnapshotIfChanged()) {
        notify();
      }
    };
  };

  const setDirty = (id: WorldSheetEditorId, dirty: boolean): void => {
    const entry = entries.get(id);
    if (!entry || entry.isDirty === dirty) {
      return;
    }
    entry.isDirty = dirty;
    if (rebuildSnapshotIfChanged()) {
      notify();
    }
  };

  const isDirty = (id: WorldSheetEditorId): boolean => {
    return Boolean(entries.get(id)?.isDirty);
  };

  const hasAnyDirty = (): boolean => {
    return cachedSnapshot.hasAnyDirty;
  };

  const getDirtyEntries = (
    filter?: (entry: WorldSheetRegisteredEntry) => boolean
  ): WorldSheetRegisteredEntry[] => {
    return Array.from(entries.values())
      .filter((entry) => entry.isDirty && (!filter || filter(entry)))
      .sort(compareEntriesByPriorityAndId)
      .map(({ token: _token, ...publicEntry }) => publicEntry);
  };

  const saveAllDirty = async (
    options: WorldSheetSaveAllOptions = {}
  ): Promise<WorldSheetSaveResult> => {
    const { onFocusTab, filter } = options;
    const dirtyEntries = getDirtyEntries(filter);
    if (dirtyEntries.length === 0) {
      return { ok: true };
    }

    // Pass 1: validate every handler exists before mutating any domain slice.
    const resolved: Array<{
      entry: WorldSheetRegisteredEntry;
      handler: () => Promise<WorldSheetSaveResult>;
    }> = [];
    for (const entry of dirtyEntries) {
      const handler = entry.getSaveHandler();
      if (!handler) {
        onFocusTab?.(entry.tab);
        return { ok: false, error: entry.missingHandlerError };
      }
      resolved.push({ entry, handler });
    }

    // Pass 2: execute saves in priority order, preserving dirty flags on failure.
    for (const { entry, handler } of resolved) {
      const result = await handler();
      if (!result?.ok) {
        onFocusTab?.(entry.tab);
        return {
          ok: false,
          error: result?.error || entry.saveErrorFallback,
        };
      }
      setDirty(entry.id, false);
    }

    return { ok: true };
  };

  const subscribe = (listener: () => void): (() => void) => {
    listeners.add(listener);
    return () => {
      listeners.delete(listener);
    };
  };

  const getSnapshot = (): WorldSheetDirtySnapshot => {
    return cachedSnapshot;
  };

  return {
    register,
    setDirty,
    isDirty,
    hasAnyDirty,
    getDirtyEntries,
    saveAllDirty,
    subscribe,
    getSnapshot,
  };
}

export type WorldSheetDirtyRegistryStore = ReturnType<
  typeof createWorldSheetDirtyRegistryStore
>;
