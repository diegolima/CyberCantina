import React, { useState } from "react";
import { api } from "../api";
import { useOverlayBackHandler } from "../hooks/useOverlayBackHandler";
import type { UseWorkspaceGmReturn } from "../hooks/useWorkspaceGm";
import type { WorkspaceModalSyncBindings } from "../hooks/useWorkspaceModalSync";
import { useTheme } from "../providers/ThemeContext";
import { buildDefaultStartingCharsByLocationId } from "../utils/characterWorldFilter";
import {
  buildBundledCastWorkspaceGmProps,
  clearWorldAndBundledActiveContext,
} from "./world/inspector/worldCastWorkspaceGmProps";
import type { ProfileInitialTab } from "../utils/profilePreferences";
import { buildSettingsSectionActiveContext } from "../utils/workspaceGmHelpers";
import { WorkspaceGmTriggerButton } from "./workspaceGm";
import { AdminModal, ProfileModal } from "./AuthModals";
import { DeleteConfirmationModal, type DeleteTarget } from "./DeleteConfirmationModal";
import {
  CharacterInspectorModal,
  WorldInspectorModal,
} from "./EntityEditorModals";
import { ImportPreviewModal } from "./ImportPreviewModal";
import { NewCampaignModal } from "./NewCampaignModal";
import { NotesModal } from "./NotesDrawer";
import { PersonaEditorModal } from "./PersonaEditorModal";
import { CharacterWizardModal, WorldWizardModal } from "./WizardModals";
import { SeedUpdateModal } from "./SeedUpdateModal";
import {
  AppSettings,
  CampaignRecord,
  CampaignStateBundle,
  CharacterRecord,
  CharacterWizardDraft,
  PersonaRecord,
  ProfileModelSettingsResponse,
  SeedUpdateMode,
  UserNote,
  UserProfile,
  WorldRecord,
  WorldWizardDraft,
} from "../types";

export type SeedUpdateTarget =
  | { kind: "world"; world: WorldRecord }
  | { kind: "character"; character: CharacterRecord };

