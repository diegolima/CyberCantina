import type React from "react";
import type { UseWorkspaceGmReturn } from "../../../hooks/useWorkspaceGm";
import type {
  BundledCharacterModalState,
  BundledCharacterSyncEvent,
  WorkspaceModalSyncBindings,
} from "../../../hooks/useWorkspaceModalSync";
import type { CharacterRecord, WorkspaceGmActiveContext } from "../../../types";

export interface BundledCastWorkspaceGmInspectorProps {
  renderBundledCharWorkspaceGmTrigger?: (
    char: CharacterRecord,
    world: { id: string; name: string }
  ) => React.ReactNode;
  onRestoreWorldWorkspaceGmContext?: (
    world: { id: string; name: string },
    expectedCharId?: string
  ) => void;
  onRemapBundledCharWorkspaceGmContext?: (
    oldId: string,
    newId: string,
    newLabel: string
  ) => void;
  onBundledCharModalStateChange?: (state: BundledCharacterModalState) => void;
  worldCastSyncRevision?: number;
  bundledCastSyncRevision?: number;
  lastBundledCharacterSync?: BundledCharacterSyncEvent | null;
}

export function clearWorldAndBundledActiveContext(
  workspaceGm: UseWorkspaceGmReturn | undefined,
  worldId: string
): void {
  if (!workspaceGm) return;
  workspaceGm.clearActiveContextIfMatch("world", worldId);
  const cur = workspaceGm.activeContext;
  if (cur && cur.kind === "character" && cur.world_id === worldId) {
    workspaceGm.clearActiveContextIfMatch("character", cur.id);
  }
}

export function buildBundledCastWorkspaceGmProps(
  workspaceGm: UseWorkspaceGmReturn | undefined,
  modalSync: WorkspaceModalSyncBindings | undefined,
  renderTrigger: (context?: WorkspaceGmActiveContext | null) => React.ReactNode
): BundledCastWorkspaceGmInspectorProps {
  return {
    renderBundledCharWorkspaceGmTrigger: workspaceGm
      ? (char, world) =>
          renderTrigger({
            kind: "character",
            id: char.id,
            label: char.name,
            world_id: world.id,
            world_name: world.name,
          })
      : undefined,
    onRestoreWorldWorkspaceGmContext: workspaceGm
      ? (world, expectedCharId) => {
          const cur = workspaceGm.activeContext;
          if (
            cur &&
            cur.kind === "character" &&
            cur.world_id === world.id &&
            (!expectedCharId || cur.id === expectedCharId)
          ) {
            workspaceGm.setActiveContext({
              kind: "world",
              id: world.id,
              label: world.name,
            });
          }
        }
      : undefined,
    onRemapBundledCharWorkspaceGmContext: workspaceGm
      ? (oldId, newId, newLabel) =>
          workspaceGm.remapActiveContextId("character", oldId, newId, newLabel)
      : undefined,
    onBundledCharModalStateChange: modalSync?.onBundledCharModalStateChange,
    worldCastSyncRevision: modalSync?.syncRevisions.worldCast ?? 0,
    bundledCastSyncRevision: modalSync?.syncRevisions.bundledCharacter ?? 0,
    lastBundledCharacterSync: modalSync?.lastBundledCharacterSync ?? null,
  };
}
