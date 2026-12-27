import React, { useEffect, useMemo, useRef, useState } from "react";
import { AlertCircle, Check, ExternalLink, Upload, X } from "lucide-react";
import type {
  CharacterDefaultRoutineSpec,
  CharacterRecord,
  TemperamentArchetype,
  WorldCastCreatePayload,
  WorldRecord,
} from "../../types";
import { TEMPERAMENT_ARCHETYPE_OPTIONS } from "../../types/affective";
import { cropToSquareBlob } from "../character/characterMediaUtils";
import { CharacterDefaultRoutineSection } from "../character/CharacterDefaultRoutineSection";
import { GroupedLocationOptions } from "../shared/GroupedLocationOptions";
import { TagChipsInput } from "../TagChipsInput";

export interface BuildWorldCastQuickPayloadArgs {
  worldName: string;
  editingChar: CharacterRecord | null;
  name: string;
  tagline: string;
  addressAliases: string[];
  corePersona: string;
  voiceQuote: string;
  temperamentArchetype: TemperamentArchetype;
  defaultStartingLocationId: string;
  defaultRoutine: CharacterDefaultRoutineSpec | null;
}

/** Build a validated WorldCastCreatePayload omitting partial baseline_psyche objects. */
export function buildWorldCastQuickPayload({
  worldName,
  editingChar,
  name,
  tagline,
  addressAliases,
  corePersona,
  voiceQuote,
  temperamentArchetype,
  defaultStartingLocationId,
  defaultRoutine,
}: BuildWorldCastQuickPayloadArgs): WorldCastCreatePayload {
  const cleanName = name.trim();
  const cleanTagline = tagline.trim() || `Local of ${worldName}`;
  const cleanPersona =
    corePersona.trim() || `${cleanName}, local of ${worldName}.`;
  const preset =
    TEMPERAMENT_ARCHETYPE_OPTIONS.find(
      (opt) => opt.archetype === temperamentArchetype
    ) ?? TEMPERAMENT_ARCHETYPE_OPTIONS[0];
  const nextVoiceAnchors = voiceQuote.trim()
    ? [
        { context: "Signature Line", snippet: voiceQuote.trim() },
        ...(editingChar?.voice_anchors?.slice(1) ?? []),
      ]
    : editingChar?.voice_anchors ?? [];

  return {
    name: cleanName,
    tagline: cleanTagline,
    address_aliases: addressAliases,
    core_persona: cleanPersona,
    default_starting_location_id: defaultStartingLocationId || null,
    default_routine: defaultRoutine,
    voice_anchors: nextVoiceAnchors,
    temperament_archetype: preset.archetype,
    age_is_secret: editingChar?.age_is_secret ?? false,
    lore_entries: editingChar?.lore_entries ?? [],
    tags: editingChar?.tags ?? [],
    creator_notes: editingChar?.creator_notes ?? "",
  };
}

export interface WorldCastQuickEditorProps {
  world: WorldRecord;
  editingChar: CharacterRecord | null;
  saving: boolean;
  error: string | null;
  workspaceGmTrigger?: React.ReactNode;
  onDirtyChange?: (dirty: boolean) => void;
  onCancel: () => void;
  onSubmit: (
    payload: WorldCastCreatePayload,
    pendingPortraitBlob: Blob | null
  ) => Promise<void>;
  onOpenFullSheet?: () => void;
}

