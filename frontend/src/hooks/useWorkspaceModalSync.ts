import { useCallback, useMemo, useState } from "react";
import type {
  CharacterRecord,
  PersonaRecord,
  WorldRecord,
  WorkspaceGmActiveContextKind,
  WorkspaceGmProposalApplyResponse,
} from "../types";
import type { OpenModalDirtyState } from "../utils/workspaceGmProposalHelpers";

export interface UseWorkspaceModalSyncOptions {
  worldInspectorId: string | null;
  characterInspectorId: string | null;
  personaEditorId: string | null;
  notesModalOpen: boolean;
  refreshWorlds: () => Promise<WorldRecord[]>;
  refreshCharacters: () => Promise<CharacterRecord[]>;
  refreshPersonas: () => Promise<PersonaRecord[]>;
  refreshNotes: () => Promise<void>;
  onWorldSynced: (
    updatedWorld: WorldRecord | null,
    options: { oldId?: string | null; forked: boolean }
  ) => void;
  onCharacterSynced: (
    updatedChar: CharacterRecord | null,
    options: { oldId?: string | null; forked: boolean }
  ) => void;
  onPersonaSynced: (updatedPersona: PersonaRecord | null) => void;
  remapActiveContextId: (
    kind: WorkspaceGmActiveContextKind,
    oldId: string,
    newId: string,
    newLabel?: string
  ) => void;
}

export interface WorkspaceModalSyncRevisions {
  world: number;
  character: number;
  persona: number;
  note: number;
}

export interface WorkspaceModalSyncBindings {
  syncRevisions: WorkspaceModalSyncRevisions;
  onWorldDirtyChange: (dirty: boolean) => void;
  onCharacterDirtyChange: (dirty: boolean) => void;
  onPersonaDirtyChange: (dirty: boolean) => void;
  onNotesDirtyChange: (dirty: boolean) => void;
}

export function useWorkspaceModalSync({
  worldInspectorId,
  characterInspectorId,
  personaEditorId,
  notesModalOpen,
  refreshWorlds,
  refreshCharacters,
  refreshPersonas,
  refreshNotes,
  onWorldSynced,
  onCharacterSynced,
  onPersonaSynced,
  remapActiveContextId,
}: UseWorkspaceModalSyncOptions) {
  const [worldDirty, setWorldDirty] = useState(false);
  const [charDirty, setCharDirty] = useState(false);
  const [personaDirty, setPersonaDirty] = useState(false);
  const [notesDirty, setNotesDirty] = useState(false);

  const [syncRevisions, setSyncRevisions] =
    useState<WorkspaceModalSyncRevisions>({
      world: 0,
      character: 0,
      persona: 0,
      note: 0,
    });

  const openModalState = useMemo<OpenModalDirtyState>(
    () => ({
      world: {
        isOpen: Boolean(worldInspectorId),
        entityId: worldInspectorId,
        isDirty: worldDirty,
      },
      character: {
        isOpen: Boolean(characterInspectorId),
        entityId: characterInspectorId,
        isDirty: charDirty,
      },
      persona: {
        isOpen: Boolean(personaEditorId),
        entityId: personaEditorId,
        isDirty: personaDirty,
      },
      notes: {
        isOpen: notesModalOpen,
        isDirty: notesDirty,
      },
    }),
    [
      worldInspectorId,
      worldDirty,
      characterInspectorId,
      charDirty,
      personaEditorId,
      personaDirty,
      notesModalOpen,
      notesDirty,
    ]
  );

  const handleProposalApplied = useCallback(
    async (resp: WorkspaceGmProposalApplyResponse) => {
      const oldId = resp.proposal.target_id;
      const newId = resp.target_id;
      const newName =
        typeof resp.updated_asset?.name === "string"
          ? resp.updated_asset.name
          : resp.proposal.target_label;

      if (resp.target_kind === "world") {
        // Refresh both worlds and characters because World CoW forks repoint world_id links.
        const [wList] = await Promise.all([refreshWorlds(), refreshCharacters()]);
        const freshWorld = wList.find((w) => w.id === newId) ?? null;
        onWorldSynced(freshWorld, { oldId, forked: resp.forked });
        if (resp.forked && oldId) {
          remapActiveContextId("world", oldId, newId, newName);
        }
        setSyncRevisions((prev) => ({ ...prev, world: prev.world + 1 }));
        return;
      }

      if (resp.target_kind === "character") {
        const cList = await refreshCharacters();
        const freshChar = cList.find((c) => c.id === newId) ?? null;
        onCharacterSynced(freshChar, { oldId, forked: resp.forked });
        if (resp.forked && oldId) {
          remapActiveContextId("character", oldId, newId, newName);
        }
        setSyncRevisions((prev) => ({
          ...prev,
          character: prev.character + 1,
        }));
        return;
      }

      if (resp.target_kind === "persona") {
        const pList = await refreshPersonas();
        const freshPersona = pList.find((p) => p.id === newId) ?? null;
        onPersonaSynced(freshPersona);
        setSyncRevisions((prev) => ({ ...prev, persona: prev.persona + 1 }));
        return;
      }

      if (resp.target_kind === "note") {
        await refreshNotes();
        setSyncRevisions((prev) => ({ ...prev, note: prev.note + 1 }));
      }
    },
    [
      onCharacterSynced,
      onPersonaSynced,
      onWorldSynced,
      refreshCharacters,
      refreshNotes,
      refreshPersonas,
      refreshWorlds,
      remapActiveContextId,
    ]
  );

  const modalSyncBindings = useMemo<WorkspaceModalSyncBindings>(
    () => ({
      syncRevisions,
      onWorldDirtyChange: setWorldDirty,
      onCharacterDirtyChange: setCharDirty,
      onPersonaDirtyChange: setPersonaDirty,
      onNotesDirtyChange: setNotesDirty,
    }),
    [syncRevisions]
  );

  return {
    openModalState,
    modalSyncBindings,
    handleProposalApplied,
  };
}