export interface AppModalsProps {
  DEFAULT_PERSONA_STORAGE_KEY: string;
  currentUser: UserProfile;
  setCurrentUser: React.Dispatch<React.SetStateAction<UserProfile | null>>;
  singleUserMode: boolean;
  worlds: WorldRecord[];
  setWorlds: React.Dispatch<React.SetStateAction<WorldRecord[]>>;
  characters: CharacterRecord[];
  setCharacters: React.Dispatch<React.SetStateAction<CharacterRecord[]>>;
  personas: PersonaRecord[];
  setPersonas: React.Dispatch<React.SetStateAction<PersonaRecord[]>>;
  setCampaigns: React.Dispatch<React.SetStateAction<CampaignRecord[]>>;
  notes: UserNote[];
  bundle: CampaignStateBundle | null;
  activeWorld: WorldRecord | null;
  setActiveWorld: React.Dispatch<React.SetStateAction<WorldRecord | null>>;
  activeCharacter: CharacterRecord | null;
  setActiveCharacter: React.Dispatch<React.SetStateAction<CharacterRecord | null>>;
  activePersona: PersonaRecord | null;
  setActivePersona: React.Dispatch<React.SetStateAction<PersonaRecord | null>>;
  campaignWorld: WorldRecord | null;
  setCampaignWorld: React.Dispatch<React.SetStateAction<WorldRecord | null>>;
  campaignCharacter: CharacterRecord | null;
  setCampaignCharacter: React.Dispatch<React.SetStateAction<CharacterRecord | null>>;
  inspectingCharacter: CharacterRecord | null;
  setInspectingCharacter: React.Dispatch<React.SetStateAction<CharacterRecord | null>>;
  inspectingWorld: WorldRecord | null;
  setInspectingWorld: React.Dispatch<React.SetStateAction<WorldRecord | null>>;
  noteContextTags: string[];
  deleteTarget: DeleteTarget | null;
  setDeleteTarget: React.Dispatch<React.SetStateAction<DeleteTarget | null>>;
  isDeleting: boolean;
  handleConfirmDelete: () => Promise<void>;
  showCharWizard: boolean;
  setShowCharWizard: React.Dispatch<React.SetStateAction<boolean>>;
  wizardInitialDraft: CharacterWizardDraft | null;
  setWizardInitialDraft: React.Dispatch<React.SetStateAction<CharacterWizardDraft | null>>;
  wizardInitialPreassignedId: string | null;
  setWizardInitialPreassignedId: React.Dispatch<React.SetStateAction<string | null>>;
  wizardInitialWorldDraft: WorldWizardDraft | null;
  setWizardInitialWorldDraft: React.Dispatch<React.SetStateAction<WorldWizardDraft | null>>;
  wizardInitialMediaWarning?: string | null;
  setWizardInitialMediaWarning?: React.Dispatch<React.SetStateAction<string | null>>;
  showWorldWizard: boolean;
  setShowWorldWizard: React.Dispatch<React.SetStateAction<boolean>>;
  showProfileModal: boolean;
  setShowProfileModal: React.Dispatch<React.SetStateAction<boolean>>;
  profileInitialTab: ProfileInitialTab;
  profileInitialSubTab: "behavior" | "prompts" | "models" | "providers" | undefined;
  setProfileInitialSubTab: React.Dispatch<
    React.SetStateAction<"behavior" | "prompts" | "models" | "providers" | undefined>
  >;
  profileInitialOpenWizard?: boolean;
  setProfileInitialOpenWizard?: React.Dispatch<React.SetStateAction<boolean>>;
  setProfileModels: React.Dispatch<React.SetStateAction<ProfileModelSettingsResponse | null>>;
  showAdminModal: boolean;
  setShowAdminModal: React.Dispatch<React.SetStateAction<boolean>>;
  adminInitialTab:
    | "users"
    | "providers"
    | "models"
    | "prompts"
    | "server"
    | "communication";
  setAdminInitialTab?: React.Dispatch<
    React.SetStateAction<
      "users" | "providers" | "models" | "prompts" | "server" | "communication"
    >
  >;
  adminInitialOpenWizard?: boolean;
  setAdminInitialOpenWizard?: React.Dispatch<React.SetStateAction<boolean>>;
  inactiveUserPurgeDays?: number | null;
  appSettings?: AppSettings | null;
  setAppSettings: React.Dispatch<React.SetStateAction<AppSettings | null>>;
  onMessagesUpdated?: () => Promise<void> | void;
  showNotesModal: boolean;
  setShowNotesModal: React.Dispatch<React.SetStateAction<boolean>>;
  notesModalInitialId: string | undefined;
  setNotesModalInitialId: React.Dispatch<React.SetStateAction<string | undefined>>;
  showPersonaModal: boolean;
  setShowPersonaModal: React.Dispatch<React.SetStateAction<boolean>>;
  editingPersona: PersonaRecord | null;
  setEditingPersona: React.Dispatch<React.SetStateAction<PersonaRecord | null>>;
  showNewCampaignModal: boolean;
  setShowNewCampaignModal: React.Dispatch<React.SetStateAction<boolean>>;
  newCampaignInitialWorldId?: string | null;
  setNewCampaignInitialWorldId?: React.Dispatch<React.SetStateAction<string | null>>;
  handleSaveNote: (
    noteId: string | null,
    payload: {
      title: string;
      content: string;
      tags: string[];
      is_starred: boolean;
    }
  ) => Promise<UserNote | void>;
  handleDeleteNote: (noteId: string) => Promise<void>;
  handleToggleNoteStar: (note: UserNote) => Promise<void>;
  handleSetDefaultPersona: (persona: PersonaRecord) => void;
  onLaunchCampaign: (
    createdBundle: CampaignStateBundle,
    world: WorldRecord,
    character: CharacterRecord,
    persona?: PersonaRecord | null
  ) => void;
  handleAccountDeleted: () => Promise<void>;
  refreshAuthStatus: () => Promise<unknown>;
  loadWorkspaceData: () => Promise<void>;
  seedUpdateTarget: SeedUpdateTarget | null;
  setSeedUpdateTarget: React.Dispatch<React.SetStateAction<SeedUpdateTarget | null>>;
  seedUpdateBusy: boolean;
  seedUpdateError: string | null;
  seedUpdateRevision: number;
  onConfirmSeedUpdate: (mode: SeedUpdateMode, copyName?: string) => Promise<void>;
  onDismissSeedUpdate: () => Promise<void>;
  workspaceGm?: UseWorkspaceGmReturn;
  modalSync?: WorkspaceModalSyncBindings;
  onOpenProviders?: () => void;
  onOpenGuidedSetup?: () => void;
}