export const WorldCastQuickEditor: React.FC<WorldCastQuickEditorProps> = ({
  world,
  editingChar,
  saving,
  error,
  workspaceGmTrigger,
  onDirtyChange,
  onCancel,
  onSubmit,
  onOpenFullSheet,
}) => {
  const [name, setName] = useState(editingChar?.name ?? "");
  const [tagline, setTagline] = useState(editingChar?.tagline ?? "");
  const [addressAliases, setAddressAliases] = useState<string[]>(
    editingChar?.address_aliases ?? []
  );
  const [corePersona, setCorePersona] = useState(editingChar?.core_persona ?? "");
  const [voiceQuote, setVoiceQuote] = useState(
    editingChar?.voice_anchors?.[0]?.snippet ?? ""
  );
  const [temperamentArchetype, setTemperamentArchetype] =
    useState<TemperamentArchetype>(
      editingChar?.baseline_psyche?.temperament?.archetype ?? "balanced"
    );
  const [defaultStartLocId, setDefaultStartLocId] = useState<string>(
    editingChar?.default_starting_location_id ?? ""
  );
  const [defaultRoutine, setDefaultRoutine] =
    useState<CharacterDefaultRoutineSpec | null>(
      editingChar?.default_routine ?? null
    );
  const [pendingPortraitBlob, setPendingPortraitBlob] = useState<Blob | null>(
    null
  );
  const [portraitPreviewUrl, setPortraitPreviewUrl] = useState<string | null>(
    editingChar?.portraits?.default ?? null
  );

  const initialSnapshot = useMemo(
    () =>
      JSON.stringify({
        name: editingChar?.name ?? "",
        tagline: editingChar?.tagline ?? "",
        addressAliases: editingChar?.address_aliases ?? [],
        corePersona: editingChar?.core_persona ?? "",
        voiceQuote: editingChar?.voice_anchors?.[0]?.snippet ?? "",
        temperamentArchetype:
          editingChar?.baseline_psyche?.temperament?.archetype ?? "balanced",
        defaultStartLocId: editingChar?.default_starting_location_id ?? "",
        defaultRoutine: editingChar?.default_routine ?? null,
      }),
    [editingChar]
  );

  const isQuickDirty = useMemo(() => {
    if (pendingPortraitBlob !== null) return true;
    const currentSnapshot = JSON.stringify({
      name,
      tagline,
      addressAliases,
      corePersona,
      voiceQuote,
      temperamentArchetype,
      defaultStartLocId,
      defaultRoutine,
    });
    return currentSnapshot !== initialSnapshot;
  }, [
    pendingPortraitBlob,
    name,
    tagline,
    addressAliases,
    corePersona,
    voiceQuote,
    temperamentArchetype,
    defaultStartLocId,
    defaultRoutine,
    initialSnapshot,
  ]);

  const onDirtyChangeRef = useRef(onDirtyChange);
  onDirtyChangeRef.current = onDirtyChange;
  useEffect(() => {
    onDirtyChangeRef.current?.(isQuickDirty);
  }, [isQuickDirty]);
  useEffect(() => {
    return () => {
      onDirtyChangeRef.current?.(false);
    };
  }, []);

  useEffect(() => {
    const currentUrl = portraitPreviewUrl;
    return () => {
      if (currentUrl && currentUrl.startsWith("blob:")) {
        URL.revokeObjectURL(currentUrl);
      }
    };
  }, [portraitPreviewUrl]);

  const handlePortraitPick = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    try {
      const cropped = await cropToSquareBlob(file, 512);
      setPendingPortraitBlob(cropped);
      setPortraitPreviewUrl(URL.createObjectURL(cropped));
    } catch {
      setPendingPortraitBlob(file);
    }
  };

  const handleFormSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim() || saving) return;
    await onSubmit(
      buildWorldCastQuickPayload({
        worldName: world.name,
        editingChar,
        name,
        tagline,
        addressAliases,
        corePersona,
        voiceQuote,
        temperamentArchetype,
        defaultStartingLocationId: defaultStartLocId,
        defaultRoutine,
      }),
      pendingPortraitBlob
    );
  };

  return (
    <form
      onSubmit={handleFormSubmit}
      className="world-cast-quick-editor"
      style={{
        border: "1px solid var(--border-subtle)",
        background: "var(--bg-card)",
        borderRadius: 8,
        padding: 14,
        display: "flex",
        flexDirection: "column",
        gap: 12,
      }}
    >
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          gap: 8,
        }}
      >
        <strong style={{ fontSize: "0.9rem", color: "var(--accent-amber)" }}>
          {editingChar
            ? `Edit Cast Member: ${editingChar.name}`
            : "Add Supporting Character"}
        </strong>
        <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
          {editingChar ? workspaceGmTrigger : null}
          <button
            type="button"
            className="btn"
            onClick={onCancel}
            aria-label="Cancel quick edit"
          >
            <X size={14} />
          </button>
        </div>
      </div>

      {error && (
        <div
          className="save-world-error-banner"
          role="alert"
          style={{ display: "flex", alignItems: "center", gap: 6 }}
        >
          <AlertCircle size={14} />
          <span>{error}</span>
        </div>
      )}

      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
        <div className="field-group">
          <label htmlFor="cast-quick-name">Name *</label>
          <input
            id="cast-quick-name"
            type="text"
            className="field-input"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="e.g. Old Jin"
            required
          />
        </div>
        <div className="field-group">
          <label htmlFor="cast-quick-tagline">Role / Tagline</label>
          <input
            id="cast-quick-tagline"
            type="text"
            className="field-input"
            value={tagline}
            onChange={(e) => setTagline(e.target.value)}
            placeholder="e.g. Dockside Noodle Vendor"
          />
        </div>
      </div>

      <div className="field-group">
        <label>
          Address Aliases (terms players can use to talk to them, e.g. bartender, boss)
        </label>
        <TagChipsInput
          value={addressAliases}
          onChange={setAddressAliases}
          placeholder="e.g. bartender, boss, chef (press comma or enter)"
          accentVariant="amber"
        />
      </div>

      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
        <div className="field-group">
          <label htmlFor="cast-quick-start-loc">Starting Location</label>
          <select
            id="cast-quick-start-loc"
            className="field-select"
            value={defaultStartLocId}
            onChange={(e) => setDefaultStartLocId(e.target.value)}
          >
            <option value="">World Starting Location (Default)</option>
            <GroupedLocationOptions
              locations={world.locations}
              containers={world.containers}
              formatOptionLabel={(loc) =>
                `${loc.name}${loc.is_starting_location ? " (Start)" : ""}`
              }
            />
          </select>
        </div>
        <div className="field-group">
          <label htmlFor="cast-quick-temperament">Temperament</label>
          <select
            id="cast-quick-temperament"
            className="field-select"
            value={temperamentArchetype}
            onChange={(e) =>
              setTemperamentArchetype(e.target.value as TemperamentArchetype)
            }
          >
            {TEMPERAMENT_ARCHETYPE_OPTIONS.map((opt) => (
              <option key={opt.archetype} value={opt.archetype}>
                {opt.label}
              </option>
            ))}
          </select>
        </div>
      </div>

      <div className="field-group">
        <label htmlFor="cast-quick-persona">Core Persona</label>
        <textarea
          id="cast-quick-persona"
          className="field-input"
          rows={3}
          value={corePersona}
          onChange={(e) => setCorePersona(e.target.value)}
          placeholder="Concise personality, demeanor, knowledge, and habits in this scene..."
        />
      </div>

      <div style={{ display: "grid", gridTemplateColumns: "1fr auto", gap: 10, alignItems: "end" }}>
        <div className="field-group">
          <label htmlFor="cast-quick-voice">Sample Voice Quote (optional)</label>
          <input
            id="cast-quick-voice"
            type="text"
            className="field-input"
            value={voiceQuote}
            onChange={(e) => setVoiceQuote(e.target.value)}
            placeholder={`"Keep your elbows off the varnish if you aren't buying."`}
          />
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          {portraitPreviewUrl && (
            <img
              src={portraitPreviewUrl}
              alt="Portrait preview"
              loading="lazy"
              decoding="async"
              width={38}
              height={38}
              style={{
                width: 38,
                height: 38,
                borderRadius: 6,
                objectFit: "cover",
                border: "1px solid var(--border-subtle)",
              }}
            />
          )}
          <label
            className="btn"
            style={{
              cursor: "pointer",
              display: "inline-flex",
              alignItems: "center",
              gap: 6,
            }}
          >
            <Upload size={13} />
            <span>{portraitPreviewUrl ? "Change Portrait" : "Portrait"}</span>
            <input
              type="file"
              accept="image/*"
              onChange={handlePortraitPick}
              style={{ display: "none" }}
            />
          </label>
        </div>
      </div>

      <CharacterDefaultRoutineSection
        characterId={editingChar?.id ?? null}
        characterName={name.trim() || "Cast Member"}
        characterSummary={tagline.trim() || corePersona.trim()}
        defaultStartingLocationId={defaultStartLocId || null}
        defaultRoutine={defaultRoutine}
        linkedWorld={world}
        onChange={setDefaultRoutine}
      />

      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          gap: 8,
          marginTop: 4,
        }}
      >
        <div>
          {editingChar && onOpenFullSheet && (
            <button
              type="button"
              className="btn"
              onClick={onOpenFullSheet}
              disabled={saving}
              style={{ display: "inline-flex", alignItems: "center", gap: 5 }}
            >
              <ExternalLink size={13} />
              <span>Open Full Character Sheet</span>
            </button>
          )}
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <button
            type="button"
            className="btn"
            onClick={onCancel}
            disabled={saving}
          >
            Cancel
          </button>
          <button
            type="submit"
            className="btn btn-cyan"
            disabled={saving || !name.trim()}
            style={{ display: "inline-flex", alignItems: "center", gap: 5 }}
          >
            <Check size={14} />
            <span>
              {saving
                ? "Saving..."
                : editingChar
                  ? "Save Cast Member"
                  : "Create Cast Member"}
            </span>
          </button>
        </div>
      </div>
    </form>
  );
};
