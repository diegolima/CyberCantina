import React from "react";
import { Eye, EyeOff, Lock } from "lucide-react";
import type {
  CharacterDefaultRoutineSpec,
  CharacterScope,
  MovementPlanSuggestPayload,
  MovementPlanSuggestResponse,
  WorldRecord,
} from "../../types";
import { ClickToEditField } from "../shared/ClickToEditField";
import { GroupedLocationOptions } from "../shared/GroupedLocationOptions";
import { TagChipsInput } from "../TagChipsInput";
import { CharacterDefaultRoutineSection } from "./CharacterDefaultRoutineSection";

export interface CharacterBaseData {
  name: string;
  character_scope?: CharacterScope;
  world_id?: string | null;
  default_starting_location_id?: string | null;
  default_routine?: CharacterDefaultRoutineSpec | null;
  address_aliases?: string[];
  tagline: string;
  character_bio?: string;
  physical_appearance?: string;
  species?: string;
  sex?: string;
  pronouns?: string;
  age?: string;
  age_is_secret?: boolean;
  initial_message?: string;
  creator?: string;
  creator_notes?: string;
  tags?: string[];
}

export interface CharacterBaseTabProps {
  data: CharacterBaseData;
  onChange?: (updated: Partial<CharacterBaseData>) => void;
  readOnly?: boolean;
  worlds?: WorldRecord[];
  characterId?: string | null;
  onSuggestRoutine?: (
    worldId: string,
    payload: MovementPlanSuggestPayload
  ) => Promise<MovementPlanSuggestResponse>;
}

