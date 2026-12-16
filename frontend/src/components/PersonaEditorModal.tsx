import React, { useEffect, useId, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  Check,
  ChevronDown,
  ChevronUp,
  Cpu,
  Eye,
  EyeOff,
  FileText,
  Image as ImageIcon,
  Lock,
  Package,
  Plus,
  Trash2,
  User,
  UserCheck,
  X,
} from "lucide-react";
import { api } from "../api";
import { useModalDialog } from "../hooks/useModalDialog";
import { useOverlayBackHandler } from "../hooks/useOverlayBackHandler";
import {
  AppSettings,
  GalleryImage,
  PersonaAutonomousProfile,
  PersonaCreatePayload,
  PersonaItemInstance,
  PersonaLoreEntry,
  PersonaRecord,
  hasMinimumAutonomousProfile,
} from "../types";
import {
  DEPRECATED_PERSONA_KEYS,
  appendLegacyText,
  buildPersonaUnsupportedFieldsState,
  filterRemainingUnsupportedFields,
} from "../utils/unsupportedFields";
import { PersonaMediaTab } from "./PersonaMediaTab";
import { TagChipsInput } from "./TagChipsInput";
import { PersonaAppearanceTab } from "./persona/PersonaAppearanceTab";
import { PersonaAutonomousProfileTab } from "./persona/PersonaAutonomousProfileTab";
import {
  cleanPersonaItemsForSave,
  cleanPersonaLoreForSave,
  sanitizeAutonomousProfileForSave,
} from "./persona/personaEditorHelpers";
import { UnsupportedFieldsTab } from "./shared/UnsupportedFieldsTab";

export type PersonaTab = "base" | "appearance" | "media" | "lore" | "inventory" | "autonomous" | "unsupported";

interface PersonaEditorModalProps {
  persona?: PersonaRecord | null;
  isDefault?: boolean;
  appSettings?: AppSettings | null;
  isAdmin?: boolean;
  onClose: () => void;
  onSaved: (persona: PersonaRecord, closeModal?: boolean) => void;
  onDeleted?: (personaId: string) => Promise<void> | void;
  onSetDefault?: (persona: PersonaRecord) => void;
  workspaceGmTrigger?: React.ReactNode;
  onDirtyChange?: (dirty: boolean) => void;
}

