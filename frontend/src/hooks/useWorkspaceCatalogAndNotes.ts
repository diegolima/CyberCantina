import { useMemo, useState } from "react";
import { api } from "../api";
import type {
  AddCampaignCharacterPayload,
  CampaignRecord,
  CampaignStateBundle,
  CampaignStreamError,
  CharacterRecord,
  DeleteTarget,
  PersonaRecord,
  SeedUpdateTarget,
  UserNote,
  WorldRecord,
} from "../types";
import type { useNavigationHistory } from "../providers/NavigationHistoryContext";
import {
  computeNoteContextTags,
  DEFAULT_PERSONA_STORAGE_KEY,
} from "../utils/appShellHelpers";

export interface UseWorkspaceCatalogAndNotesParams {
  bundle: CampaignStateBundle | null;
  setBundle: React.Dispatch<React.SetStateAction<CampaignStateBundle | null>>;
  campaignWorld: WorldRecord | null;
  setCampaignWorld: React.Dispatch<React.SetStateAction<WorldRecord | null>>;
  campaignCharacter: CharacterRecord | null;
  setCampaignCharacter: React.Dispatch<
    React.SetStateAction<CharacterRecord | null>
  >;
  campaignLoadSeqRef: React.MutableRefObject<number>;
  resetCampaignUiState: () => void;
  setIsAddCharacterModalOpen: React.Dispatch<React.SetStateAction<boolean>>;
  isStreaming: boolean;
  isCampaignMutatingLocked: boolean;
  setStreamError: React.Dispatch<
    React.SetStateAction<CampaignStreamError | null>
  >;
  nav: ReturnType<typeof useNavigationHistory>;
}

