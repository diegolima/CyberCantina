import { useCallback, useMemo, useRef, useState } from "react";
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
  profileModalOpen?: boolean;
  adminModalOpen?: boolean;
  refreshWorlds: () => Promise<WorldRecord[]>;
  refreshCharacters: () => Promise<CharacterRecord[]>;
  refreshPersonas: () => Promise<PersonaRecord[]>;
  refreshNotes: () => Promise<void>;
  refreshAppSettings?: () => Promise<void>;
  refreshProfileModels?: () => Promise<void>;
  refreshAuthStatus?: () => Promise<unknown>;
  refreshWorkspaceGmStatus?: () => Promise<void>;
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

export interface BundledCharacterModalState {
  isOpen: boolean;
  entityId: string | null;
  worldId: string | null;
  surface: "full_sheet" | "quick_edit" | null;
  isDirty: boolean;
}

export interface BundledCharacterSyncEvent {
  rev: number;
  oldId: string | null;
  updatedChar: CharacterRecord | null;
  worldId: string | null;
  forked: boolean;
}

export interface WorkspaceModalSyncRevisions {
  world: number;
  worldCast: number;
  character: number;
  bundledCharacter: number;
  persona: number;
  note: number;
  profile: number;
  admin: number;
}

export interface WorkspaceModalSyncBindings {
  syncRevisions: WorkspaceModalSyncRevisions;
  lastBundledCharacterSync: BundledCharacterSyncEvent | null;
  onWorldDirtyChange: (dirty: boolean) => void;
  onCharacterDirtyChange: (dirty: boolean) => void;
  onBundledCharModalStateChange: (state: BundledCharacterModalState) => void;
  onPersonaDirtyChange: (dirty: boolean) => void;
  onNotesDirtyChange: (dirty: boolean) => void;
  onProfileDirtyChange: (dirty: boolean) => void;
  onAdminDirtyChange: (dirty: boolean) => void;
}

