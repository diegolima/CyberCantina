import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useSyncExternalStore,
} from "react";
import type { WorldTab } from "../../../types/appShell";
import {
  CLEAN_DIRTY_SNAPSHOT,
  type WorldSheetDirtyRegistryStore,
  type WorldSheetDirtySnapshot,
  type WorldSheetEditorId,
  type WorldSheetSaveResult,
} from "./worldSheetDirtyRegistry";

const WorldSheetDirtyContext =
  createContext<WorldSheetDirtyRegistryStore | null>(null);

export interface WorldSheetDirtyProviderProps {
  store: WorldSheetDirtyRegistryStore;
  children: React.ReactNode;
}

/** Provides the modal-scoped World Sheet dirty registry to descendant tabs. */
export const WorldSheetDirtyProvider: React.FC<WorldSheetDirtyProviderProps> = ({
  store,
  children,
}) => (
  <WorldSheetDirtyContext.Provider value={store}>
    {children}
  </WorldSheetDirtyContext.Provider>
);

/** Returns the enclosing modal's dirty registry, or null when rendered standalone/SSR. */
export function useOptionalWorldSheetDirtyRegistry(): WorldSheetDirtyRegistryStore | null {
  return useContext(WorldSheetDirtyContext);
}

const getServerCleanSnapshot = (): WorldSheetDirtySnapshot => CLEAN_DIRTY_SNAPSHOT;

/** Subscribes to dirty-state snapshots safely across both browser renders and Node SSR. */
export function useWorldSheetDirtySnapshot(
  store?: WorldSheetDirtyRegistryStore | null
): WorldSheetDirtySnapshot {
  const contextStore = useOptionalWorldSheetDirtyRegistry();
  const targetStore = store ?? contextStore;

  const subscribe = useCallback(
    (listener: () => void) => (targetStore ? targetStore.subscribe(listener) : () => {}),
    [targetStore]
  );

  const getSnapshot = useCallback(
    () => (targetStore ? targetStore.getSnapshot() : CLEAN_DIRTY_SNAPSHOT),
    [targetStore]
  );

  return useSyncExternalStore(subscribe, getSnapshot, getServerCleanSnapshot);
}

export interface UseWorldSheetSubEditorOptions {
  id: WorldSheetEditorId;
  tab: WorldTab;
  priority: number;
  label: string;
  missingHandlerError: string;
  saveErrorFallback: string;
  isDirty: boolean;
  getSaveHandler: () => (() => Promise<WorldSheetSaveResult>) | null;
  enabled?: boolean;
  /** Optional explicit store override when registering from the modal hook itself. */
  store?: WorldSheetDirtyRegistryStore | null;
}

/**
 * Registers a sub-editor with the World Sheet dirty registry without triggering
 * re-registration loops when parent callbacks or dirty flags change.
 */
export function useWorldSheetSubEditor({
  id,
  tab,
  priority,
  label,
  missingHandlerError,
  saveErrorFallback,
  isDirty,
  getSaveHandler,
  enabled = true,
  store,
}: UseWorldSheetSubEditorOptions): void {
  const contextStore = useOptionalWorldSheetDirtyRegistry();
  const targetStore = store ?? contextStore;

  const getSaveHandlerRef = useRef(getSaveHandler);
  getSaveHandlerRef.current = getSaveHandler;

  const latestDirtyRef = useRef(isDirty);
  latestDirtyRef.current = isDirty;

  useEffect(() => {
    if (!targetStore || !enabled) {
      return;
    }
    return targetStore.register(id, {
      tab,
      priority,
      label,
      missingHandlerError,
      saveErrorFallback,
      isDirty: latestDirtyRef.current,
      getSaveHandler: () => getSaveHandlerRef.current(),
    });
  }, [
    targetStore,
    enabled,
    id,
    tab,
    priority,
    label,
    missingHandlerError,
    saveErrorFallback,
  ]);

  useEffect(() => {
    if (!targetStore || !enabled) {
      return;
    }
    targetStore.setDirty(id, isDirty);
  }, [targetStore, enabled, id, isDirty]);
}