export const PersonaEditorModal: React.FC<PersonaEditorModalProps> = ({
  persona,
  isDefault = false,
  appSettings = null,
  isAdmin = false,
  onClose,
  onSaved,
  onDeleted,
  onSetDefault,
  workspaceGmTrigger,
  onDirtyChange,
}) => {
  const isDefaultPersonaRecord = Boolean(
    persona?.id?.startsWith("persona_default_") || persona?.id === "persona_default_user"
  );
  const [clonedMode, setClonedMode] = useState(false);
  const isReadOnly = isDefaultPersonaRecord && !clonedMode;
  const isEditing = Boolean(persona) && !clonedMode;
  const [activeTab, setActiveTab] = useState<PersonaTab>("base");
  const [name, setName] = useState(persona?.name ?? "");
  const [tagline, setTagline] = useState(persona?.tagline ?? "");
  const [species, setSpecies] = useState(persona?.species ?? "Human");
  const [age, setAge] = useState(persona?.age ?? "");
  const [ageIsSecret, setAgeIsSecret] = useState(persona?.age_is_secret ?? true);
  const [sex, setSex] = useState(persona?.sex ?? "");
  const [pronouns, setPronouns] = useState(persona?.pronouns ?? "");
  const [personaBio, setPersonaBio] = useState(persona?.persona_bio ?? "");
  const [tags, setTags] = useState<string[]>(persona?.tags ?? []);
  const [buildAndHeight, setBuildAndHeight] = useState(persona?.build_and_height ?? "");
  const [portraitUrl, setPortraitUrl] = useState<string | null>(persona?.portrait_url ?? null);
  const [gallery, setGallery] = useState<GalleryImage[]>(() =>
    persona?.gallery ? structuredClone(persona.gallery) : []
  );
  const unsupportedFields = useMemo(
    () => (persona ? buildPersonaUnsupportedFieldsState(persona) : {}),
    [persona]
  );
  const unsupportedKeysCount = Object.keys(unsupportedFields).length;
  const [stagedUnsupportedDeletes, setStagedUnsupportedDeletes] = useState<Set<string>>(
    () => new Set()
  );
  const [distinctiveFeatures, setDistinctiveFeatures] = useState<string[]>(
    persona?.distinctive_features ?? []
  );

  // Lore / Secrets Tab Fields
  const [loreEntries, setLoreEntries] = useState<PersonaLoreEntry[]>(() =>
    persona?.lore_entries ? structuredClone(persona.lore_entries) : []
  );

  // Inventory Tab Fields
  const [equipped, setEquipped] = useState<PersonaItemInstance[]>(() =>
    persona?.equipped ? structuredClone(persona.equipped) : []
  );
  const [inventory, setInventory] = useState<PersonaItemInstance[]>(() =>
    persona?.inventory ? structuredClone(persona.inventory) : []
  );
  const [expandedItemKey, setExpandedItemKey] = useState<string | null>(null);
  const [autonomousProfile, setAutonomousProfile] = useState<PersonaAutonomousProfile | null>(() =>
    persona?.autonomous_profile ? structuredClone(persona.autonomous_profile) : null
  );
  const [isDraftingAutonomous, setIsDraftingAutonomous] = useState(false);
  const [autonomousDraftError, setAutonomousDraftError] = useState<string | null>(null);

  const [saving, setSaving] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const currentSnapshot = useMemo(
    () =>
      JSON.stringify({
        name,
        tagline,
        species,
        age,
        ageIsSecret,
        sex,
        pronouns,
        personaBio,
        tags,
        buildAndHeight,
        distinctiveFeatures,
        loreEntries,
        equipped,
        inventory,
        autonomousProfile,
        stagedUnsupportedDeletes: Array.from(stagedUnsupportedDeletes).sort(),
      }),
    [
      name,
      tagline,
      species,
      age,
      ageIsSecret,
      sex,
      pronouns,
      personaBio,
      tags,
      buildAndHeight,
      distinctiveFeatures,
      loreEntries,
      equipped,
      inventory,
      autonomousProfile,
      stagedUnsupportedDeletes,
    ]
  );

  const baselineSnapshotRef = useRef<string | null>(null);
  const personaIdKey = persona?.id ?? null;
  const lastPersonaIdRef = useRef<string | null | undefined>(personaIdKey);
  if (baselineSnapshotRef.current === null || lastPersonaIdRef.current !== personaIdKey) {
    baselineSnapshotRef.current = currentSnapshot;
    lastPersonaIdRef.current = personaIdKey;
  }
  const latestSnapshotRef = useRef(currentSnapshot);
  latestSnapshotRef.current = currentSnapshot;
  useEffect(() => {
    baselineSnapshotRef.current = latestSnapshotRef.current;
    lastPersonaIdRef.current = personaIdKey;
  }, [personaIdKey]);

  const isDirty =
    !isReadOnly &&
    (clonedMode || currentSnapshot !== baselineSnapshotRef.current);

  const onDirtyChangeRef = useRef(onDirtyChange);
  onDirtyChangeRef.current = onDirtyChange;
  useEffect(() => {
    onDirtyChangeRef.current?.(isDirty);
  }, [isDirty]);
  useEffect(() => () => {
    onDirtyChangeRef.current?.(false);
  }, []);

  const { requestClose } = useOverlayBackHandler({
    id: "persona-editor",
    isOpen: true,
    priority: 5,
    isDirty,
    onClose,
    guard: {
      title: "Discard unsaved persona changes?",
      message:
        "You have unsaved edits to this persona. Discard them and return?",
      confirmLabel: "Discard",
      cancelLabel: "Stay",
    },
  });

  const dialogRef = useRef<HTMLDivElement | null>(null);
  const titleId = useId();
  useModalDialog({
    isOpen: true,
    onClose: requestClose,
    disableEscape: saving || deleting,
    dialogRef,
  });

  // Shortcut pills for quick demographic & height selection
  const speciesShortcuts = ["Human", "Cyborg", "Android", "Replicant", "Elf", "Synth"];
  const ageShortcuts = ["Unknown", "Ageless", "Early 20s", "Mid 30s"];
  const sexShortcuts = ["Male", "Female", "Non-binary", "Other"];
  const pronounShortcuts = ["he/him", "she/her", "they/them", "it/its"];

  // Item & Lore helpers
  const handleAddEquipped = () => {
    const newItem: PersonaItemInstance = {
      id: `item_${Date.now()}_${Math.random().toString(36).substring(2, 7)}`,
      name: "",
      note: "",
      flags: [],
      is_secret: false, // Equipped attire defaults to public
      trigger_keywords: [],
    };
    setEquipped([...equipped, newItem]);
    setExpandedItemKey(`eq:${newItem.id}`);
  };

  const handleAddInventory = () => {
    const newItem: PersonaItemInstance = {
      id: `item_${Date.now()}_${Math.random().toString(36).substring(2, 7)}`,
      name: "",
      note: "",
      flags: [],
      is_secret: true, // Carried inventory defaults to secret
      trigger_keywords: [],
    };
    setInventory([...inventory, newItem]);
    setExpandedItemKey(`inv:${newItem.id}`);
  };

  const handleAddLore = () => {
    const newLore: PersonaLoreEntry = {
      id: `lore_${Date.now()}_${Math.random().toString(36).substring(2, 7)}`,
      title: "",
      content: "",
      is_secret: true, // Lore entries default to secret
      trigger_keywords: [],
    };
    setLoreEntries([...loreEntries, newLore]);
  };

  const handleStageUnsupportedDelete = (key: string) => {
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
    setPersonaBio((prev) => appendLegacyText(prev, text));
    if (deleteAfter) {
      handleStageUnsupportedDelete("physical_appearance");
    }
  };

  const handleDraftAutonomousProfile = async (directorNote?: string) => {
    if (isReadOnly || isDraftingAutonomous) return;
    setIsDraftingAutonomous(true);
    setAutonomousDraftError(null);
    try {
      const res = await api.draftPersonaAutonomousProfile({
        persona_id: persona?.id ?? null,
        name: name.trim(),
        tagline: tagline.trim(),
        species: species.trim() || "Human",
        pronouns: pronouns.trim(),
        persona_bio: personaBio.trim(),
        tags: tags.map((t) => t.trim()).filter(Boolean),
        lore_entries: cleanPersonaLoreForSave(loreEntries),
        existing_profile: sanitizeAutonomousProfileForSave(autonomousProfile),
        director_note: directorNote ?? null,
      });
      setAutonomousProfile(res.profile);
    } catch (err: unknown) {
      setAutonomousDraftError(
        err instanceof Error ? err.message : "Failed to draft autonomous profile."
      );
    } finally {
      setIsDraftingAutonomous(false);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) {
      setError("Persona name is required.");
      setActiveTab("base");
      return;
    }
    setError(null);
    setSaving(true);

    try {
      const cleanEquipped = cleanPersonaItemsForSave(equipped);
      const cleanInventory = cleanPersonaItemsForSave(inventory);
      const cleanLore = cleanPersonaLoreForSave(loreEntries);
      const remainingUnsupported = filterRemainingUnsupportedFields(
        unsupportedFields,
        stagedUnsupportedDeletes
      );

      const payload: PersonaCreatePayload = {
        name: name.trim(),
        tagline: tagline.trim(),
        species: species.trim() || "Human",
        age: age.trim() || null,
        age_is_secret: ageIsSecret,
        sex: sex.trim(),
        pronouns: pronouns.trim(),
        persona_bio: personaBio.trim(),
        tags: tags.map((t) => t.trim()).filter(Boolean),
        build_and_height: buildAndHeight.trim(),
        distinctive_features: distinctiveFeatures.map((f) => f.trim()).filter(Boolean),
        physical_appearance: "",
        equipped: cleanEquipped,
        inventory: cleanInventory,
        lore_entries: cleanLore,
        autonomous_profile: sanitizeAutonomousProfileForSave(autonomousProfile),
        unsupported_fields: remainingUnsupported,
      };

      let result: PersonaRecord;
      if (persona?.id && !clonedMode) {
        result = await api.updatePersona(persona.id, payload);
      } else {
        result = await api.createPersona(payload);
      }
      onSaved(result, true);
      onClose();
    } catch (err: any) {
      setError(err?.message || "Failed to save persona.");
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async () => {
    if (!persona?.id || isDefaultPersonaRecord) return;
    if (!window.confirm(`Are you sure you want to delete persona "${persona.name}"?`)) {
      return;
    }
    setDeleting(true);
    try {
      await api.deletePersona(persona.id);
      if (onDeleted) {
        await onDeleted(persona.id);
      }
      onClose();
    } catch (err: any) {
      setError(err?.message || "Failed to delete persona.");
    } finally {
      setDeleting(false);
    }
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
        {/* Modal Header */}
        <div className="modal-header">
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <UserCheck size={18} color="var(--accent-emerald)" />
            <span id={titleId} style={{ fontWeight: 700, fontSize: "1.05rem" }}>
              Persona Sheet
            </span>
            <span style={{ color: "var(--text-muted)", fontSize: "0.82rem" }}>
              {isReadOnly
                ? `· ${persona?.name} (Read Only)`
                : clonedMode
                ? "· Cloned from Default"
                : isEditing
                ? `· ${persona?.name}`
                : "· New Persona"}
            </span>
            {isDefault && (
              <span
                style={{
                  fontSize: "0.72rem",
                  background: "rgba(16, 185, 129, 0.15)",
                  color: "var(--accent-emerald)",
                  padding: "2px 7px",
                  borderRadius: 4,
                  fontWeight: 600,
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 4,
                }}
              >
                <Check size={11} /> Default
              </span>
            )}
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
            {workspaceGmTrigger}
            <button type="button" className="btn" onClick={requestClose} aria-label="Close modal">
              <X size={15} />
            </button>
          </div>
        </div>
        <div className="modal-tabs modal-tabs-emerald" role="tablist">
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
            aria-selected={activeTab === "media"}
            className={`modal-tab-btn ${activeTab === "media" ? "active" : ""}`}
            onClick={() => setActiveTab("media")}
          >
            <ImageIcon size={14} />
            <span>Media</span>
            {(portraitUrl ? 1 : 0) + gallery.length > 0 && (
              <span className="modal-tab-badge">
                {(portraitUrl ? 1 : 0) + gallery.length}
              </span>
            )}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "lore"}
            className={`modal-tab-btn ${activeTab === "lore" ? "active" : ""}`}
            onClick={() => setActiveTab("lore")}
          >
            <Lock size={14} />
            <span>Lore / Secrets</span>
            {loreEntries.length > 0 && (
              <span className="modal-tab-badge">{loreEntries.length}</span>
            )}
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
            {equipped.length + inventory.length > 0 && (
              <span className="modal-tab-badge">{equipped.length + inventory.length}</span>
            )}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "autonomous"}
            className={`modal-tab-btn ${activeTab === "autonomous" ? "active" : ""}`}
            onClick={() => setActiveTab("autonomous")}
          >
            <Cpu size={14} />
            <span>Autonomous AI</span>
            {autonomousProfile && (
              <span className="modal-tab-badge">
                {hasMinimumAutonomousProfile(autonomousProfile) ? "Ready" : "Draft"}
              </span>
            )}
          </button>
          {unsupportedKeysCount > 0 && (
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === "unsupported"}
              className={`modal-tab-btn ${activeTab === "unsupported" ? "active" : ""}`}
              onClick={() => setActiveTab("unsupported")}
            >
              <AlertTriangle size={14} />
              <span>Unsupported</span>
              <span className="modal-tab-badge">
                {Math.max(0, unsupportedKeysCount - stagedUnsupportedDeletes.size)}
              </span>
            </button>
          )}
        </div>

        {/* Modal Body / Form */}
        <form
          onSubmit={handleSubmit}
          className="modal-sheet-form"
        >
          <div className="modal-body">
            {error && (
              <div
                style={{
                  padding: "8px 12px",
                  borderRadius: 6,
                  backgroundColor: "rgba(239, 68, 68, 0.15)",
                  border: "1px solid rgba(239, 68, 68, 0.4)",
                  color: "#fca5a5",
                  fontSize: "0.85rem",
                }}
              >
                {error}
              </div>
            )}

            {/* Read-only notification banner */}
            {isReadOnly ? (
              <div
                style={{
                  padding: "10px 14px",
                  borderRadius: 8,
                  backgroundColor: "rgba(59, 130, 246, 0.08)",
                  border: "1px solid rgba(59, 130, 246, 0.25)",
                  fontSize: "0.82rem",
                  lineHeight: 1.5,
                }}
              >
                <strong>System Default Avatar:</strong> This is the baseline persona named <em>"User"</em>.
                To customize your protagonist identity, click <strong>Clone as New Persona</strong> below.
              </div>
            ) : (
              <div
                style={{
                  padding: "10px 14px",
                  borderRadius: 8,
                  backgroundColor: "rgba(16, 185, 129, 0.08)",
                  border: "1px solid rgba(16, 185, 129, 0.25)",
                  fontSize: "0.82rem",
                  lineHeight: 1.5,
                }}
              >
                <strong>Player Protagonist Profile:</strong> Demographics, appearance, and equipped gear establish how characters see you. Secrets remain concealed until revealed in conversation!
              </div>
            )}

            {/* TAB 1: BASE */}
            <div
              style={{
                display: activeTab === "base" ? "flex" : "none",
                flexDirection: "column",
                gap: 14,
              }}
            >
              {/* Persona Name */}
              <div className="field-group">
                <label>
                  Persona Name <span style={{ color: "var(--accent-rose)" }}>*</span>
                </label>
                <input
                  type="text"
                  className="field-input"
                  placeholder="e.g. Deckard Shaw, Valerie Wells, Jax..."
                  value={name}
                  disabled={isReadOnly}
                  onChange={(e) => setName(e.target.value)}
                  autoFocus={!isReadOnly}
                />
              </div>

              {/* Tagline (Quick Reference) */}
              <div className="field-group">
                <label>Tagline (Quick Reference)</label>
                <input
                  type="text"
                  className="field-input"
                  maxLength={200}
                  placeholder="One-line evocative summary for pickers and Codex..."
                  value={tagline}
                  disabled={isReadOnly}
                  onChange={(e) => setTagline(e.target.value)}
                />
              </div>

              {/* Demographics Group: Species, Age, Sex, Pronouns */}
              <div
                style={{
                  background: "var(--bg-card)",
                  border: "1px solid var(--border-subtle)",
                  borderRadius: 8,
                  padding: 12,
                  display: "flex",
                  flexDirection: "column",
                  gap: 12,
                }}
              >
                <div style={{ fontSize: "0.78rem", fontWeight: 600, color: "var(--accent-emerald)" }}>
                  Demographics &amp; Identity
                </div>

                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
                  {/* Species / Heritage */}
                  <div className="field-group">
                    <label>Species / Heritage</label>
                    <input
                      type="text"
                      className="field-input"
                      placeholder="e.g. Human, Cyborg, Replicant..."
                      value={species}
                      disabled={isReadOnly}
                      onChange={(e) => setSpecies(e.target.value)}
                    />
                    {!isReadOnly && (
                      <div style={{ display: "flex", gap: 4, flexWrap: "wrap", marginTop: 4 }}>
                        {speciesShortcuts.map((sc) => (
                          <button
                            key={sc}
                            type="button"
                            className="btn btn-sm"
                            style={{ fontSize: "0.68rem", padding: "1px 6px" }}
                            onClick={() => setSpecies(sc)}
                          >
                            {sc}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>

                  {/* Age (with Secret toggle) */}
                  <div className="field-group">
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                      <label style={{ margin: 0 }}>Age</label>
                      {!isReadOnly && (
                        <button
                          type="button"
                          className="btn btn-sm"
                          style={{
                            fontSize: "0.68rem",
                            padding: "1px 6px",
                            color: ageIsSecret ? "var(--accent-amber)" : "var(--accent-emerald)",
                          }}
                          onClick={() => setAgeIsSecret(!ageIsSecret)}
                          title={ageIsSecret ? "Age is concealed until you reveal it in-game" : "Age is publicly apparent"}
                        >
                          {ageIsSecret ? <EyeOff size={11} /> : <Eye size={11} />}
                          {ageIsSecret ? "Secret" : "Public"}
                        </button>
                      )}
                    </div>
                    <input
                      type="text"
                      className="field-input"
                      placeholder="e.g. 28, Unknown, Early 30s..."
                      value={age}
                      disabled={isReadOnly}
                      onChange={(e) => setAge(e.target.value)}
                    />
                    {!isReadOnly && (
                      <div style={{ display: "flex", gap: 4, flexWrap: "wrap", marginTop: 4 }}>
                        {ageShortcuts.map((sc) => (
                          <button
                            key={sc}
                            type="button"
                            className="btn btn-sm"
                            style={{ fontSize: "0.68rem", padding: "1px 6px" }}
                            onClick={() => setAge(sc)}
                          >
                            {sc}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                </div>

                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
                  {/* Sex */}
                  <div className="field-group">
                    <label>Sex</label>
                    <input
                      type="text"
                      className="field-input"
                      placeholder="e.g. Male, Female, Other..."
                      value={sex}
                      disabled={isReadOnly}
                      onChange={(e) => setSex(e.target.value)}
                    />
                    {!isReadOnly && (
                      <div style={{ display: "flex", gap: 4, flexWrap: "wrap", marginTop: 4 }}>
                        {sexShortcuts.map((sc) => (
                          <button
                            key={sc}
                            type="button"
                            className="btn btn-sm"
                            style={{ fontSize: "0.68rem", padding: "1px 6px" }}
                            onClick={() => setSex(sc)}
                          >
                            {sc}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>

                  {/* Pronouns */}
                  <div className="field-group">
                    <label>Pronouns</label>
                    <input
                      type="text"
                      className="field-input"
                      placeholder="e.g. he/him, she/her, they/them..."
                      value={pronouns}
                      disabled={isReadOnly}
                      onChange={(e) => setPronouns(e.target.value)}
                    />
                    {!isReadOnly && (
                      <div style={{ display: "flex", gap: 4, flexWrap: "wrap", marginTop: 4 }}>
                        {pronounShortcuts.map((sc) => (
                          <button
                            key={sc}
                            type="button"
                            className="btn btn-sm"
                            style={{ fontSize: "0.68rem", padding: "1px 6px" }}
                            onClick={() => setPronouns(sc)}
                          >
                            {sc}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              </div>

              {/* Persona Bio / High Concept */}
              <div className="field-group">
                <label>Persona Bio / High Concept (Role, Background &amp; Reputation)</label>
                <textarea
                  className="field-textarea"
                  rows={3}
                  placeholder="High-level narrative concept, background origin, occupation, or public reputation..."
                  value={personaBio}
                  disabled={isReadOnly}
                  onChange={(e) => setPersonaBio(e.target.value)}
                />
              </div>

              {/* Persona Tags */}
              <div className="field-group">
                <label>Persona Tags</label>
                <TagChipsInput
                  value={tags}
                  onChange={setTags}
                  disabled={isReadOnly}
                  placeholder="Add persona tag (e.g. netrunner, solo, corporate, investigator)..."
                />
              </div>
            </div>

            <PersonaAppearanceTab
              isActive={activeTab === "appearance"}
              isReadOnly={isReadOnly}
              buildAndHeight={buildAndHeight}
              setBuildAndHeight={setBuildAndHeight}
              distinctiveFeatures={distinctiveFeatures}
              setDistinctiveFeatures={setDistinctiveFeatures}
            />

            {/* TAB 2.5: MEDIA */}
            <PersonaMediaTab
              isActive={activeTab === "media"}
              personaId={persona?.id ?? null}
              isReadOnly={isReadOnly}
              isUnsavedDraft={!persona?.id || clonedMode}
              portraitUrl={portraitUrl}
              gallery={gallery}
              appSettings={appSettings}
              isAdmin={isAdmin}
              onMediaUpdated={(updated) => {
                setPortraitUrl(updated.portrait_url ?? null);
                setGallery(updated.gallery ?? []);
                onSaved(updated, false);
              }}
            />

            {/* TAB 3: LORE & SECRETS */}
            <div
              style={{
                display: activeTab === "lore" ? "flex" : "none",
                flexDirection: "column",
                gap: 14,
              }}
            >
              <div
                style={{
                  background: "var(--bg-card)",
                  border: "1px solid var(--border-subtle)",
                  borderRadius: 8,
                  padding: 12,
                  display: "flex",
                  flexDirection: "column",
                  gap: 10,
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <span className="sidebar-label" style={{ fontWeight: 600, color: "var(--accent-emerald)" }}>
                    Lore Entries &amp; Backstory Secrets ({loreEntries.length})
                  </span>
                  {!isReadOnly && (
                    <button
                      type="button"
                      className="btn"
                      style={{ padding: "3px 8px", fontSize: "0.72rem" }}
                      onClick={handleAddLore}
                    >
                      <Plus size={12} /> Add Secret / Lore
                    </button>
                  )}
                </div>

                {loreEntries.length === 0 ? (
                  <div style={{ fontSize: "0.75rem", color: "var(--text-muted)", fontStyle: "italic" }}>
                    No secrets or hidden backstory entries defined. Add entries that characters can uncover during the story!
                  </div>
                ) : (
                  <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                    {loreEntries.map((l, idx) => (
                      <div
                        key={l.id || idx}
                        style={{
                          background: "var(--bg-panel)",
                          border: "1px solid var(--border-subtle)",
                          borderRadius: 8,
                          padding: 10,
                          display: "flex",
                          flexDirection: "column",
                          gap: 6,
                        }}
                      >
                        <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                          <input
                            type="text"
                            className="field-input"
                            placeholder="Title of secret (e.g. Ex-Militech Operative)..."
                            value={l.title}
                            disabled={isReadOnly}
                            onChange={(e) => {
                              const next = [...loreEntries];
                              next[idx] = { ...next[idx], title: e.target.value };
                              setLoreEntries(next);
                            }}
                            style={{ flex: 1, fontWeight: 600 }}
                          />
                          {!isReadOnly && (
                            <button
                              type="button"
                              onClick={() => {
                                const next = [...loreEntries];
                                next[idx] = { ...next[idx], is_secret: !next[idx].is_secret };
                                setLoreEntries(next);
                              }}
                              className="btn btn-sm"
                              style={{
                                color: l.is_secret ? "var(--accent-amber)" : "var(--accent-emerald)",
                                fontSize: "0.72rem",
                                padding: "3px 8px",
                              }}
                              title={l.is_secret ? "Secret: Only NPCs who have unlocked this entry recall it" : "Public: Known by everyone in the scene"}
                            >
                              {l.is_secret ? <EyeOff size={12} /> : <Eye size={12} />}
                              {l.is_secret ? "Secret" : "Public"}
                            </button>
                          )}
                          {!isReadOnly && (
                            <button
                              type="button"
                              className="btn"
                              style={{ color: "var(--accent-rose)", padding: "3px 8px" }}
                              onClick={() => setLoreEntries(loreEntries.filter((_, i) => i !== idx))}
                              title="Delete secret entry"
                            >
                              <Trash2 size={13} />
                            </button>
                          )}
                        </div>

                        <textarea
                          className="field-textarea"
                          rows={2}
                          placeholder="Content of the secret or lore entry..."
                          value={l.content}
                          disabled={isReadOnly}
                          onChange={(e) => {
                            const next = [...loreEntries];
                            next[idx] = { ...next[idx], content: e.target.value };
                            setLoreEntries(next);
                          }}
                        />

                        {l.is_secret && (
                          <div style={{ marginTop: 4 }}>
                            <label style={{ fontSize: "0.74rem", color: "var(--text-muted)", display: "block", marginBottom: 3 }}>
                              Trigger Keywords to Reveal in Conversation:
                            </label>
                            <TagChipsInput
                              value={l.trigger_keywords || []}
                              disabled={isReadOnly}
                              onChange={(tags) => {
                                const next = [...loreEntries];
                                next[idx] = { ...next[idx], trigger_keywords: tags };
                                setLoreEntries(next);
                              }}
                              placeholder="Add trigger keyword (e.g. arasaka tower, militech, undercover)..."
                            />
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>

            {/* TAB 4: INVENTORY */}
            <div
              style={{
                display: activeTab === "inventory" ? "flex" : "none",
                flexDirection: "column",
                gap: 14,
              }}
            >
              {/* Equipped Attire & Gear */}
              <div
                style={{
                  background: "var(--bg-card)",
                  border: "1px solid var(--border-subtle)",
                  borderRadius: 8,
                  padding: 12,
                  display: "flex",
                  flexDirection: "column",
                  gap: 10,
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <span className="sidebar-label" style={{ fontWeight: 600, color: "var(--accent-emerald)" }}>
                    Equipped Attire &amp; Gear ({equipped.length})
                  </span>
                  {!isReadOnly && (
                    <button
                      type="button"
                      className="btn"
                      style={{ padding: "3px 8px", fontSize: "0.72rem" }}
                      onClick={handleAddEquipped}
                    >
                      <Plus size={12} /> Add Equipped
                    </button>
                  )}
                </div>

                {equipped.length === 0 ? (
                  <div style={{ fontSize: "0.75rem", color: "var(--text-muted)", fontStyle: "italic" }}>
                    No worn garments or visible gear specified.
                  </div>
                ) : (
                  <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                    {equipped.map((item, idx) => {
                      const rowKey = `eq:${item.id || idx}`;
                      const isExpanded = expandedItemKey === rowKey;
                      const hasNote = Boolean(item.note && item.note.trim());
                      return (
                        <div
                          key={rowKey}
                          style={{
                            display: "flex",
                            flexDirection: "column",
                            gap: 6,
                            padding: 8,
                            borderRadius: 6,
                            border: isExpanded
                              ? "1px solid var(--accent-emerald)"
                              : "1px solid var(--border-subtle)",
                            background: "var(--bg-panel)",
                          }}
                        >
                          <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                            <input
                              type="text"
                              className="field-input"
                              placeholder="e.g. Reinforced Trenchcoat..."
                              value={item.name}
                              disabled={isReadOnly}
                              onChange={(e) => {
                                const next = [...equipped];
                                next[idx] = { ...next[idx], name: e.target.value };
                                setEquipped(next);
                              }}
                              style={{ flex: 1 }}
                            />
                            {!isReadOnly && (
                              <button
                                type="button"
                                className="btn"
                                style={{ padding: "4px 8px", fontSize: "0.7rem", display: "inline-flex", alignItems: "center", gap: 4 }}
                                onClick={() => setExpandedItemKey(isExpanded ? null : rowKey)}
                              >
                                {item.is_secret ? <EyeOff size={11} color="var(--accent-amber)" /> : <Eye size={11} color="var(--accent-emerald)" />}
                                {hasNote && <FileText size={11} color="var(--accent-emerald)" />}
                                <span>Details</span>
                                {isExpanded ? <ChevronUp size={11} /> : <ChevronDown size={11} />}
                              </button>
                            )}
                            {!isReadOnly && (
                              <button
                                type="button"
                                className="btn"
                                style={{ color: "var(--accent-rose)", padding: "4px 8px" }}
                                onClick={() => setEquipped(equipped.filter((_, i) => i !== idx))}
                                title="Remove equipped gear"
                              >
                                <Trash2 size={13} />
                              </button>
                            )}
                          </div>

                          {isExpanded && (
                            <div style={{ marginTop: 4, display: "flex", flexDirection: "column", gap: 8, padding: "4px 0" }}>
                              <textarea
                                className="field-textarea"
                                rows={2}
                                maxLength={300}
                                placeholder="Sensory details, style notes, or function..."
                                value={item.note || ""}
                                disabled={isReadOnly}
                                onChange={(e) => {
                                  const next = [...equipped];
                                  next[idx] = { ...next[idx], note: e.target.value };
                                  setEquipped(next);
                                }}
                              />
                              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                                <button
                                  type="button"
                                  className="btn btn-sm"
                                  style={{
                                    fontSize: "0.72rem",
                                    color: item.is_secret ? "var(--accent-amber)" : "var(--accent-emerald)",
                                  }}
                                  onClick={() => {
                                    const next = [...equipped];
                                    next[idx] = { ...next[idx], is_secret: !next[idx].is_secret };
                                    setEquipped(next);
                                  }}
                                >
                                  {item.is_secret ? <EyeOff size={12} /> : <Eye size={12} />}
                                  {item.is_secret ? "Secret (Concealed Gear)" : "Public (Visible Attire)"}
                                </button>
                              </div>
                              {item.is_secret && (
                                <div>
                                  <label style={{ fontSize: "0.72rem", color: "var(--text-muted)", display: "block", marginBottom: 3 }}>
                                    Trigger keywords to reveal gear in scene:
                                  </label>
                                  <TagChipsInput
                                    value={item.trigger_keywords || []}
                                    disabled={isReadOnly}
                                    onChange={(tags) => {
                                      const next = [...equipped];
                                      next[idx] = { ...next[idx], trigger_keywords: tags };
                                      setEquipped(next);
                                    }}
                                    placeholder="Add trigger keyword (e.g. trenchcoat, armored coat)..."
                                  />
                                </div>
                              )}
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>

              {/* Carried Inventory & Objects */}
              <div
                style={{
                  background: "var(--bg-card)",
                  border: "1px solid var(--border-subtle)",
                  borderRadius: 8,
                  padding: 12,
                  display: "flex",
                  flexDirection: "column",
                  gap: 10,
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <span className="sidebar-label" style={{ fontWeight: 600, color: "var(--accent-emerald)" }}>
                    Carried Inventory &amp; Objects ({inventory.length})
                  </span>
                  {!isReadOnly && (
                    <button
                      type="button"
                      className="btn"
                      style={{ padding: "3px 8px", fontSize: "0.72rem" }}
                      onClick={handleAddInventory}
                    >
                      <Plus size={12} /> Add Carried Item
                    </button>
                  )}
                </div>

                {inventory.length === 0 ? (
                  <div style={{ fontSize: "0.75rem", color: "var(--text-muted)", fontStyle: "italic" }}>
                    No carried inventory, concealed tools, or pocket items specified.
                  </div>
                ) : (
                  <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                    {inventory.map((item, idx) => {
                      const rowKey = `inv:${item.id || idx}`;
                      const isExpanded = expandedItemKey === rowKey;
                      const hasNote = Boolean(item.note && item.note.trim());
                      return (
                        <div
                          key={rowKey}
                          style={{
                            display: "flex",
                            flexDirection: "column",
                            gap: 6,
                            padding: 8,
                            borderRadius: 6,
                            border: isExpanded
                              ? "1px solid var(--accent-emerald)"
                              : "1px solid var(--border-subtle)",
                            background: "var(--bg-panel)",
                          }}
                        >
                          <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                            <input
                              type="text"
                              className="field-input"
                              placeholder="e.g. Militech Cyberdeck..."
                              value={item.name}
                              disabled={isReadOnly}
                              onChange={(e) => {
                                const next = [...inventory];
                                next[idx] = { ...next[idx], name: e.target.value };
                                setInventory(next);
                              }}
                              style={{ flex: 1 }}
                            />
                            {!isReadOnly && (
                              <button
                                type="button"
                                className="btn"
                                style={{ padding: "4px 8px", fontSize: "0.7rem", display: "inline-flex", alignItems: "center", gap: 4 }}
                                onClick={() => setExpandedItemKey(isExpanded ? null : rowKey)}
                              >
                                {item.is_secret ? <EyeOff size={11} color="var(--accent-amber)" /> : <Eye size={11} color="var(--accent-emerald)" />}
                                {hasNote && <FileText size={11} color="var(--accent-emerald)" />}
                                <span>Details</span>
                                {isExpanded ? <ChevronUp size={11} /> : <ChevronDown size={11} />}
                              </button>
                            )}
                            {!isReadOnly && (
                              <button
                                type="button"
                                className="btn"
                                style={{ color: "var(--accent-rose)", padding: "4px 8px" }}
                                onClick={() => setInventory(inventory.filter((_, i) => i !== idx))}
                                title="Remove carried item"
                              >
                                <Trash2 size={13} />
                              </button>
                            )}
                          </div>

                          {isExpanded && (
                            <div style={{ marginTop: 4, display: "flex", flexDirection: "column", gap: 8, padding: "4px 0" }}>
                              <textarea
                                className="field-textarea"
                                rows={2}
                                maxLength={300}
                                placeholder="Sensory details, illicit properties, or function..."
                                value={item.note || ""}
                                disabled={isReadOnly}
                                onChange={(e) => {
                                  const next = [...inventory];
                                  next[idx] = { ...next[idx], note: e.target.value };
                                  setInventory(next);
                                }}
                              />
                              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                                <button
                                  type="button"
                                  className="btn btn-sm"
                                  style={{
                                    fontSize: "0.72rem",
                                    color: item.is_secret ? "var(--accent-amber)" : "var(--accent-emerald)",
                                  }}
                                  onClick={() => {
                                    const next = [...inventory];
                                    next[idx] = { ...next[idx], is_secret: !next[idx].is_secret };
                                    setInventory(next);
                                  }}
                                >
                                  {item.is_secret ? <EyeOff size={12} /> : <Eye size={12} />}
                                  {item.is_secret ? "Secret (Concealed Item)" : "Public (Openly Held)"}
                                </button>
                              </div>
                              {item.is_secret && (
                                <div>
                                  <label style={{ fontSize: "0.72rem", color: "var(--text-muted)", display: "block", marginBottom: 3 }}>
                                    Trigger keywords to reveal carried item in scene:
                                  </label>
                                  <TagChipsInput
                                    value={item.trigger_keywords || []}
                                    disabled={isReadOnly}
                                    onChange={(tags) => {
                                      const next = [...inventory];
                                      next[idx] = { ...next[idx], trigger_keywords: tags };
                                      setInventory(next);
                                    }}
                                    placeholder="Add trigger keyword (e.g. cyberdeck, trauma kit)..."
                                  />
                                </div>
                              )}
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            </div>

            <PersonaAutonomousProfileTab
              isActive={activeTab === "autonomous"}
              readOnly={isReadOnly}
              profile={autonomousProfile}
              onChange={setAutonomousProfile}
              onDraftWithAi={handleDraftAutonomousProfile}
              isDraftingAi={isDraftingAutonomous}
              draftError={autonomousDraftError}
              canDraftWithAi={Boolean(
                name.trim() || personaBio.trim() || tagline.trim() || persona?.id
              )}
            />

            {unsupportedKeysCount > 0 && (
              <UnsupportedFieldsTab
                isActive={activeTab === "unsupported"}
                unsupportedFields={unsupportedFields}
                stagedDeletes={stagedUnsupportedDeletes}
                readOnly={isReadOnly}
                accentColor="emerald"
                deprecatedKeys={DEPRECATED_PERSONA_KEYS}
                saveActionLabel={isEditing ? "Save Changes" : "Create Persona"}
                onStageDelete={handleStageUnsupportedDelete}
                onUndoDelete={handleUndoUnsupportedDelete}
                renderFieldActions={(key, value) =>
                  key === "physical_appearance" && typeof value === "string" ? (
                    <>
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => handleCopyLegacyPhysicalToBio(value, false)}
                        style={{ display: "inline-flex", alignItems: "center", gap: 4 }}
                      >
                        <ArrowRight size={13} />
                        {personaBio.trim() ? "Append to Bio" : "Copy to Bio"}
                      </button>
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => handleCopyLegacyPhysicalToBio(value, true)}
                        style={{ display: "inline-flex", alignItems: "center", gap: 4 }}
                      >
                        <ArrowRight size={13} />
                        Move to Bio &amp; Delete
                      </button>
                    </>
                  ) : null
                }
              />
            )}
          </div>

          {/* Modal Footer */}
          <div
            className="modal-footer"
            style={{
              padding: "12px 20px",
              borderTop: "1px solid var(--border-color)",
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
              {isEditing && !isDefaultPersonaRecord && (
                <button
                  type="button"
                  className="btn btn-sm btn-outline-rose"
                  style={{ color: "var(--accent-rose)" }}
                  onClick={handleDelete}
                  disabled={deleting || saving}
                >
                  <Trash2 size={14} /> {deleting ? "Deleting..." : "Delete Persona"}
                </button>
              )}

              {/* Set as Default Button / Default Badge */}
              {isEditing && !isDefaultPersonaRecord && onSetDefault && (
                isDefault ? (
                  <span
                    style={{
                      fontSize: "0.75rem",
                      color: "var(--accent-emerald)",
                      border: "1px solid var(--accent-emerald)",
                      padding: "3px 8px",
                      borderRadius: 6,
                      display: "inline-flex",
                      alignItems: "center",
                      gap: 4,
                      fontWeight: 600,
                    }}
                    title="This persona is currently selected by default for new campaigns"
                  >
                    <Check size={12} /> Default Persona
                  </span>
                ) : (
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => persona && onSetDefault(persona)}
                    title="Pick this persona by default when creating new campaigns"
                    style={{ display: "inline-flex", alignItems: "center", gap: 5 }}
                  >
                    <UserCheck size={13} color="var(--accent-emerald)" /> Set as Default
                  </button>
                )
              )}
            </div>

            <div style={{ display: "flex", gap: 10 }}>
              <button
                type="button"
                className="btn"
                onClick={requestClose}
                disabled={saving || deleting}
              >
                {isReadOnly ? "Close" : "Cancel"}
              </button>
              {isReadOnly ? (
                <button
                  type="button"
                  className="btn btn-emerald"
                  onClick={() => {
                    setClonedMode(true);
                    setName("User (Custom)");
                  }}
                >
                  <Plus size={15} /> Clone as New Persona
                </button>
              ) : (
                <button
                  type="submit"
                  className="btn btn-emerald"
                  disabled={saving || deleting || !name.trim()}
                >
                  <Check size={15} />
                  {saving ? "Saving..." : isEditing ? "Save Changes" : "Create Persona"}
                </button>
              )}
            </div>
          </div>
        </form>
      </div>
    </div>
  );
};
