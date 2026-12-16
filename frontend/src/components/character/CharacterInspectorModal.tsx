import React, { useEffect, useId, useRef, useState } from "react";
import {
  AlertTriangle, ArrowUpCircle, Brain, Check, Database, Eye, History,
  Image as ImageIcon, Loader2, MessageSquare, Package, Upload, User, Users, X,
} from "lucide-react";
import { api } from "../../api";
import { useModalDialog } from "../../hooks/useModalDialog";
import { useOverlayBackHandler } from "../../hooks/useOverlayBackHandler";
import { CharacterBaseTab, CharacterAppearanceTab, CharacterPersonalityTab, CharacterVoiceTab, CharacterUnsupportedTab, CharacterBaseData, CharacterAppearanceData, CharacterPersonalityData, CharacterVoiceData, appendLegacyBio, buildUnsupportedFieldsState, filterRemainingUnsupportedFields, mergeUniqueDistinctiveFeatures } from ".";
import type {
  AppSettings,
  CharacterDefaultRoutineSpec,
  CharacterRecord,
  CharacterVersionSummary,
  GalleryImage,
  ItemInstance,
  MemoryShard,
  PersonaLoreEntry,
  VoiceAnchor,
  WorldRecord,
} from "../../types";
import { normalizeItemList } from "../../types";
import {
  sanitizeDefaultRoutineForSave,
  sanitizeDefaultStartingLocationForSave,
  sanitizeInspectorItemsForSave,
  sanitizeInspectorLoreEntriesForSave,
  unlinkForeignArtifactsForWorld,
} from "./characterInspectorHelpers";
import { CharacterMemoriesTab } from "./CharacterMemoriesTab";
import { CharacterInventoryTab } from "./CharacterInventoryTab";
import { CharacterMediaTab } from "./CharacterMediaTab";
import { BASIC_EMOTIONS, cropToSquareBlob } from "./characterMediaUtils";

export { BASIC_EMOTIONS, cropToSquareBlob };

interface CharacterInspectorModalProps {
  character: CharacterRecord;
  worlds: WorldRecord[];
  appSettings?: AppSettings | null;
  isAdmin?: boolean;
  onClose: () => void;
  onSaved: (updated: CharacterRecord, closeModal?: boolean) => void;
  onRequestSeedUpdate?: (character: CharacterRecord) => void;
  workspaceGmTrigger?: React.ReactNode;
  onDirtyChange?: (dirty: boolean) => void;
}

type CharacterTab =
  | "base"
  | "appearance"
  | "personality"
  | "voice"
  | "memories"
  | "inventory"
  | "media"
  | "unsupported";

export const CharacterInspectorModal: React.FC<
  CharacterInspectorModalProps