export function useWorkspaceCatalogAndNotes({
  bundle,
  setBundle,
  campaignWorld,
  setCampaignWorld,
  campaignCharacter,
  setCampaignCharacter,
  campaignLoadSeqRef,
  resetCampaignUiState,
  setIsAddCharacterModalOpen,
  isStreaming,
  isCampaignMutatingLocked,
  setStreamError,
  nav,
}: UseWorkspaceCatalogAndNotesParams) {
  const [campaigns, setCampaigns] = useState<CampaignRecord[]>([]);
  const [worlds, setWorlds] = useState<WorldRecord[]>([]);
  const [characters, setCharacters] = useState<CharacterRecord[]>([]);
  const [personas, setPersonas] = useState<PersonaRecord[]>([]);
  const [activeWorld, setActiveWorld] = useState<WorldRecord | null>(null);
  const [activeCharacter, setActiveCharacter] =
    useState<CharacterRecord | null>(null);
  const [activePersona, setActivePersona] = useState<PersonaRecord | null>(
    null
  );
  const [inspectingCharacter, setInspectingCharacter] =
    useState<CharacterRecord | null>(null);
  const [inspectingWorld, setInspectingWorld] = useState<WorldRecord | null>(
    null
  );

  const [seedUpdateTarget, setSeedUpdateTarget] =
    useState<SeedUpdateTarget | null>(null);
  const [seedUpdateBusy, setSeedUpdateBusy] = useState(false);
  const [seedUpdateError, setSeedUpdateError] = useState<string | null>(null);
  const [seedUpdateRevision, setSeedUpdateRevision] = useState(0);

  const [showPersonaModal, setShowPersonaModal] = useState(false);
  const [editingPersona, setEditingPersona] = useState<PersonaRecord | null>(
    null
  );
  const [showNewCampaignModal, setShowNewCampaignModal] = useState(false);
  const [newCampaignInitialWorldId, setNewCampaignInitialWorldId] = useState<
    string | null
  >(null);

  const [showCharWizard, setShowCharWizard] = useState(false);
  const [showWorldWizard, setShowWorldWizard] = useState(false);
  const [wizardInitialDraft, setWizardInitialDraft] = useState<any>(null);
  const [wizardInitialWorldDraft, setWizardInitialWorldDraft] =
    useState<any>(null);
  const [wizardInitialPreassignedId, setWizardInitialPreassignedId] = useState<
    string | null
  >(null);
  const [wizardInitialMediaWarning, setWizardInitialMediaWarning] = useState<
    string | null
  >(null);

  // User Notes (Player Scratchpad) State
  const [notes, setNotes] = useState<UserNote[]>([]);
  const [showNotesModal, setShowNotesModal] = useState(false);
  const [notesModalInitialId, setNotesModalInitialId] = useState<
    string | undefined
  >(undefined);

  const [deleteTarget, setDeleteTarget] = useState<DeleteTarget | null>(null);
  const [isDeleting, setIsDeleting] = useState(false);

  const noteContextTags = useMemo(
    () =>
      computeNoteContextTags({
        bundle,
        campaignWorld,
        activeWorld,
        campaignCharacter,
        activeCharacter,
      }),
    [bundle, campaignWorld, activeWorld, campaignCharacter, activeCharacter]
  );

  const handleSetDefaultPersona = (p: PersonaRecord) => {
    setActivePersona(p);
    try {
      localStorage.setItem(DEFAULT_PERSONA_STORAGE_KEY, p.id);
    } catch {}
  };

  const handleToggleNoteStar = async (note: UserNote) => {
    try {
      const updated = await api.updateNote(note.id, {
        is_starred: !note.is_starred,
      });
      setNotes((prev) => prev.map((n) => (n.id === note.id ? updated : n)));
    } catch (err) {
      console.error("Failed to toggle note star", err);
    }
  };

  const handleQuickAddNote = async (
    content: string,
    title = "",
    tags: string[] = []
  ) => {
    try {
      const created = await api.createNote({
        title,
        content,
        tags,
        is_starred: false,
      });
      setNotes((prev) => [created, ...prev]);
    } catch (err) {
      console.error("Failed to create quick note", err);
    }
  };

  const handleSaveNote = async (
    noteId: string | null,
    payload: {
      title: string;
      content: string;
      tags: string[];
      is_starred: boolean;
    }
  ) => {
    if (noteId) {
      const updated = await api.updateNote(noteId, payload);
      setNotes((prev) => prev.map((n) => (n.id === noteId ? updated : n)));
      return updated;
    }
    const created = await api.createNote(payload);
    setNotes((prev) => [created, ...prev]);
    return created;
  };

  const handleDeleteNote = async (noteId: string) => {
    try {
      await api.deleteNote(noteId);
      setNotes((prev) => prev.filter((n) => n.id !== noteId));
    } catch (err) {
      console.error("Failed to delete note", err);
    }
  };

  const handleConfirmSeedUpdate = async (
    mode: "replace" | "copy_and_update",
    copyName?: string
  ) => {
    if (!seedUpdateTarget) return;
    setSeedUpdateBusy(true);
    setSeedUpdateError(null);
    try {
      if (seedUpdateTarget.kind === "world") {
        const targetId = seedUpdateTarget.world.id;
        const res = await api.updateSeededWorld(targetId, {
          mode,
          copy_name: copyName ?? null,
        });
        const [wList, cList] = await Promise.all([
          api.listWorlds(),
          api.listCharacters(),
        ]);
        setWorlds(wList);
        setCharacters(cList);
        const nextWorld =
          wList.find((w) => w.id === res.updated_world.id) ?? res.updated_world;
        if (inspectingWorld?.id === targetId) {
          setInspectingWorld(nextWorld);
          setSeedUpdateRevision((r) => r + 1);
        }
        if (activeWorld?.id === targetId) {
          setActiveWorld(nextWorld);
        }
      } else {
        const targetId = seedUpdateTarget.character.id;
        const res = await api.updateSeededCharacter(targetId, {
          mode,
          copy_name: copyName ?? null,
        });
        const [wList, cList] = await Promise.all([
          api.listWorlds(),
          api.listCharacters(),
        ]);
        setWorlds(wList);
        setCharacters(cList);
        const nextChar =
          cList.find((c) => c.id === res.updated_character.id) ??
          res.updated_character;
        if (inspectingCharacter?.id === targetId) {
          setInspectingCharacter(nextChar);
          setSeedUpdateRevision((r) => r + 1);
        }
        if (activeCharacter?.id === targetId) {
          setActiveCharacter(nextChar);
        }
      }
      setSeedUpdateTarget(null);
    } catch (err: any) {
      setSeedUpdateError(err?.message || "Failed to apply built-in update.");
    } finally {
      setSeedUpdateBusy(false);
    }
  };

  const handleDismissSeedUpdate = async () => {
    if (!seedUpdateTarget) return;
    setSeedUpdateBusy(true);
    setSeedUpdateError(null);
    try {
      if (seedUpdateTarget.kind === "world") {
        const targetId = seedUpdateTarget.world.id;
        const updated = await api.dismissWorldSeedUpdate(targetId);
        const wList = await api.listWorlds();
        setWorlds(wList);
        const nextWorld = wList.find((w) => w.id === updated.id) ?? updated;
        if (inspectingWorld?.id === targetId) {
          setInspectingWorld(nextWorld);
          setSeedUpdateRevision((r) => r + 1);
        }
        if (activeWorld?.id === targetId) {
          setActiveWorld(nextWorld);
        }
      } else {
        const targetId = seedUpdateTarget.character.id;
        const updated = await api.dismissCharacterSeedUpdate(targetId);
        const cList = await api.listCharacters();
        setCharacters(cList);
        const nextChar = cList.find((c) => c.id === updated.id) ?? updated;
        if (inspectingCharacter?.id === targetId) {
          setInspectingCharacter(nextChar);
          setSeedUpdateRevision((r) => r + 1);
        }
        if (activeCharacter?.id === targetId) {
          setActiveCharacter(nextChar);
        }
      }
      setSeedUpdateTarget(null);
    } catch (err: any) {
      setSeedUpdateError(err?.message || "Failed to skip update.");
    } finally {
      setSeedUpdateBusy(false);
    }
  };

  const handleRequestDeleteCharacter = (
    e: React.MouseEvent | undefined,
    char: CharacterRecord
  ) => {
    e?.stopPropagation();
    if (isStreaming) return;
    const using = campaigns.filter((c) =>
      (c.participant_character_ids ?? [c.character_id]).includes(char.id)
    );
    setDeleteTarget({
      kind: "character",
      character: char,
      campaignsUsing: using,
    });
  };

  const handleRequestDeleteWorld = async (
    e: React.MouseEvent | undefined,
    world: WorldRecord
  ) => {
    e?.stopPropagation();
    if (isStreaming) return;
    const using = campaigns.filter((c) => c.world_id === world.id);
    let siblingMediaCampaignsCount = 0;
    let mediaCount = (world.media ?? []).length;
    let bundledCastCount = world.bundled_cast_count ?? 0;
    try {
      const impact = await api.getWorldDeleteImpact(world.id);
      siblingMediaCampaignsCount = impact.sibling_campaigns_sharing_media || 0;
      mediaCount = impact.media_count ?? mediaCount;
      bundledCastCount = impact.bundled_cast_count ?? bundledCastCount;
    } catch {
      // Fallback to local metadata if impact check fails
    }
    setDeleteTarget({
      kind: "world",
      world,
      campaignsUsing: using,
      siblingMediaCampaignsCount,
      mediaCount,
      bundledCastCount,
    });
  };

  const handleRequestDeletePersona = (
    e: React.MouseEvent | undefined,
    persona: PersonaRecord
  ) => {
    e?.stopPropagation();
    if (isStreaming) return;
    const using = campaigns.filter((c) => c.persona_id === persona.id);
    setDeleteTarget({
      kind: "persona",
      persona,
      campaignsUsing: using,
    });
  };

  const handleRequestDeleteCampaign = (
    e: React.MouseEvent | undefined,
    camp: CampaignRecord
  ) => {
    e?.stopPropagation();
    if (isStreaming) return;
    setDeleteTarget({
      kind: "campaign",
      campaign: camp,
    });
  };

  const handleConfirmDelete = async () => {
    if (!deleteTarget) return;
    setIsDeleting(true);
    try {
      if (deleteTarget.kind === "character") {
        await api.deleteCharacter(deleteTarget.character.id);
        const updatedChars = await api.listCharacters();
        setCharacters(updatedChars);
        if (activeCharacter?.id === deleteTarget.character.id) {
          setActiveCharacter(updatedChars[0] ?? null);
        }
      } else if (deleteTarget.kind === "world") {
        await api.deleteWorld(deleteTarget.world.id);
        const [updatedWorlds, updatedChars] = await Promise.all([
          api.listWorlds(),
          api.listCharacters(),
        ]);
        setWorlds(updatedWorlds);
        setCharacters(updatedChars);
        if (activeWorld?.id === deleteTarget.world.id) {
          setActiveWorld(updatedWorlds[0] ?? null);
        }
      } else if (deleteTarget.kind === "persona") {
        await api.deletePersona(deleteTarget.persona.id);
        const updatedPersonas = await api.listPersonas();
        setPersonas(updatedPersonas);
        if (activePersona?.id === deleteTarget.persona.id) {
          const nextDefault = updatedPersonas[0] ?? null;
          if (nextDefault) {
            handleSetDefaultPersona(nextDefault);
          } else {
            setActivePersona(null);
            try {
              localStorage.removeItem(DEFAULT_PERSONA_STORAGE_KEY);
            } catch {}
          }
        }
      } else {
        const deletedCampId = deleteTarget.campaign.id;
        await api.deleteCampaign(deletedCampId);
        const [updatedCamps, updatedChars, updatedWorlds] = await Promise.all([
          api.listCampaigns(),
          api.listCharacters(),
          api.listWorlds(),
        ]);
        setCampaigns(updatedCamps);
        setCharacters(updatedChars);
        setWorlds(updatedWorlds);

        if (bundle?.campaign.id === deletedCampId) {
          campaignLoadSeqRef.current += 1;
          resetCampaignUiState();
          setBundle(null);
          setCampaignWorld(null);
          setCampaignCharacter(null);
          nav.replaceRoute({ kind: "home" });
        }
      }
      setDeleteTarget(null);
    } finally {
      setIsDeleting(false);
    }
  };

  const handleAddCampaignCharacter = async (
    payload: AddCampaignCharacterPayload
  ) => {
    if (!bundle) return;
    const updated = await api.addCampaignCharacter(bundle.campaign.id, payload);
    setBundle(updated);
    setCampaigns((prev) =>
      prev.map((c) => (c.id === updated.campaign.id ? updated.campaign : c))
    );
    setIsAddCharacterModalOpen(false);
  };

  const handleRemoveLeafAddedCharacter = async (characterId: string) => {
    if (!bundle || isCampaignMutatingLocked) return;
    try {
      const updated = await api.removeLeafAddedCharacter(
        bundle.campaign.id,
        characterId
      );
      setBundle(updated);
      setCampaigns((prev) =>
        prev.map((c) => (c.id === updated.campaign.id ? updated.campaign : c))
      );
    } catch (err) {
      setStreamError({
        kind: "action",
        message: err instanceof Error ? err.message : String(err),
        retryable: false,
      });
    }
  };

  return {
    campaigns,
    setCampaigns,
    worlds,
    setWorlds,
    characters,
    setCharacters,
    personas,
    setPersonas,
    activeWorld,
    setActiveWorld,
    activeCharacter,
    setActiveCharacter,
    activePersona,
    setActivePersona,
    inspectingCharacter,
    setInspectingCharacter,
    inspectingWorld,
    setInspectingWorld,
    seedUpdateTarget,
    setSeedUpdateTarget,
    seedUpdateBusy,
    seedUpdateError,
    setSeedUpdateError,
    seedUpdateRevision,
    showPersonaModal,
    setShowPersonaModal,
    editingPersona,
    setEditingPersona,
    showNewCampaignModal,
    setShowNewCampaignModal,
    newCampaignInitialWorldId,
    setNewCampaignInitialWorldId,
    showCharWizard,
    setShowCharWizard,
    showWorldWizard,
    setShowWorldWizard,
    wizardInitialDraft,
    setWizardInitialDraft,
    wizardInitialWorldDraft,
    setWizardInitialWorldDraft,
    wizardInitialPreassignedId,
    setWizardInitialPreassignedId,
    wizardInitialMediaWarning,
    setWizardInitialMediaWarning,
    notes,
    setNotes,
    showNotesModal,
    setShowNotesModal,
    notesModalInitialId,
    setNotesModalInitialId,
    noteContextTags,
    deleteTarget,
    setDeleteTarget,
    isDeleting,
    handleSetDefaultPersona,
    handleToggleNoteStar,
    handleQuickAddNote,
    handleSaveNote,
    handleDeleteNote,
    handleConfirmSeedUpdate,
    handleDismissSeedUpdate,
    handleRequestDeleteCharacter,
    handleRequestDeleteWorld,
    handleRequestDeletePersona,
    handleRequestDeleteCampaign,
    handleConfirmDelete,
    handleAddCampaignCharacter,
    handleRemoveLeafAddedCharacter,
  };
}