export function useWorkspaceModalSync({
  worldInspectorId,
  characterInspectorId,
  personaEditorId,
  notesModalOpen,
  profileModalOpen = false,
  adminModalOpen = false,
  refreshWorlds,
  refreshCharacters,
  refreshPersonas,
  refreshNotes,
  refreshAppSettings,
  refreshProfileModels,
  refreshAuthStatus,
  refreshWorkspaceGmStatus,
  onWorldSynced,
  onCharacterSynced,
  onPersonaSynced,
  remapActiveContextId,
}: UseWorkspaceModalSyncOptions) {
  const [worldDirty, setWorldDirty] = useState(false);
  const [charDirty, setCharDirty] = useState(false);
  const [bundledCharState, setBundledCharState] =
    useState<BundledCharacterModalState>({
      isOpen: false,
      entityId: null,
      worldId: null,
      surface: null,
      isDirty: false,
    });
  const [lastBundledCharacterSync, setLastBundledCharacterSync] =
    useState<BundledCharacterSyncEvent | null>(null);
  const bundledSyncCounterRef = useRef(0);
  const [personaDirty, setPersonaDirty] = useState(false);
  const [notesDirty, setNotesDirty] = useState(false);
  const [profileDirty, setProfileDirty] = useState(false);
  const [adminDirty, setAdminDirty] = useState(false);

  const worldInspectorIdRef = useRef(worldInspectorId);
  worldInspectorIdRef.current = worldInspectorId;
  const charInspectorIdRef = useRef(characterInspectorId);
  charInspectorIdRef.current = characterInspectorId;
  const personaEditorIdRef = useRef(personaEditorId);
  personaEditorIdRef.current = personaEditorId;
  const charDirtyRef = useRef(charDirty);
  charDirtyRef.current = charDirty;

  const [syncRevisions, setSyncRevisions] =
    useState<WorkspaceModalSyncRevisions>({
      world: 0,
      worldCast: 0,
      character: 0,
      bundledCharacter: 0,
      persona: 0,
      note: 0,
      profile: 0,
      admin: 0,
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
      bundledCharacter: bundledCharState,
      persona: {
        isOpen: Boolean(personaEditorId),
        entityId: personaEditorId,
        isDirty: personaDirty,
      },
      notes: {
        isOpen: notesModalOpen,
        isDirty: notesDirty,
      },
      profile: {
        isOpen: Boolean(profileModalOpen),
        isDirty: profileDirty,
      },
      admin: {
        isOpen: Boolean(adminModalOpen),
        isDirty: adminDirty,
      },
    }),
    [
      worldInspectorId,
      worldDirty,
      characterInspectorId,
      charDirty,
      bundledCharState,
      personaEditorId,
      personaDirty,
      notesModalOpen,
      notesDirty,
      profileModalOpen,
      profileDirty,
      adminModalOpen,
      adminDirty,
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
        const [wList, cList] = await Promise.all([refreshWorlds(), refreshCharacters()]);
        const freshWorld = wList.find((w) => w.id === newId) ?? null;
        onWorldSynced(freshWorld, { oldId, forked: resp.forked });
        if (oldId) {
          remapActiveContextId("world", oldId, newId, newName);
        }
        const curWorldId = worldInspectorIdRef.current;
        const shouldSyncWorld =
          curWorldId !== null && (curWorldId === oldId || curWorldId === newId);
        const curCharId = charInspectorIdRef.current;
        let shouldSyncCharAfterWorldFork = false;
        if (resp.forked && curCharId && !charDirtyRef.current) {
          const freshOpenChar = cList.find((c) => c.id === curCharId) ?? null;
          if (freshOpenChar) {
            onCharacterSynced(freshOpenChar, { oldId: curCharId, forked: false });
            shouldSyncCharAfterWorldFork = true;
          }
        }
        if (shouldSyncWorld || shouldSyncCharAfterWorldFork) {
          setSyncRevisions((prev) => ({
            ...prev,
            world: shouldSyncWorld ? prev.world + 1 : prev.world,
            worldCast: prev.worldCast + 1,
            character: shouldSyncCharAfterWorldFork
              ? prev.character + 1
              : prev.character,
          }));
        } else {
          setSyncRevisions((prev) => ({
            ...prev,
            worldCast: prev.worldCast + 1,
          }));
        }
        return;
      }

      if (resp.target_kind === "character") {
        const isBundled =
          resp.proposal.target_scope === "world_bundled" ||
          resp.updated_asset?.character_scope === "world_bundled";
        if (isBundled) {
          const isCreate = resp.proposal.operation === "create";
          const updatedChar =
            resp.updated_asset && typeof resp.updated_asset.id === "string"
              ? (resp.updated_asset as unknown as CharacterRecord)
              : null;
          const targetWorldId =
            updatedChar?.world_id ?? resp.proposal.target_world_id ?? null;
          await refreshWorlds();
          if (oldId && !isCreate) {
            remapActiveContextId("character", oldId, newId, newName);
          }
          const nextBundledRev = ++bundledSyncCounterRef.current;
          setLastBundledCharacterSync({
            rev: nextBundledRev,
            oldId: isCreate ? null : oldId ?? null,
            updatedChar,
            worldId: targetWorldId,
            forked: resp.forked,
          });
          setSyncRevisions((prev) => ({
            ...prev,
            worldCast: prev.worldCast + 1,
            ...(isCreate ? {} : { bundledCharacter: nextBundledRev }),
          }));
          return;
        }
        const cList = await refreshCharacters();
        const freshChar = cList.find((c) => c.id === newId) ?? null;
        onCharacterSynced(freshChar, { oldId, forked: resp.forked });
        if (oldId) {
          remapActiveContextId("character", oldId, newId, newName);
        }
        const curCharId = charInspectorIdRef.current;
        if (curCharId !== null && (curCharId === oldId || curCharId === newId)) {
          setSyncRevisions((prev) => ({
            ...prev,
            character: prev.character + 1,
          }));
        }
        return;
      }

      if (resp.target_kind === "persona") {
        const pList = await refreshPersonas();
        const freshPersona = pList.find((p) => p.id === newId) ?? null;
        onPersonaSynced(freshPersona);
        if (oldId) {
          remapActiveContextId("persona", oldId, newId, newName);
        }
        const curPersonaId = personaEditorIdRef.current;
        if (
          curPersonaId !== null &&
          (curPersonaId === oldId || curPersonaId === newId)
        ) {
          setSyncRevisions((prev) => ({ ...prev, persona: prev.persona + 1 }));
        }
        return;
      }

      if (resp.target_kind === "note") {
        await refreshNotes();
        const noteLabel =
          typeof resp.updated_asset?.title === "string"
            ? resp.updated_asset.title.trim() || "(Untitled Note)"
            : resp.proposal.target_label;
        if (oldId) {
          remapActiveContextId("note", oldId, newId, noteLabel);
        }
        setSyncRevisions((prev) => ({ ...prev, note: prev.note + 1 }));
        return;
      }

      if (resp.target_kind === "settings_section") {
        const sec = resp.target_id || resp.proposal.target_id || "";
        const isUserSection =
          sec === "profile_preferences" || sec === "user_model_settings";
        await Promise.all([
          isUserSection ? Promise.resolve() : refreshAppSettings?.(),
          refreshProfileModels?.(),
          refreshAuthStatus?.(),
          refreshWorkspaceGmStatus?.(),
        ]);
        setSyncRevisions((prev) => ({
          ...prev,
          profile: prev.profile + 1,
          admin: isUserSection ? prev.admin : prev.admin + 1,
        }));
      }
    },
    [
      onCharacterSynced,
      onPersonaSynced,
      onWorldSynced,
      refreshAppSettings,
      refreshAuthStatus,
      refreshCharacters,
      refreshNotes,
      refreshPersonas,
      refreshProfileModels,
      refreshWorkspaceGmStatus,
      refreshWorlds,
      remapActiveContextId,
    ]
  );

  const modalSyncBindings = useMemo<WorkspaceModalSyncBindings>(
    () => ({
      syncRevisions,
      lastBundledCharacterSync,
      onWorldDirtyChange: setWorldDirty,
      onCharacterDirtyChange: setCharDirty,
      onBundledCharModalStateChange: setBundledCharState,
      onPersonaDirtyChange: setPersonaDirty,
      onNotesDirtyChange: setNotesDirty,
      onProfileDirtyChange: setProfileDirty,
      onAdminDirtyChange: setAdminDirty,
    }),
    [syncRevisions, lastBundledCharacterSync]
  );

  return {
    openModalState,
    modalSyncBindings,
    handleProposalApplied,
  };
}