export const CharacterBaseTab: React.FC<CharacterBaseTabProps> = ({
  data,
  onChange,
  readOnly = false,
  worlds = [],
  characterId = null,
  onSuggestRoutine,
}) => {
  const bioValue = data.character_bio ?? "";
  const speciesValue = data.species ?? "Human";
  const sexValue = data.sex ?? "";
  const pronounsValue = data.pronouns ?? "";
  const ageValue = data.age ?? "";
  const ageIsSecret = Boolean(data.age_is_secret);
  const tagsValue = data.tags ?? [];
  const addressAliasesValue = data.address_aliases ?? [];
  const isWorldBundled = data.character_scope === "world_bundled";

  const handleFieldChange = <K extends keyof CharacterBaseData>(
    field: K,
    val: CharacterBaseData[K]
  ) => {
    if (readOnly || !onChange) return;
    onChange({ [field]: val });
  };

  const sexShortcuts = ["Male", "Female", "Non-binary", "Other"];
  const pronounShortcuts = ["he/him", "she/her", "they/them", "it/its"];
  const ageShortcuts = ["Unknown", "Ageless", "Early 20s", "Mid 30s"];
  const speciesShortcuts = ["Human", "Cyborg", "Android", "Replicant", "Elf", "Synth"];
  const linkedWorld = data.world_id ? worlds.find((w) => w.id === data.world_id) ?? null : null;
  const charStartLocations = isWorldBundled
    ? [...(linkedWorld?.locations ?? [])]
    : (linkedWorld?.locations ?? []).filter(
        (loc) => Boolean(loc.is_character_starting_location) && !loc.is_starting_location
      );
  const rawDefaultLocId = data.default_starting_location_id ?? "";
  const matchedDefaultLoc = rawDefaultLocId
    ? charStartLocations.find((loc) => loc.id === rawDefaultLocId) ?? null
    : null;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      {/* Name and World */}
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
        <ClickToEditField
          label="Character Name"
          value={data.name}
          readOnly={readOnly}
          onChange={(val) => handleFieldChange("name", val)}
        />

        <div className="field-group">
          <label>Home World Association</label>
          {readOnly ? (
            <div className="editable-field-box read-only" style={{ cursor: "default" }}>
              {worlds.find((w) => w.id === data.world_id)?.name || "Standalone (No specific world)"}
            </div>
          ) : (
            <>
              <select
                className="field-select"
                value={data.world_id ?? ""}
                disabled={readOnly || isWorldBundled}
                onChange={(e) => {
                  if (readOnly || isWorldBundled || !onChange) return;
                  const nextWorldId = e.target.value || null;
                  const hasRoutine = Boolean(data.default_routine?.routine_entries?.length);
                  if (
                    hasRoutine &&
                    nextWorldId !== (data.world_id ?? null) &&
                    typeof window !== "undefined" &&
                    typeof window.confirm === "function" &&
                    !window.confirm(
                      "Changing the Home World Association will clear this character's Default Daily Routine and Default Starting Location. Continue?"
                    )
                  ) {
                    return;
                  }
                  onChange({
                    world_id: nextWorldId,
                    default_starting_location_id: null,
                    default_routine: null,
                  });
                }}
              >
                <option value="">Standalone (No specific world)</option>
                {worlds.map((w) => (
                  <option key={w.id} value={w.id}>
                    {w.name} ({w.global_rules.genre})
                  </option>
                ))}
              </select>
              {isWorldBundled && (
                <span style={{ fontSize: "0.72rem", color: "var(--accent-amber)" }}>
                  World-bundled cast member (use &quot;Copy to Library&quot; to detach).
                </span>
              )}
            </>
          )}
        </div>
      </div>

      {/* Default Starting Location */}
      <div className="field-group">
        <label>
          {isWorldBundled
            ? "Starting Location (World Cast Default)"
            : "Default Starting Location (New Campaign Step 3)"}
        </label>
        {readOnly ? (
          <div className="editable-field-box read-only" style={{ cursor: "default" }}>
            {matchedDefaultLoc
              ? matchedDefaultLoc.name
              : rawDefaultLocId
                ? "Previous / removed location"
                : isWorldBundled
                  ? "World Starting Location (Default)"
                  : "Player Starting Location (Default)"}
          </div>
        ) : (
          <>
            <select
              aria-label="Default Starting Location"
              className="field-select"
              value={matchedDefaultLoc ? matchedDefaultLoc.id : ""}
              disabled={!linkedWorld || charStartLocations.length === 0}
              onChange={(e) =>
                handleFieldChange("default_starting_location_id", e.target.value || null)
              }
            >
              <option value="">
                {isWorldBundled
                  ? "World Starting Location (Default)"
                  : "Player Starting Location (Default)"}
              </option>
              <GroupedLocationOptions
                locations={charStartLocations}
                containers={linkedWorld?.containers}
                formatOptionLabel={(loc) =>
                  `${loc.name}${isWorldBundled && loc.is_starting_location ? " (Start)" : ""}`
                }
              />
            </select>
            {!linkedWorld ? (
              <span style={{ fontSize: "0.72rem", color: "var(--text-muted)" }}>
                Link a Home World above to assign a default starting location.
              </span>
            ) : charStartLocations.length === 0 ? (
              <span style={{ fontSize: "0.72rem", color: "var(--text-muted)" }}>
                No Character Starting Locations flagged on this world yet — mark rooms in the World Map Editor.
              </span>
            ) : rawDefaultLocId && !matchedDefaultLoc ? (
              <span style={{ fontSize: "0.72rem", color: "var(--accent-amber)" }}>
                Previously assigned starting location is no longer available; saving resets to Player Starting Location.
              </span>
            ) : null}
          </>
        )}
      </div>

      {/* Default Daily Routine */}
      <CharacterDefaultRoutineSection
        characterId={characterId}
        characterName={data.name}
        characterSummary={data.tagline || data.character_bio}
        defaultStartingLocationId={matchedDefaultLoc ? matchedDefaultLoc.id : null}
        defaultRoutine={data.default_routine ?? null}
        linkedWorld={linkedWorld}
        readOnly={readOnly}
        onSuggestRoutine={onSuggestRoutine}
        onChange={(nextRoutine) => handleFieldChange("default_routine", nextRoutine)}
      />

      {/* Evocative Tagline */}
      <ClickToEditField
        label="Evocative Tagline"
        value={data.tagline}
        readOnly={readOnly}
        onChange={(val) => handleFieldChange("tagline", val)}
      />

      {/* Demographics Group: Species, Sex, Pronouns, Age */}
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
        <div style={{ fontSize: "0.78rem", fontWeight: 600, color: "var(--accent-amber)" }}>
          Demographics & Identity
        </div>

        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
          {/* Species / Heritage */}
          <ClickToEditField
            label="Species / Heritage"
            value={speciesValue}
            placeholder="Click to set species (e.g. Human, Cyborg...)"
            readOnly={readOnly}
            suggestions={speciesShortcuts}
            onChange={(val) => handleFieldChange("species", val)}
          />

          {/* Age (with opt-in secret toggle) */}
          <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6 }}>
              <span style={{ fontSize: "0.75rem", color: "var(--text-secondary)", fontWeight: 500 }}>
                Age
              </span>
              {readOnly ? (
                ageIsSecret ? (
                  <span className="badge" style={{ fontSize: "0.66rem", padding: "1px 6px", color: "var(--accent-amber)" }}>
                    <Lock size={10} /> Secret
                  </span>
                ) : null
              ) : (
                <button
                  type="button"
                  className="btn btn-sm"
                  style={{
                    fontSize: "0.68rem",
                    padding: "1px 6px",
                    color: ageIsSecret ? "var(--accent-amber)" : "var(--accent-emerald)",
                  }}
                  onClick={() => handleFieldChange("age_is_secret", !ageIsSecret)}
                  title={
                    ageIsSecret
                      ? "Age is concealed until disclosed in-game"
                      : "Age is publicly apparent"
                  }
                >
                  {ageIsSecret ? <EyeOff size={11} /> : <Eye size={11} />}
                  {ageIsSecret ? "Secret" : "Public"}
                </button>
              )}
            </div>
            <ClickToEditField
              value={ageValue}
              placeholder="Click to set age (e.g. 28, Unknown, Ageless...)"
              readOnly={readOnly}
              suggestions={ageShortcuts}
              onChange={(val) => handleFieldChange("age", val)}
            />
          </div>
        </div>

        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
          {/* Sex */}
          <ClickToEditField
            label="Sex"
            value={sexValue}
            placeholder="Click to set sex (e.g. Male, Female, Other...)"
            readOnly={readOnly}
            suggestions={sexShortcuts}
            onChange={(val) => handleFieldChange("sex", val)}
          />

          {/* Pronouns */}
          <ClickToEditField
            label="Pronouns"
            value={pronounsValue}
            placeholder="Click to set pronouns (e.g. he/him, she/her...)"
            readOnly={readOnly}
            suggestions={pronounShortcuts}
            onChange={(val) => handleFieldChange("pronouns", val)}
          />
        </div>
      </div>

      {/* Character Bio / Concept */}
      <ClickToEditField
        label="Character Bio / High Concept (Role, Background & Reputation)"
        readOnlyLabel="Character Bio"
        value={bioValue}
        readOnly={readOnly}
        multiline
        rows={3}
        placeholder="High-level public background, origins, and core concept..."
        onChange={(val) => {
          handleFieldChange("character_bio", val);
        }}
      />

      {/* Creator & Tags */}
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
        <ClickToEditField
          label="Creator / Author"
          placeholder="Author name, handle, or contact"
          value={data.creator ?? ""}
          readOnly={readOnly}
          onChange={(val) => handleFieldChange("creator", val)}
        />
        <div className="field-group">
          <label>Character Tags</label>
          {readOnly ? (
            <div className="editable-field-box read-only" style={{ cursor: "default", display: "flex", flexWrap: "wrap", gap: 6 }}>
              {tagsValue.length > 0 ? (
                tagsValue.map((t, idx) => (
                  <span
                    key={idx}
                    className="badge"
                    style={{ fontSize: "0.75rem", padding: "2px 8px" }}
                  >
                    #{t}
                  </span>
                ))
              ) : (
                <span style={{ color: "var(--text-muted)", fontStyle: "italic" }}>—</span>
              )}
            </div>
          ) : (
            <TagChipsInput
              value={tagsValue}
              onChange={(next) => handleFieldChange("tags", next)}
              placeholder="e.g. cyberpunk, medic, ally (press comma or enter)"
              accentVariant="cyan"
            />
          )}
        </div>
      </div>

      {/* Address Aliases (for @mentions / natural scene addressing) */}
      <div className="field-group">
        <label>
          Address Aliases (role or nickname phrases players can address them by, e.g. bartender, boss)
        </label>
        {readOnly ? (
          <div className="editable-field-box read-only" style={{ cursor: "default", display: "flex", flexWrap: "wrap", gap: 6 }}>
            {addressAliasesValue.length > 0 ? (
              addressAliasesValue.map((alias, idx) => (
                <span
                  key={idx}
                  className="badge badge-amber"
                  style={{ fontSize: "0.75rem", padding: "2px 8px" }}
                >
                  @{alias}
                </span>
              ))
            ) : (
              <span style={{ color: "var(--text-muted)", fontStyle: "italic" }}>—</span>
            )}
          </div>
        ) : (
          <TagChipsInput
            value={addressAliasesValue}
            onChange={(next) => handleFieldChange("address_aliases", next)}
            placeholder="e.g. bartender, boss, chef (press comma or enter)"
            accentVariant="amber"
          />
        )}
      </div>

      {/* Creator Notes */}
      <ClickToEditField
        label="Creator Notes (Built-in usage notes; viewable in User Notes)"
        readOnlyLabel="Creator Notes"
        value={data.creator_notes ?? ""}
        readOnly={readOnly}
        multiline
        rows={2}
        placeholder="Add roleplay guidance, scenario hints, or recommended model settings..."
        onChange={(val) => handleFieldChange("creator_notes", val)}
      />

      {/* Initial Message */}
      <ClickToEditField
        label="Initial Message (Turn 0 Opening Scene Prose)"
        readOnlyLabel="Opening Scene Message"
        value={data.initial_message ?? ""}
        readOnly={readOnly}
        multiline
        rows={4}
        placeholder="Opening scene narrative and dialogue when starting a campaign..."
        onChange={(val) => handleFieldChange("initial_message", val)}
      />
    </div>
  );
};