> = ({
  character,
  worlds,
  appSettings = null,
  isAdmin = false,
  onClose,
  onSaved,
  onRequestSeedUpdate,
  workspaceGmTrigger,
  onDirtyChange,
}) => {
  const [activeTab, setActiveTab] = useState<CharacterTab>("base");
  const [name, setName] = useState(character.name);
  const [tagline, setTagline] = useState(character.tagline);
  const [worldId, setWorldId] = useState<string>(character.world_id ?? "");
  const [defaultStartingLocationId, setDefaultStartingLocationId] = useState<string>(
    character.default_starting_location_id ?? ""
  );
  const [defaultRoutine, setDefaultRoutine] = useState<CharacterDefaultRoutineSpec | null>(
    character.default_routine ?? null
  );
  const [characterBio, setCharacterBio] = useState(character.character_bio ?? "");
  const [species, setSpecies] = useState(character.species ?? "Human");
  const [sex, setSex] = useState(character.sex ?? "");
  const [pronouns, setPronouns] = useState(character.pronouns ?? "");
  const [age, setAge] = useState(character.age ?? "");
  const [ageIsSecret, setAgeIsSecret] = useState<boolean>(Boolean(character.age_is_secret));
  const [buildAndHeight, setBuildAndHeight] = useState(character.build_and_height ?? "");
  const [distinctiveFeatures, setDistinctiveFeatures] = useState<string[]>(
    character.distinctive_features ?? []
  );
  const [unsupportedFields, setUnsupportedFields] = useState<Record<string, unknown>>(() =>
    buildUnsupportedFieldsState(character)
  );
  const [stagedUnsupportedDeletes, setStagedUnsupportedDeletes] = useState<Set<string>>(
    () => new Set()
  );
  const [posture, setPosture] = useState(character.posture ?? "");
  const [mannerisms, setMannerisms] = useState<string[]>(
    character.mannerisms ?? []
  );
  const [visualAesthetic, setVisualAesthetic] = useState(
    character.visual_aesthetic ?? ""
  );
  const [personalityTraits, setPersonalityTraits] = useState<string[]>(
    character.personality_traits ?? []
  );
  const [corePersona, setCorePersona] = useState(character.core_persona);
  const [moralCode, setMoralCode] = useState<string[]>(
    character.moral_code ?? []
  );
  const [quirksFlaws, setQuirksFlaws] = useState<string[]>(
    character.quirks_flaws ?? []
  );
  const [communicationStyle, setCommunicationStyle] = useState<string[]>(
    character.communication_style ?? []
  );
  const [initialMessage, setInitialMessage] = useState(
    character.initial_message ?? ""
  );
  const [equipped, setEquipped] = useState<ItemInstance[]>(() =>
    normalizeItemList(character.equipped, false)
  );
  const [inventory, setInventory] = useState<ItemInstance[]>(() =>
    normalizeItemList(character.inventory, true)
  );
  const [baselinePsyche, setBaselinePsyche] = useState({ ...character.baseline_psyche });
  const [voiceAnchors, setVoiceAnchors] = useState<VoiceAnchor[]>(
    character.voice_anchors.map((v) => ({ ...v }))
  );
  const [memoryShards, setMemoryShards] = useState<MemoryShard[]>(
    character.memory_shards.map((m) => ({ ...m, keywords: [...m.keywords] }))
  );
  const [loreEntries, setLoreEntries] = useState<PersonaLoreEntry[]>(
    (character.lore_entries ?? []).map((l) => ({
      ...l,
      trigger_keywords: [...(l.trigger_keywords ?? [])],
    }))
  );

  const [tags, setTags] = useState<string[]>(character.tags ?? []);
  const [addressAliases, setAddressAliases] = useState<string[]>(character.address_aliases ?? []);
  const [creator, setCreator] = useState<string>(character.creator ?? "");
  const [creatorNotes, setCreatorNotes] = useState<string>(character.creator_notes ?? "");
  const [version, setVersion] = useState<number>(character.version ?? 1);

  const [portraits, setPortraits] = useState<Record<string, string>>(
    character.portraits ?? {}
  );
  const [gallery, setGallery] = useState<GalleryImage[]>(
    character.gallery ?? []
  );
  // Version history state
  const [latestCharacter, setLatestCharacter] = useState<CharacterRecord>(character);
  const [characterId, setCharacterId] = useState<string>(character.id);
  const [versions, setVersions] = useState<CharacterVersionSummary[]>([]);
  const [selectedVersion, setSelectedVersion] = useState<number>(character.version ?? 1);
  const [viewingHistory, setViewingHistory] = useState<boolean>(false);
  const [historicalData, setHistoricalData] = useState<CharacterRecord | null>(null);
  const [loadingVersion, setLoadingVersion] = useState<boolean>(false);
  const [restoringVersion, setRestoringVersion] = useState<boolean>(false);

  const [isDirty, setIsDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [exportingChar, setExportingChar] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const effectiveDirty = isDirty || viewingHistory;
  const onDirtyChangeRef = useRef(onDirtyChange);
  onDirtyChangeRef.current = onDirtyChange;
  useEffect(() => { onDirtyChangeRef.current?.(effectiveDirty); }, [effectiveDirty]);
  useEffect(() => () => { onDirtyChangeRef.current?.(false); }, []);

  const { requestClose } = useOverlayBackHandler({
    id: "character-inspector",
    isOpen: true,
    isDirty: isDirty && !viewingHistory,
    onClose,
    guard: {
      title: "Discard unsaved character changes?",
      message:
        "You have unsaved edits to this character. Discard them and return?",
      confirmLabel: "Discard",
      cancelLabel: "Stay",
    },
  });

  const dialogRef = useRef<HTMLDivElement | null>(null);
  const titleId = useId();
  useModalDialog({
    isOpen: true,
    onClose: requestClose,
    disableEscape: saving, allowCompanion: true,
    dialogRef,
  });

  useEffect(() => {
    setLatestCharacter(character);
    setCharacterId(character.id);
  }, [character]);

  const handleExportCharacter = async () => {
    setExportingChar(true);
    try {
      const includeWorld = latestCharacter.world_id ? window.confirm("Include associated world in this export package?") : false;
      await api.exportCharacter(characterId, includeWorld);
    } catch (err: any) {
      setError(err?.message || String(err));
    } finally {
      setExportingChar(false);
    }
  };

  useEffect(() => {
    api.listCharacterVersions(characterId)
      .then((res) => {
        setVersions(res);
      })
      .catch((err) => console.warn("Failed to load versions", err));
  }, [characterId]);

  const applyCharacterSnapshotFields = (
    snap: CharacterRecord,
    fallbackMedia?: { portraits: Record<string, string>; gallery: GalleryImage[] }
  ) => {
    setName(snap.name);
    setTagline(snap.tagline);
    setWorldId(snap.world_id ?? "");
    setDefaultStartingLocationId(snap.default_starting_location_id ?? "");
    setDefaultRoutine(snap.default_routine ?? null);
    setCharacterBio(snap.character_bio ?? "");
    setSpecies(snap.species ?? "Human");
    setSex(snap.sex ?? "");
    setPronouns(snap.pronouns ?? "");
    setAge(snap.age ?? "");
    setAgeIsSecret(Boolean(snap.age_is_secret));
    setBuildAndHeight(snap.build_and_height ?? "");
    setDistinctiveFeatures(snap.distinctive_features ?? []);
    const nextUnsupported = buildUnsupportedFieldsState(snap);
    setUnsupportedFields(nextUnsupported);
    setStagedUnsupportedDeletes(new Set());
    if (activeTab === "unsupported" && Object.keys(nextUnsupported).length === 0) {
      setActiveTab("base");
    }
    setPosture(snap.posture ?? "");
    setMannerisms(snap.mannerisms ?? []);
    setVisualAesthetic(snap.visual_aesthetic ?? "");
    setPersonalityTraits(snap.personality_traits ?? []);
    setCorePersona(snap.core_persona);
    setMoralCode(snap.moral_code ?? []);
    setQuirksFlaws(snap.quirks_flaws ?? []);
    setCommunicationStyle(snap.communication_style ?? []);
    setInitialMessage(snap.initial_message ?? "");
    setEquipped(normalizeItemList(snap.equipped, false));
    setInventory(normalizeItemList(snap.inventory, true));
    setBaselinePsyche({ ...snap.baseline_psyche });
    setVoiceAnchors(snap.voice_anchors.map((v) => ({ ...v })));
    setMemoryShards(snap.memory_shards.map((m) => ({ ...m, keywords: [...m.keywords] })));
    setLoreEntries(
      (snap.lore_entries ?? []).map((l) => ({
        ...l,
        trigger_keywords: [...(l.trigger_keywords ?? [])],
      }))
    );
    setTags(snap.tags ?? []);
    setAddressAliases(snap.address_aliases ?? []);
    setCreator(snap.creator ?? "");
    setCreatorNotes(snap.creator_notes ?? "");
    setPortraits(snap.portraits ?? fallbackMedia?.portraits ?? {});
    setGallery(snap.gallery ?? fallbackMedia?.gallery ?? []);
  };

  const handleSelectVersion = async (targetVer: number) => {
    if (isDirty) {
      if (!window.confirm("You have unsaved changes. Discard them to inspect a different version?")) {
        return;
      }
    }

    if (targetVer === version) {
      setViewingHistory(false);
      setSelectedVersion(version);
      setHistoricalData(null);
      setIsDirty(false);
      applyCharacterSnapshotFields(latestCharacter);
      return;
    }

    setLoadingVersion(true);
    setError(null);
    try {
      const snap = await api.getCharacterVersion(characterId, targetVer);
      setHistoricalData(snap);
      setSelectedVersion(targetVer);
      setViewingHistory(true);
      setIsDirty(false);
      applyCharacterSnapshotFields(snap, {
        portraits: latestCharacter.portraits ?? {},
        gallery: latestCharacter.gallery ?? [],
      });
    } catch (err) {
      setError(`Failed to fetch version ${targetVer}: ${String(err)}`);
    } finally {
      setLoadingVersion(false);
    }
  };

  const handleExitHistory = () => {
    handleSelectVersion(version);
  };

  const handleRestoreHistoricalVersion = async () => {
    if (!historicalData) return;
    const targetVer = historicalData.version;
    setRestoringVersion(true);
    setError(null);
    try {
      const updated = await api.restoreCharacterVersion(characterId, targetVer);
      setLatestCharacter(updated);
      setCharacterId(updated.id);
      setVersion(updated.version);
      setSelectedVersion(updated.version);
      setViewingHistory(false);
      setHistoricalData(null);
      setIsDirty(false);
      applyCharacterSnapshotFields(updated);

      const nextVersions = await api.listCharacterVersions(updated.id);
      setVersions(nextVersions);

      onSaved(updated, false);
    } catch (err: any) {
      setError(err?.message || `Failed to restore version ${targetVer}: ${String(err)}`);
    } finally {
      setRestoringVersion(false);
    }
  };

  const markDirty = () => {
    if (!isDirty) setIsDirty(true);
  };

  const selectedWorldObj = worlds.find((w) => w.id === worldId);
  const selectedWorldArtifacts = (selectedWorldObj?.lore_nodes ?? []).filter(
    (ln) => ln.category === "artifact" && !ln.location_id
  );
  const selectedWorldArtifactIds = new Set(selectedWorldArtifacts.map((ln) => ln.id));
  const selectedWorldArtifactTitleMap = new Map(
    selectedWorldArtifacts.map((ln) => [ln.id, ln.title])
  );

  const handleSave = async () => {
    setSaving(true);
    setError(null);
    try {
      const cleanEquipped = sanitizeInspectorItemsForSave(equipped, selectedWorldArtifactIds, selectedWorldObj ?? null);
      const cleanInventory = sanitizeInspectorItemsForSave(inventory, selectedWorldArtifactIds, selectedWorldObj ?? null);
      const remainingUnsupported = filterRemainingUnsupportedFields(
        unsupportedFields,
        stagedUnsupportedDeletes
      );
      const updated = await api.updateCharacter(characterId, {
        name: name.trim() || latestCharacter.name,
        tagline: tagline.trim(),
        character_bio: characterBio.trim(),
        physical_appearance: "",
        species: species.trim() || "Human",
        sex: sex.trim(),
        pronouns: pronouns.trim(),
        age: age.trim(),
        age_is_secret: ageIsSecret,
        build_and_height: buildAndHeight.trim(),
        distinctive_features: distinctiveFeatures,
        posture: posture.trim(),
        mannerisms: mannerisms.map((m) => m.trim()).filter(Boolean),
        modifications: [],
        visual_aesthetic: visualAesthetic.trim(),
        personality_traits: personalityTraits,
        core_persona: corePersona.trim(),
        moral_code: moralCode,
        quirks_flaws: quirksFlaws,
        communication_style: communicationStyle,
        initial_message: initialMessage.trim(),
        equipped: cleanEquipped,
        inventory: cleanInventory,
        voice_anchors: voiceAnchors,
        baseline_psyche: baselinePsyche,
        memory_shards: memoryShards,
        lore_entries: sanitizeInspectorLoreEntriesForSave(loreEntries),
        tags: tags,
        address_aliases: addressAliases,
        creator: creator.trim(),
        creator_notes: creatorNotes.trim(),
        portraits: portraits,
        gallery: gallery,
        world_id: worldId || null,
        default_starting_location_id: sanitizeDefaultStartingLocationForSave(
          defaultStartingLocationId,
          selectedWorldObj,
          { allowAnyWorldLocation: character.character_scope === "world_bundled" }
        ),
        default_routine: sanitizeDefaultRoutineForSave(defaultRoutine, selectedWorldObj),
        unsupported_fields: remainingUnsupported,
      });
      setLatestCharacter(updated);
      setCharacterId(updated.id);
      setDefaultStartingLocationId(updated.default_starting_location_id ?? "");
      setDefaultRoutine(updated.default_routine ?? null);
      setPortraits(updated.portraits ?? {});
      setGallery(updated.gallery ?? []);
      setEquipped(normalizeItemList(updated.equipped, false));
      setInventory(normalizeItemList(updated.inventory, true));
      setAgeIsSecret(Boolean(updated.age_is_secret));
      setLoreEntries(updated.lore_entries ?? []);
      const nextUnsupported = buildUnsupportedFieldsState(updated);
      setUnsupportedFields(nextUnsupported);
      setStagedUnsupportedDeletes(new Set());
      if (activeTab === "unsupported" && Object.keys(nextUnsupported).length === 0) {
        setActiveTab("base");
      }
      setVersion(updated.version);
      setSelectedVersion(updated.version);
      setIsDirty(false);
      api.listCharacterVersions(updated.id).then(setVersions).catch(() => {});
      onSaved(updated, true);
    } catch (err) {
      setError(String(err));
    } finally {
      setSaving(false);
    }
  };

  const handleBaseChange = (updated: Partial<CharacterBaseData>) => {
    markDirty();
    if (updated.name !== undefined) setName(updated.name);
    if (updated.tagline !== undefined) setTagline(updated.tagline);
    if (updated.character_bio !== undefined) {
      setCharacterBio(updated.character_bio);
    }
    if (updated.species !== undefined) setSpecies(updated.species);
    if (updated.sex !== undefined) setSex(updated.sex);
    if (updated.pronouns !== undefined) setPronouns(updated.pronouns);
    if (updated.age !== undefined) setAge(updated.age);
    if (updated.age_is_secret !== undefined) setAgeIsSecret(updated.age_is_secret);
    if (updated.initial_message !== undefined) setInitialMessage(updated.initial_message);
    if (updated.creator !== undefined) setCreator(updated.creator);
    if (updated.creator_notes !== undefined) setCreatorNotes(updated.creator_notes);
    if (updated.tags !== undefined) setTags(updated.tags);
    if (updated.address_aliases !== undefined) setAddressAliases(updated.address_aliases);
    if (updated.default_starting_location_id !== undefined) {
      setDefaultStartingLocationId(updated.default_starting_location_id ?? "");
    }
    if (updated.default_routine !== undefined) {
      setDefaultRoutine(updated.default_routine ?? null);
    }
    if (updated.world_id !== undefined) {
      const nextWorldId = updated.world_id;
      const nextWorld = worlds.find((w) => w.id === nextWorldId);
      setWorldId(nextWorldId ?? "");
      if ((nextWorldId ?? "") !== worldId || updated.default_starting_location_id === null) {
        setDefaultStartingLocationId("");
      }
      if ((nextWorldId ?? "") !== worldId || updated.default_routine === null) {
        setDefaultRoutine(null);
      }
      setEquipped((prev) => unlinkForeignArtifactsForWorld(prev, nextWorld));
      setInventory((prev) => unlinkForeignArtifactsForWorld(prev, nextWorld));
    }
  };

  const handleAppearanceChange = (updated: Partial<CharacterAppearanceData>) => {
    markDirty();
    if (updated.character_bio !== undefined) setCharacterBio(updated.character_bio);
    if (updated.build_and_height !== undefined) setBuildAndHeight(updated.build_and_height);
    if (updated.distinctive_features !== undefined) setDistinctiveFeatures(updated.distinctive_features);
    if (updated.posture !== undefined) setPosture(updated.posture);
    if (updated.mannerisms !== undefined) setMannerisms(updated.mannerisms);
    if (updated.visual_aesthetic !== undefined) setVisualAesthetic(updated.visual_aesthetic);
  };

  const handleStageUnsupportedDelete = (key: string) => {
    markDirty();
    setStagedUnsupportedDeletes((prev) => {
      const next = new Set(prev);
      next.add(key);
      return next;
    });
  };

  const handleUndoUnsupportedDelete = (key: string) => {
    setStagedUnsupportedDeletes((prev) => {
      const next = new Set(prev);
      next.delete(key);
      return next;
    });
  };

  const handleCopyLegacyPhysicalToBio = (text: string, deleteAfter: boolean) => {
    markDirty();
    setCharacterBio((prev) => appendLegacyBio(prev, text));
    if (deleteAfter) {
      setStagedUnsupportedDeletes((prev) => {
        const next = new Set(prev);
        next.add("physical_appearance");
        return next;
      });
    }
  };

  const handleMoveLegacyModificationsToFeatures = (mods: unknown) => {
    markDirty();
    setDistinctiveFeatures((prev) => mergeUniqueDistinctiveFeatures(prev, mods));
    setStagedUnsupportedDeletes((prev) => {
      const next = new Set(prev);
      next.add("modifications");
      return next;
    });
  };

  const unsupportedKeys = Object.keys(unsupportedFields);
  const remainingUnsupportedCount = unsupportedKeys.filter(
    (k) => !stagedUnsupportedDeletes.has(k)
  ).length;
  const hasUnsupportedTab = unsupportedKeys.length > 0;

  const handlePersonalityChange = (updated: Partial<CharacterPersonalityData>) => {
    markDirty();
    if (updated.personality_traits !== undefined) setPersonalityTraits(updated.personality_traits);
    if (updated.core_persona !== undefined) setCorePersona(updated.core_persona);
    if (updated.moral_code !== undefined) setMoralCode(updated.moral_code);
    if (updated.quirks_flaws !== undefined) setQuirksFlaws(updated.quirks_flaws);
    if (updated.baseline_psyche !== undefined) setBaselinePsyche(updated.baseline_psyche);
  };

  const handleVoiceChange = (updated: Partial<CharacterVoiceData>) => {
    markDirty();
    if (updated.communication_style !== undefined) setCommunicationStyle(updated.communication_style);
    if (updated.voice_anchors !== undefined) setVoiceAnchors(updated.voice_anchors);
  };

  return (
    <div className="modal-backdrop" onClick={requestClose}>
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        className="modal-panel modal-panel--sheet"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="modal-header">
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <span id={titleId} style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <Users size={18} color="var(--accent-amber)" />
              Character Sheet
            </span>
            <span
              style={{
                fontSize: "0.72rem",
                background: "rgba(245, 158, 11, 0.15)",
                color: "var(--accent-amber)",
                padding: "2px 7px",
                borderRadius: 4,
                fontWeight: 600,
              }}
            >
              v{viewingHistory && historicalData ? historicalData.version : version}
            </span>
            {versions.length > 1 && (
              <div style={{ display: "flex", alignItems: "center", gap: 5 }}>
                <History size={13} color="var(--text-muted)" />
                <select
                  className="field-select"
                  style={{
                    padding: "2px 8px",
                    fontSize: "0.72rem",
                    height: "auto",
                    width: "auto",
                  }}
                  value={selectedVersion}
                  disabled={loadingVersion || restoringVersion}
                  onChange={(e) => handleSelectVersion(Number(e.target.value))}
                >
                  {versions.map((v) => (
                    <option key={v.version} value={v.version}>
                      v{v.version} {v.version === version ? "(Active)" : `(${new Date(v.created_at).toLocaleDateString()})`}
                    </option>
                  ))}
                </select>
              </div>
            )}
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
            {workspaceGmTrigger}
            <button type="button" className="btn" onClick={requestClose} aria-label="Close modal">
              <X size={15} />
            </button>
          </div>
        </div>

        {!viewingHistory &&
          character.seed_update?.update_available &&
          onRequestSeedUpdate && (
            <div
              className={`seed-update-banner ${
                character.seed_update.is_dismissed ? "is-skipped" : "is-amber"
              }`}
              role="region"
              aria-label="Character seed update"
            >
              <div className="seed-update-banner-main">
                <ArrowUpCircle
                  size={15}
                  color={
                    character.seed_update.is_dismissed
                      ? "var(--text-muted)"
                      : "var(--accent-amber)"
                  }
                />
                {character.seed_update.is_dismissed ? (
                  <span>
                    Built-in seed v{character.seed_update.latest_version} available
                    (skipped)
                  </span>
                ) : (
                  <span>
                    <strong>
                      Update available (v{character.seed_update.current_version} → v
                      {character.seed_update.latest_version})
                    </strong>
                    {character.seed_update.changelog
                      ? ` — ${character.seed_update.changelog}`
                      : ""}
                  </span>
                )}
              </div>
              <button
                type="button"
                className={`btn btn-sm ${
                  character.seed_update.is_dismissed ? "" : "btn-amber"
                }`}
                onClick={() => onRequestSeedUpdate(character)}
              >
                {character.seed_update.is_dismissed ? "Review Update" : "Update"}
              </button>
            </div>
          )}

        {viewingHistory && historicalData && (
          <div
            style={{
              background: "rgba(59, 130, 246, 0.12)",
              border: "1px solid rgba(59, 130, 246, 0.3)",
              margin: "12px 16px 0",
              padding: "8px 12px",
              borderRadius: 6,
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              fontSize: "0.78rem",
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <History size={15} color="#60a5fa" />
              <span>
                Viewing historical <strong>Version {historicalData.version}</strong> (Read Only)
              </span>
            </div>
            <div style={{ display: "flex", gap: 8 }}>
              <button
                type="button"
                className="btn"
                style={{ fontSize: "0.72rem", padding: "3px 8px" }}
                disabled={restoringVersion}
                onClick={handleExitHistory}
              >
                Back to Active (v{version})
              </button>
              <button
                type="button"
                className="btn btn-amber"
                style={{ fontSize: "0.72rem", padding: "3px 8px", display: "inline-flex", alignItems: "center", gap: 5 }}
                disabled={restoringVersion}
                onClick={handleRestoreHistoricalVersion}
              >
                {restoringVersion ? (
                  <>
                    <Loader2 size={12} className="spin" /> Activating...
                  </>
                ) : (
                  "Set as Active"
                )}
              </button>
            </div>
          </div>
        )}

        <div className="modal-tabs" role="tablist">
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "base"}
            className={`modal-tab-btn ${activeTab === "base" ? "active" : ""}`}
            onClick={() => setActiveTab("base")}
          >
            <User size={14} />
            <span>Base</span>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "appearance"}
            className={`modal-tab-btn ${activeTab === "appearance" ? "active" : ""}`}
            onClick={() => setActiveTab("appearance")}
          >
            <Eye size={14} />
            <span>Appearance</span>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "personality"}
            className={`modal-tab-btn ${activeTab === "personality" ? "active" : ""}`}
            onClick={() => setActiveTab("personality")}
          >
            <Brain size={14} />
            <span>Personality</span>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "voice"}
            className={`modal-tab-btn ${activeTab === "voice" ? "active" : ""}`}
            onClick={() => setActiveTab("voice")}
          >
            <MessageSquare size={14} />
            <span>Voice & Dialogue</span>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "memories"}
            className={`modal-tab-btn ${activeTab === "memories" ? "active" : ""}`}
            onClick={() => setActiveTab("memories")}
          >
            <Database size={14} />
            <span>Memories</span>
            <span className="modal-tab-badge">{memoryShards.length + loreEntries.length}</span>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "inventory"}
            className={`modal-tab-btn ${activeTab === "inventory" ? "active" : ""}`}
            onClick={() => setActiveTab("inventory")}
          >
            <Package size={14} />
            <span>Inventory</span>
            <span className="modal-tab-badge">{equipped.length + inventory.length}</span>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "media"}
            className={`modal-tab-btn ${activeTab === "media" ? "active" : ""}`}
            onClick={() => setActiveTab("media")}
          >
            <ImageIcon size={14} />
            <span>Media</span>
            <span className="modal-tab-badge">
              {Object.keys(portraits).length + gallery.length}
            </span>
          </button>
          {hasUnsupportedTab && (
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === "unsupported"}
              className={`modal-tab-btn ${activeTab === "unsupported" ? "active" : ""}`}
              onClick={() => setActiveTab("unsupported")}
              style={{ color: activeTab === "unsupported" ? "var(--accent-amber)" : "var(--accent-amber)" }}
            >
              <AlertTriangle size={14} />
              <span>Unsupported</span>
              <span className="modal-tab-badge">{remainingUnsupportedCount}</span>
            </button>
          )}
        </div>

        <div className="modal-body">
          {/* Base Tab */}
          <div style={{ display: activeTab === "base" ? "flex" : "none", flexDirection: "column", gap: 14 }}>
            <div style={{ fontSize: "0.76rem", color: "var(--text-secondary)", background: "var(--bg-card)", padding: "8px 12px", borderRadius: 6, border: "1px solid var(--border-subtle)" }}>
              Click on any field below to edit it. Active campaigns using this
              character remain pinned to their original snapshot automatically.
            </div>
            <CharacterBaseTab
              characterId={characterId}
              data={{
                name, tagline, character_scope: character.character_scope, world_id: worldId,
                default_starting_location_id: defaultStartingLocationId || null,
                default_routine: defaultRoutine, address_aliases: addressAliases,
                character_bio: characterBio, species, sex, pronouns, age, age_is_secret: ageIsSecret,
                initial_message: initialMessage, creator, creator_notes: creatorNotes, tags,
              }}
              onChange={handleBaseChange} readOnly={viewingHistory} worlds={worlds}
            />
          </div>
          <div style={{ display: activeTab === "appearance" ? "flex" : "none", flexDirection: "column", gap: 14 }}>
            <CharacterAppearanceTab
              data={{ character_bio: characterBio, build_and_height: buildAndHeight, distinctive_features: distinctiveFeatures, posture, mannerisms, visual_aesthetic: visualAesthetic }}
              onChange={handleAppearanceChange} readOnly={viewingHistory}
            />
          </div>
          <div style={{ display: activeTab === "personality" ? "flex" : "none", flexDirection: "column", gap: 14 }}>
            <CharacterPersonalityTab
              data={{ personality_traits: personalityTraits, core_persona: corePersona, moral_code: moralCode, quirks_flaws: quirksFlaws, baseline_psyche: baselinePsyche }}
              onChange={handlePersonalityChange} readOnly={viewingHistory}
            />
          </div>
          <div style={{ display: activeTab === "voice" ? "flex" : "none", flexDirection: "column", gap: 14 }}>
            <CharacterVoiceTab
              data={{ communication_style: communicationStyle, voice_anchors: voiceAnchors }}
              onChange={handleVoiceChange} readOnly={viewingHistory}
            />
          </div>
          <CharacterMemoriesTab
            isActive={activeTab === "memories"}
            memoryShards={memoryShards}
            loreEntries={loreEntries}
            viewingHistory={viewingHistory}
            markDirty={markDirty}
            setMemoryShards={setMemoryShards}
            setLoreEntries={setLoreEntries}
          />
          <CharacterInventoryTab
            isActive={activeTab === "inventory"}
            equipped={equipped}
            setEquipped={setEquipped}
            inventory={inventory}
            setInventory={setInventory}
            worldId={worldId}
            selectedWorld={selectedWorldObj ?? null}
            selectedWorldArtifacts={selectedWorldArtifacts}
            selectedWorldArtifactTitleMap={selectedWorldArtifactTitleMap}
            viewingHistory={viewingHistory}
            markDirty={markDirty}
          />

          <CharacterMediaTab
            isActive={activeTab === "media"}
            characterId={characterId}
            latestCharacter={latestCharacter}
            setLatestCharacter={setLatestCharacter}
            setCharacterId={setCharacterId}
            portraits={portraits}
            gallery={gallery}
            setPortraits={setPortraits}
            setGallery={setGallery}
            viewingHistory={viewingHistory}
            appSettings={appSettings}
            isAdmin={isAdmin}
            onSaved={onSaved}
          />

          {hasUnsupportedTab && (
            <CharacterUnsupportedTab
              isActive={activeTab === "unsupported"}
              unsupportedFields={unsupportedFields}
              stagedDeletes={stagedUnsupportedDeletes}
              characterBio={characterBio}
              readOnly={viewingHistory}
              onStageDelete={handleStageUnsupportedDelete}
              onUndoDelete={handleUndoUnsupportedDelete}
              onCopyLegacyPhysicalToBio={handleCopyLegacyPhysicalToBio}
              onMoveLegacyModificationsToFeatures={handleMoveLegacyModificationsToFeatures}
            />
          )}

          {error && <div style={{ color: "#fda4af" }}>{error}</div>}
        </div>

        <div className="modal-footer">
          <div style={{ fontSize: "0.75rem", color: "var(--text-secondary)" }}>
            {viewingHistory
              ? `Viewing historical Version ${selectedVersion} (Read-Only). Use "Set as Active" at top to activate.`
              : isDirty
              ? "Unsaved edits ready. Saving increments character version."
              : "Click any field above to edit."}
          </div>
          <div style={{ display: "flex", gap: 10 }}>
            <button
              type="button"
              className="btn"
              disabled={exportingChar}
              onClick={handleExportCharacter}
              title="Export this character as a .zcc package"
              style={{ display: "flex", alignItems: "center", gap: 6 }}
            >
              <Upload size={14} color="var(--accent-cyan)" />
              {exportingChar ? "Exporting..." : "Export (.zcc)"}
            </button>
            <button type="button" className="btn" onClick={requestClose}>
              {isDirty ? "Cancel" : "Close"}
            </button>
            {!viewingHistory && isDirty && (
              <button
                type="button"
                className="btn btn-amber"
                disabled={saving}
                onClick={handleSave}
              >
                <Check size={14} />
                {saving ? "Saving..." : "Save Changes"}
              </button>
            )}
          </div>
        </div>

      </div>
    </div>
  );
};