export const AppModals: React.FC<AppModalsProps> = ({
  DEFAULT_PERSONA_STORAGE_KEY,
  currentUser,
  setCurrentUser,
  singleUserMode,
  worlds,
  setWorlds,
  characters,
  setCharacters,
  personas,
  setPersonas,
  setCampaigns,
  notes,
  bundle,
  activeWorld,
  setActiveWorld,
  activeCharacter,
  setActiveCharacter,
  activePersona,
  setActivePersona,
  campaignWorld,
  setCampaignWorld,
  campaignCharacter,
  setCampaignCharacter,
  inspectingCharacter,
  setInspectingCharacter,
  inspectingWorld,
  setInspectingWorld,
  noteContextTags,
  deleteTarget,
  setDeleteTarget,
  isDeleting,
  handleConfirmDelete,
  showCharWizard,
  setShowCharWizard,
  wizardInitialDraft,
  setWizardInitialDraft,
  wizardInitialPreassignedId,
  setWizardInitialPreassignedId,
  wizardInitialWorldDraft,
  setWizardInitialWorldDraft,
  wizardInitialMediaWarning = null,
  setWizardInitialMediaWarning,
  showWorldWizard,
  setShowWorldWizard,
  showProfileModal,
  setShowProfileModal,
  profileInitialTab,
  profileInitialSubTab,
  setProfileInitialSubTab,
  profileInitialOpenWizard = false,
  setProfileInitialOpenWizard,
  setProfileModels,
  showAdminModal,
  setShowAdminModal,
  adminInitialTab,
  setAdminInitialTab,
  adminInitialOpenWizard = false,
  setAdminInitialOpenWizard,
  inactiveUserPurgeDays = null,
  appSettings = null,
  setAppSettings,
  onMessagesUpdated,
  showNotesModal,
  setShowNotesModal,
  notesModalInitialId,
  setNotesModalInitialId,
  showPersonaModal,
  setShowPersonaModal,
  editingPersona,
  setEditingPersona,
  showNewCampaignModal,
  setShowNewCampaignModal,
  newCampaignInitialWorldId,
  setNewCampaignInitialWorldId,
  handleSaveNote,
  handleDeleteNote,
  handleToggleNoteStar,
  handleSetDefaultPersona,
  onLaunchCampaign,
  handleAccountDeleted,
  refreshAuthStatus,
  loadWorkspaceData,
  seedUpdateTarget,
  setSeedUpdateTarget,
  seedUpdateBusy,
  seedUpdateError,
  seedUpdateRevision,
  onConfirmSeedUpdate,
  onDismissSeedUpdate,
  workspaceGm,
  modalSync,
  onOpenProviders,
  onOpenGuidedSetup,
}) => {
  const { invalidateThemeCache, refreshThemes } = useTheme();
  const [showThemeImportModal, setShowThemeImportModal] = useState(false);
  const [appearanceDirty, setAppearanceDirty] = useState(false);

  const renderModalWorkspaceGmTrigger = (
    context?: Parameters<UseWorkspaceGmReturn["toggleDrawer"]>[0]
  ) =>
    workspaceGm ? (
      <WorkspaceGmTriggerButton
        variant="modal-header"
        availability={workspaceGm.availability}
        isOpen={workspaceGm.isOpen && !workspaceGm.isClosing}
        isStreaming={workspaceGm.isStreaming}
        onClick={() => workspaceGm.toggleDrawer(context ?? null)}
        onOpenProviders={onOpenProviders}
        onOpenGuidedSetup={onOpenGuidedSetup}
      />
    ) : null;

  const closeAdminModal = () => {
    setShowAdminModal(false);
    setAdminInitialOpenWizard?.(false);
    workspaceGm?.clearActiveContextIfMatch("settings_section");
    void api.getProfileModels().then(setProfileModels).catch(() => {});
    void workspaceGm?.refreshStatus(true);
  };

  useOverlayBackHandler({
    id: "seed-update-modal",
    isOpen: Boolean(seedUpdateTarget),
    priority: 25,
    onClose: () => {
      if (!seedUpdateBusy) {
        setSeedUpdateTarget(null);
      }
    },
  });
  useOverlayBackHandler({
    id: "delete-confirmation-modal",
    isOpen: Boolean(deleteTarget),
    priority: 20,
    onClose: () => {
      if (!isDeleting) {
        setDeleteTarget(null);
      }
    },
  });

  const { requestClose: requestProfileClose } = useOverlayBackHandler({
    id: "profile-modal",
    isOpen: Boolean(showProfileModal && currentUser),
    isDirty: appearanceDirty,
    onClose: () => {
      setAppearanceDirty(false);
      setShowProfileModal(false);
      setProfileInitialSubTab(undefined);
      setProfileInitialOpenWizard?.(false);
      workspaceGm?.clearActiveContextIfMatch("settings_section");
      void api.getProfileModels().then(setProfileModels).catch(() => {});
      void workspaceGm?.refreshStatus(true);
    },
  });

  useOverlayBackHandler({
    id: "theme-import-modal",
    isOpen: showThemeImportModal,
    onClose: () => setShowThemeImportModal(false),
  });

  useOverlayBackHandler({
    id: "admin-modal",
    isOpen: Boolean(showAdminModal && currentUser && currentUser.role === "admin"),
    onClose: closeAdminModal,
  });

  useOverlayBackHandler({
    id: "new-campaign-modal",
    isOpen: showNewCampaignModal,
    onClose: () => setShowNewCampaignModal(false),
  });

  return (
    <>
      <DeleteConfirmationModal
        deleteTarget={deleteTarget}
        isDeleting={isDeleting}
        onCancel={() => setDeleteTarget(null)}
        onConfirm={handleConfirmDelete}
      />
      {showCharWizard && (
        <CharacterWizardModal
          worlds={worlds}
          defaultWorldId={
            worlds.find((w) => w.id === activeWorld?.id)?.id ??
            worlds[0]?.id ??
            ""
          }
          initialDraft={wizardInitialDraft}
          initialPreassignedId={wizardInitialPreassignedId}
          initialWorldDraft={wizardInitialWorldDraft}
          initialMediaWarning={wizardInitialMediaWarning}
          onClose={() => {
            setShowCharWizard(false);
            setWizardInitialDraft(null);
            setWizardInitialWorldDraft(null);
            setWizardInitialPreassignedId(null);
            setWizardInitialMediaWarning?.(null);
          }}
          onCreated={async (createdChar, launchWorldId) => {
            setShowCharWizard(false);
            setWizardInitialDraft(null);
            setWizardInitialWorldDraft(null);
            setWizardInitialPreassignedId(null);
            setWizardInitialMediaWarning?.(null);
            const [cList, wList] = await Promise.all([
              api.listCharacters(),
              api.listWorlds(),
            ]);
            setCharacters(cList);
            setWorlds(wList);
            setActiveCharacter(createdChar);
            if (launchWorldId) {
              const targetWorld =
                wList.find((w) => w.id === launchWorldId) ?? wList[0];
              if (targetWorld) {
                const newBundle = await api.createCampaign({
                  name: `${createdChar.name} in ${targetWorld.name}`,
                  world_id: targetWorld.id,
                  character_id: createdChar.id,
                  persona_id: activePersona?.id,
                });
                const allCamps = await api.listCampaigns();
                setCampaigns(allCamps);
                onLaunchCampaign(newBundle, targetWorld, createdChar);
              }
            }
          }}
        />
      )}

      {showWorldWizard && (
        <WorldWizardModal
          onClose={() => setShowWorldWizard(false)}
          onCreated={async (createdWorld) => {
            setShowWorldWizard(false);
            const wList = await api.listWorlds();
            setWorlds(wList);
            setActiveWorld(createdWorld);
          }}
        />
      )}

      {inspectingCharacter && (
        <CharacterInspectorModal
          key={`${inspectingCharacter.id}:${seedUpdateRevision}:${modalSync?.syncRevisions.character ?? 0}`}
          character={inspectingCharacter}
          worlds={worlds}
          appSettings={appSettings}
          isAdmin={currentUser.role === "admin"}
          onDirtyChange={modalSync?.onCharacterDirtyChange}
          workspaceGmTrigger={renderModalWorkspaceGmTrigger({
            kind: "character",
            id: inspectingCharacter.id,
            label: inspectingCharacter.name,
          })}
          onClose={() => {
            workspaceGm?.clearActiveContextIfMatch("character", inspectingCharacter.id);
            setInspectingCharacter(null);
          }}
          onRequestSeedUpdate={(c) => setSeedUpdateTarget({ kind: "character", character: c })}
          onSaved={async (updatedChar, closeModal = true) => {
            if (closeModal) {
              workspaceGm?.clearActiveContextIfMatch("character", inspectingCharacter.id);
              setInspectingCharacter(null);
            } else {
              setInspectingCharacter(updatedChar);
            }
            const cList = await api.listCharacters();
            setCharacters(cList);
            setActiveCharacter(updatedChar);
            // If updated in-place (not used by any campaign), keep campaignCharacter synced if matching
            if (campaignCharacter?.id === updatedChar.id) {
              setCampaignCharacter(updatedChar);
            }
          }}
        />
      )}

      {inspectingWorld && (
        <WorldInspectorModal
          key={`${inspectingWorld.id}:${seedUpdateRevision}:${modalSync?.syncRevisions.world ?? 0}`}
          world={inspectingWorld}
          defaultStartingCharsByLocationId={buildDefaultStartingCharsByLocationId(
            characters,
            inspectingWorld.id
          )}
          appSettings={appSettings}
          isAdmin={currentUser.role === "admin"}
          onDirtyChange={modalSync?.onWorldDirtyChange}
          workspaceGmTrigger={renderModalWorkspaceGmTrigger({
            kind: "world",
            id: inspectingWorld.id,
            label: inspectingWorld.name,
          })}
          {...buildBundledCastWorkspaceGmProps(
            workspaceGm,
            modalSync,
            renderModalWorkspaceGmTrigger
          )}
          onClose={() => {
            clearWorldAndBundledActiveContext(workspaceGm, inspectingWorld.id);
            setInspectingWorld(null);
          }}
          onRequestSeedUpdate={(w) => setSeedUpdateTarget({ kind: "world", world: w })}
          onSaved={async (updatedWorld, closeModal = true) => {
            if (closeModal) {
              clearWorldAndBundledActiveContext(workspaceGm, inspectingWorld.id);
              setInspectingWorld(null);
            } else {
              setInspectingWorld(updatedWorld);
            }
            const [wList, cList] = await Promise.all([
              api.listWorlds(),
              api.listCharacters(),
            ]);
            setWorlds(wList);
            setCharacters(cList);
            setActiveWorld(updatedWorld);
            // If updated in-place (not used by any campaign), keep campaignWorld synced if matching
            if (campaignWorld?.id === updatedWorld.id) {
              setCampaignWorld(updatedWorld);
            }
          }}
        />
      )}

      {showProfileModal && currentUser && (
        <ProfileModal
          user={currentUser}
          singleUserMode={singleUserMode}
          inactiveUserPurgeDays={inactiveUserPurgeDays}
          appSettings={appSettings}
          initialTab={profileInitialTab}
          initialSubTab={profileInitialSubTab}
          initialOpenWizard={profileInitialOpenWizard}
          renderWorkspaceGmTrigger={(activeTab, activePrefTab) =>
            renderModalWorkspaceGmTrigger(
              activeTab === "preferences" && activePrefTab === "models"
                ? buildSettingsSectionActiveContext(
                    "user_model_settings",
                    "User Model & Memory Settings"
                  )
                : buildSettingsSectionActiveContext(
                    "profile_preferences",
                    "Profile Preferences"
                  )
            )
          }
          onClose={requestProfileClose}
          syncRevision={modalSync?.syncRevisions.profile}
          onAppearanceDirtyChange={setAppearanceDirty}
          onPreferencesDirtyChange={modalSync?.onProfileDirtyChange}
          onOpenImportModal={() => {
            setAppearanceDirty(false);
            setShowProfileModal(false);
            setShowThemeImportModal(true);
          }}
          onOpenAdminTab={
            setAdminInitialTab
              ? (tab) => {
                  setAppearanceDirty(false);
                  setShowProfileModal(false);
                  setAdminInitialOpenWizard?.(false);
                  setAdminInitialTab(tab);
                  setShowAdminModal(true);
                }
              : undefined
          }
          onUserUpdated={async (updated) => {
            setCurrentUser(updated);
            await refreshAuthStatus();
          }}
          onAccountReset={async () => {
            invalidateThemeCache();
            workspaceGm?.resetLocalHistory();
            await refreshThemes();
            await loadWorkspaceData();
          }}
          onDefaultsRestored={async () => {
            await loadWorkspaceData();
          }}
          onAccountDeleted={handleAccountDeleted}
        />
      )}

      {showThemeImportModal && (
        <ImportPreviewModal
          onClose={() => setShowThemeImportModal(false)}
          onImportSuccess={() => {
            void refreshThemes();
            void loadWorkspaceData();
          }}
          onOpenCharacterWizardWithDraft={(draft, autoWorld, preassignedId, mediaWarning) => {
            setWizardInitialDraft(draft);
            setWizardInitialWorldDraft(autoWorld ?? null);
            setWizardInitialPreassignedId(preassignedId || null);
            setWizardInitialMediaWarning?.(mediaWarning ?? null);
            setShowThemeImportModal(false);
            setShowCharWizard(true);
          }}
        />
      )}

      {showAdminModal && currentUser && currentUser.role === "admin" && (
        <AdminModal
          currentUser={currentUser}
          singleUserMode={singleUserMode}
          initialTab={adminInitialTab}
          initialOpenWizard={adminInitialOpenWizard}
          inactiveUserPurgeDays={inactiveUserPurgeDays}
          renderWorkspaceGmTrigger={(activeTab) =>
            renderModalWorkspaceGmTrigger(
              activeTab === "models" || activeTab === "providers"
                ? buildSettingsSectionActiveContext(
                    "global_models",
                    "Global Models & Chapter Defaults"
                  )
                : buildSettingsSectionActiveContext(
                    "server_policies",
                    "Server Access & Upload Policies"
                  )
            )
          }
          syncRevision={modalSync?.syncRevisions.admin}
          onDirtyChange={modalSync?.onAdminDirtyChange}
          onClose={closeAdminModal}
          onCurrentUserUpdated={async (updated) => {
            setCurrentUser(updated);
            await refreshAuthStatus();
          }}
          onAccountDeleted={async (deletedUserId) => {
            if (deletedUserId === currentUser.id) {
              await handleAccountDeleted();
            }
          }}
          onSettingsUpdated={(updated) => {
            setAppSettings(updated);
            void refreshAuthStatus();
            void api.getProfileModels().then(setProfileModels).catch(() => {});
            void workspaceGm?.refreshStatus(true);
          }}
          onMessagesUpdated={onMessagesUpdated}
        />
      )}

      {/* Full Notes Manager Modal */}
      {showNotesModal && (
        <NotesModal
          isOpen={showNotesModal}
          notes={notes}
          initialSelectedId={notesModalInitialId}
          contextTags={noteContextTags}
          activeCampaignName={bundle?.campaign?.name}
          activeWorldName={(campaignWorld || activeWorld)?.name}
          activeCharacterName={(campaignCharacter || activeCharacter)?.name}
          onDirtyChange={modalSync?.onNotesDirtyChange}
          renderWorkspaceGmTrigger={(selectedNote) =>
            renderModalWorkspaceGmTrigger(
              selectedNote
                ? {
                    kind: "note",
                    id: selectedNote.id,
                    label: selectedNote.title || "Untitled Note",
                  }
                : null
            )
          }
          onClose={() => {
            workspaceGm?.clearActiveContextIfMatch("note");
            setShowNotesModal(false);
            setNotesModalInitialId(undefined);
          }}
          onSaveNote={handleSaveNote}
          onDeleteNote={handleDeleteNote}
          onToggleStar={handleToggleNoteStar}
        />
      )}

      {showPersonaModal && (
        <PersonaEditorModal
          key={`${editingPersona?.id ?? "new"}:${modalSync?.syncRevisions.persona ?? 0}`}
          persona={editingPersona}
          isDefault={Boolean(editingPersona && activePersona?.id === editingPersona.id)}
          appSettings={appSettings}
          isAdmin={currentUser.role === "admin"}
          onDirtyChange={modalSync?.onPersonaDirtyChange}
          workspaceGmTrigger={renderModalWorkspaceGmTrigger(
            editingPersona
              ? {
                  kind: "persona",
                  id: editingPersona.id,
                  label: editingPersona.name,
                }
              : null
          )}
          onClose={() => {
            workspaceGm?.clearActiveContextIfMatch("persona", editingPersona?.id);
            setShowPersonaModal(false);
            setEditingPersona(null);
          }}
          onSetDefault={(p) => handleSetDefaultPersona(p)}
          onSaved={async (savedPersona, closeModal = true) => {
            const list = await api.listPersonas();
            setPersonas(list);
            if (!activePersona || activePersona.id === savedPersona.id) {
              handleSetDefaultPersona(savedPersona);
            }
            if (closeModal) {
              workspaceGm?.clearActiveContextIfMatch("persona", editingPersona?.id);
              setShowPersonaModal(false);
              setEditingPersona(null);
            } else {
              setEditingPersona(savedPersona);
            }
          }}
          onDeleted={async () => {
            const list = await api.listPersonas();
            setPersonas(list);
            const nextDef = list[0] ?? null;
            if (nextDef) {
              handleSetDefaultPersona(nextDef);
            } else {
              setActivePersona(null);
              try {
                localStorage.removeItem(DEFAULT_PERSONA_STORAGE_KEY);
              } catch {}
            }
            workspaceGm?.clearActiveContextIfMatch("persona", editingPersona?.id);
            setShowPersonaModal(false);
            setEditingPersona(null);
          }}
        />
      )}

      {showNewCampaignModal && (
        <NewCampaignModal
          worlds={worlds}
          characters={characters}
          personas={personas}
          initialWorldId={
            (newCampaignInitialWorldId &&
              worlds.find(
                (w) => w.id === newCampaignInitialWorldId && !w.pending_deletion
              )?.id) ??
            worlds.find((w) => w.id === activeWorld?.id && !w.pending_deletion)?.id ??
            worlds.find((w) => !w.pending_deletion)?.id
          }
          initialCharacterId={
            characters.find((c) => c.id === activeCharacter?.id && !c.pending_deletion)?.id ??
            characters.find((c) => !c.pending_deletion)?.id
          }
          initialPersonaId={
            personas.find((p) => p.id === activePersona?.id)?.id ?? personas[0]?.id
          }
          onClose={() => {
            setNewCampaignInitialWorldId?.(null);
            setShowNewCampaignModal(false);
          }}
          onSuggestMovementPlan={(worldId, payload) =>
            api.suggestWorldMovementPlan(worldId, payload)
          }
          onOpenPersonaModal={() => {
            setEditingPersona(null);
            setShowPersonaModal(true);
          }}
          onCreate={async (payload) => {
            const created = await api.createCampaign(payload);
            const allCamps = await api.listCampaigns();
            setCampaigns(allCamps);
            const w = worlds.find((item) => item.id === payload.world_id) ?? worlds[0];
            const primaryId = payload.focus_character_id || payload.character_id || payload.character_ids?.[0];
            const c = characters.find((item) => item.id === primaryId) ?? characters[0];
            const p = payload.persona_id
              ? personas.find((item) => item.id === payload.persona_id) ?? null
              : null;
            setNewCampaignInitialWorldId?.(null);
            setShowNewCampaignModal(false);
            onLaunchCampaign(created, w, c, p);
          }}
        />
      )}

      {seedUpdateTarget &&
        (seedUpdateTarget.kind === "world"
          ? seedUpdateTarget.world.seed_update
          : seedUpdateTarget.character.seed_update) && (
          <SeedUpdateModal
            entityKind={seedUpdateTarget.kind}
            entityName={
              seedUpdateTarget.kind === "world"
                ? seedUpdateTarget.world.name
                : seedUpdateTarget.character.name
            }
            seedUpdate={
              (seedUpdateTarget.kind === "world"
                ? seedUpdateTarget.world.seed_update
                : seedUpdateTarget.character.seed_update)!
            }
            busy={seedUpdateBusy}
            error={seedUpdateError}
            onConfirm={onConfirmSeedUpdate}
            onDismissVersion={onDismissSeedUpdate}
            onClose={() => {
              if (!seedUpdateBusy) {
                setSeedUpdateTarget(null);
              }
            }}
          />
        )}
    </>
  );
};
