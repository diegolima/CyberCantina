import React from "react";
import { Loader2, Lock, Plus, Search, UserCheck, Users, X } from "lucide-react";
import type { CampaignWizardStep } from "./newCampaignInitializers";
import type { CharacterRecord, PersonaRecord, WorldRecord } from "../../types";
import type {
  CharacterWorldFilterOptions,
  CharacterWorldFilterValue,
} from "../../utils/characterWorldFilter";
import { CharacterWorldBadge } from "../shared/CharacterWorldBadge";
import { WorldFilterSelect } from "../shared/WorldFilterSelect";

export interface NewCampaignStep1BasicsProps {
  campaignName: string;
  selectedWorldId: string;
  selectableWorlds: WorldRecord[];
  selectedPersonaId: string;
  personas: PersonaRecord[];
  selectedPersona: PersonaRecord | null;
  onChangeCampaignName: (name: string) => void;
  onChangeWorld: (worldId: string) => void;
  onChangePersonaId: (personaId: string) => void;
  onOpenNewPersona?: () => void;
}

export const NewCampaignStep1Basics: React.FC<NewCampaignStep1BasicsProps> = ({
  campaignName,
  selectedWorldId,
  selectableWorlds,
  selectedPersonaId,
  personas,
  selectedPersona,
  onChangeCampaignName,
  onChangeWorld,
  onChangePersonaId,
  onOpenNewPersona,
}) => (
  <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
    <div>
      <label
        style={{ fontSize: "0.82rem", fontWeight: 600, display: "block", marginBottom: 4 }}
      >
        Campaign Title
      </label>
      <input
        type="text"
        className="field-input"
        value={campaignName}
        onChange={(e) => onChangeCampaignName(e.target.value)}
        placeholder="e.g. Chronicles of The Sprawl"
        required
      />
    </div>

    <div>
      <label
        style={{ fontSize: "0.82rem", fontWeight: 600, display: "block", marginBottom: 4 }}
      >
        World Setting
      </label>
      <select
        className="field-select"
        value={selectedWorldId}
        onChange={(e) => onChangeWorld(e.target.value)}
        required
      >
        {selectableWorlds.map((w) => (
          <option key={w.id} value={w.id}>
            {w.name} ({w.locations.length} locations)
          </option>
        ))}
      </select>
    </div>

    <div>
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          marginBottom: 4,
        }}
      >
        <label
          style={{
            fontSize: "0.82rem",
            fontWeight: 600,
            display: "flex",
            alignItems: "center",
            gap: 6,
          }}
        >
          <UserCheck size={14} color="var(--accent-emerald)" />
          Player Persona (Your Identity)
        </label>
        {onOpenNewPersona && (
          <button
            type="button"
            className="btn"
            onClick={onOpenNewPersona}
            style={{
              fontSize: "0.72rem",
              padding: "2px 8px",
              display: "flex",
              alignItems: "center",
              gap: 4,
            }}
          >
            <Plus size={12} />
            New Persona
          </button>
        )}
      </div>

      <select
        className="field-select"
        value={selectedPersonaId}
        onChange={(e) => onChangePersonaId(e.target.value)}
      >
        <option value="">None (Standard Anonymous Protagonist)</option>
        {personas.map((p) => (
          <option key={p.id} value={p.id}>
            {p.name} {p.age ? `(Age ${p.age})` : ""} — {p.inventory?.length ?? 0} items,{" "}
            {p.lore_entries?.length ?? 0} lore
          </option>
        ))}
      </select>
    </div>

    {selectedPersona ? (
      <div
        style={{
          background: "rgba(16, 185, 129, 0.05)",
          border: "1px solid rgba(16, 185, 129, 0.2)",
          borderRadius: 6,
          padding: "10px 12px",
          fontSize: "0.78rem",
          display: "flex",
          flexDirection: "column",
          gap: 6,
        }}
      >
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 8,
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0 }}>
            {selectedPersona.portrait_url && (
              <img
                src={selectedPersona.portrait_url}
                alt={selectedPersona.name}
                loading="lazy"
                decoding="async"
                width={28}
                height={28}
                style={{
                  width: 28,
                  height: 28,
                  borderRadius: "50%",
                  objectFit: "cover",
                  border: "1px solid rgba(16, 185, 129, 0.4)",
                  flexShrink: 0,
                }}
              />
            )}
            <strong style={{ color: "var(--accent-emerald)" }}>
              {selectedPersona.name}
            </strong>
          </div>
          <span style={{ fontSize: "0.7rem", color: "var(--text-secondary)" }}>
            Frozen snapshot for this campaign
          </span>
        </div>
        <div style={{ color: "var(--text-secondary)", lineHeight: 1.4 }}>
          {selectedPersona.tagline ||
            selectedPersona.persona_bio ||
            selectedPersona.build_and_height ||
            (selectedPersona.distinctive_features?.length
              ? selectedPersona.distinctive_features.join(", ")
              : "") ||
            selectedPersona.physical_appearance ||
            "No persona description specified."}
        </div>
        <div
          style={{
            display: "flex",
            gap: 12,
            marginTop: 2,
            color: "var(--text-muted)",
            fontSize: "0.72rem",
          }}
        >
          <span>Equipped: {selectedPersona.equipped?.length ?? 0}</span>
          <span style={{ display: "flex", alignItems: "center", gap: 3 }}>
            <Lock size={10} /> Inventory: {selectedPersona.inventory?.length ?? 0}
          </span>
        </div>
      </div>
    ) : (
      <div
        style={{
          background: "rgba(255, 255, 255, 0.02)",
          border: "1px dashed var(--border-subtle)",
          borderRadius: 6,
          padding: "8px 12px",
          fontSize: "0.75rem",
          color: "var(--text-muted)",
        }}
      >
        No persona selected. Running with the default anonymous protagonist view.
      </div>
    )}
  </div>
);

export interface NewCampaignStep2CharactersProps {
  selectableCharacters: CharacterRecord[];
  visibleSelectableCharacters: CharacterRecord[];
  selectedCharIds: string[];
  charSearch: string;
  effectiveCharWorldFilter: CharacterWorldFilterValue;
  charWorldFilterOptions: CharacterWorldFilterOptions;
  selectedWorldId: string;
  selectableWorldMap: Map<string, WorldRecord>;
  onChangeSearch: (q: string) => void;
  onChangeWorldFilter: (val: CharacterWorldFilterValue) => void;
  onToggleWorldFilterBadge: (worldId: string) => void;
  onToggleChar: (charId: string) => void;
  onClearFilters: () => void;
  worldBundledCastCount?: number;
  includeWorldCast?: boolean;
  onChangeIncludeWorldCast?: (next: boolean) => void;
}

export const NewCampaignStep2Characters: React.FC<
  NewCampaignStep2CharactersProps
> = ({
  selectableCharacters,
  visibleSelectableCharacters,
  selectedCharIds,
  charSearch,
  effectiveCharWorldFilter,
  charWorldFilterOptions,
  selectedWorldId,
  selectableWorldMap,
  onChangeSearch,
  onChangeWorldFilter,
  onToggleWorldFilterBadge,
  onToggleChar,
  onClearFilters,
  worldBundledCastCount = 0,
  includeWorldCast = false,
  onChangeIncludeWorldCast,
}) => {
  const worldCastActive = includeWorldCast && worldBundledCastCount > 0;
  return (
  <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
    {worldBundledCastCount > 0 && onChangeIncludeWorldCast && (
      <label
        style={{
          display: "flex",
          alignItems: "flex-start",
          gap: 10,
          padding: "10px 12px",
          borderRadius: 8,
          border: includeWorldCast
            ? "1px solid rgba(245, 158, 11, 0.45)"
            : "1px solid var(--border-subtle)",
          background: includeWorldCast
            ? "rgba(245, 158, 11, 0.08)"
            : "rgba(255, 255, 255, 0.02)",
          cursor: "pointer",
        }}
      >
        <input
          type="checkbox"
          checked={includeWorldCast}
          onChange={(e) => onChangeIncludeWorldCast(e.target.checked)}
          style={{ marginTop: 3 }}
        />
        <span style={{ display: "flex", flexDirection: "column", gap: 2 }}>
          <span style={{ fontSize: "0.84rem", fontWeight: 600, color: "var(--accent-amber)" }}>
            Include world cast ({worldBundledCastCount}{" "}
            {worldBundledCastCount === 1 ? "character" : "characters"})
          </span>
          <span style={{ fontSize: "0.73rem", color: "var(--text-secondary)" }}>
            Include bundled supporting characters with their authored starting defaults (spoiler-free until met in play).
          </span>
        </span>
      </label>
    )}

    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
      <label
        style={{
          fontSize: "0.82rem",
          fontWeight: 600,
          display: "flex",
          alignItems: "center",
          gap: 6,
        }}
      >
        <Users size={14} color="var(--accent-emerald)" />
        Select Characters to Include ({selectedCharIds.length} selected)
      </label>
      <span style={{ fontSize: "0.72rem", color: "var(--text-secondary)" }}>
        {worldCastActive ? "Optional (world cast enabled)" : "At least 1 required"}
      </span>
    </div>

    {selectableCharacters.length > 0 && (
      <div className="character-filter-row">
        <div className="ui-search-wrap" style={{ margin: 0 }}>
          <Search size={13} className="ui-search-icon" />
          <input
            type="text"
            className="ui-search-input ui-search-input--compact ui-search-input--cyan"
            placeholder="Search characters, tags, or worlds..."
            value={charSearch}
            onChange={(e) => onChangeSearch(e.target.value)}
          />
          {charSearch && (
            <button
              type="button"
              className="ui-search-clear"
              onClick={() => onChangeSearch("")}
              title="Clear search"
              aria-label="Clear search"
            >
              <X size={12} />
            </button>
          )}
        </div>
        <WorldFilterSelect
          compact
          value={effectiveCharWorldFilter}
          options={charWorldFilterOptions}
          onChange={onChangeWorldFilter}
          highlightedWorldId={selectedWorldId}
        />
      </div>
    )}

    <div
      style={{
        display: "grid",
        gridTemplateColumns: "repeat(auto-fill, minmax(260px, 1fr))",
        gap: 8,
        maxHeight: "360px",
        overflowY: "auto",
        paddingRight: 4,
      }}
    >
      {visibleSelectableCharacters.map((char) => {
        const isSelected = selectedCharIds.includes(char.id);
        const associatedWorld = char.world_id
          ? selectableWorldMap.get(char.world_id)
          : undefined;
        return (
          <div
            key={char.id}
            onClick={() => onToggleChar(char.id)}
            style={{
              display: "flex",
              alignItems: "center",
              gap: 10,
              padding: "8px 10px",
              borderRadius: 6,
              border: isSelected
                ? "1px solid var(--accent-emerald)"
                : "1px solid var(--border-subtle)",
              background: isSelected
                ? "rgba(16, 185, 129, 0.08)"
                : "rgba(255, 255, 255, 0.02)",
              cursor: "pointer",
              transition: "all 0.15s ease",
            }}
          >
            <input
              type="checkbox"
              checked={isSelected}
              onClick={(e) => e.stopPropagation()}
              onChange={() => onToggleChar(char.id)}
              style={{ cursor: "pointer" }}
            />
            <div
              style={{
                flex: 1,
                minWidth: 0,
                display: "flex",
                flexDirection: "column",
                gap: 3,
              }}
            >
              <div
                style={{
                  fontWeight: 600,
                  fontSize: "0.82rem",
                  color: isSelected ? "var(--accent-emerald)" : "var(--text-primary)",
                  overflow: "hidden",
                  textOverflow: "ellipsis",
                  whiteSpace: "nowrap",
                }}
              >
                {char.name}
              </div>
              <div
                style={{
                  fontSize: "0.72rem",
                  color: "var(--text-secondary)",
                  overflow: "hidden",
                  textOverflow: "ellipsis",
                  whiteSpace: "nowrap",
                }}
              >
                {char.tagline || char.core_persona?.slice(0, 50) || "No description"}
              </div>
              {associatedWorld && (
                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    gap: 4,
                    flexWrap: "wrap",
                  }}
                >
                  <CharacterWorldBadge
                    compact
                    worldId={associatedWorld.id}
                    worldName={associatedWorld.name}
                    active={effectiveCharWorldFilter === associatedWorld.id}
                    onToggle={onToggleWorldFilterBadge}
                  />
                </div>
              )}
            </div>
          </div>
        );
      })}
      {selectableCharacters.length > 0 && visibleSelectableCharacters.length === 0 && (
        <div
          className="ui-empty-state ui-empty-state--compact ui-empty-state--dashed"
          style={{ gridColumn: "1 / -1" }}
        >
          <div>
            {charSearch.trim() && effectiveCharWorldFilter
              ? `No characters matching "${charSearch}" in the selected world filter.`
              : charSearch.trim()
                ? `No characters matching "${charSearch}".`
                : "No characters match the selected world filter."}
          </div>
          <div style={{ marginTop: 8 }}>
            <button type="button" className="btn btn-sm" onClick={onClearFilters}>
              Clear filters
            </button>
          </div>
        </div>
      )}
    </div>

    {selectedCharIds.length === 0 && !worldCastActive && (
      <div style={{ fontSize: "0.74rem", color: "#fda4af" }}>
        Please select at least one character to participate in this campaign.
      </div>
    )}
  </div>
  );
};

export const NewCampaignPreparingOverlay: React.FC<{
  startFocus: "world" | "character";
}> = ({ startFocus }) => (
  <div
    style={{
      position: "absolute",
      inset: 0,
      background: "rgba(10, 14, 23, 0.88)",
      backdropFilter: "blur(4px)",
      zIndex: 50,
      display: "flex",
      flexDirection: "column",
      alignItems: "center",
      justifyContent: "center",
      gap: 14,
      padding: 24,
      textAlign: "center",
    }}
  >
    <Loader2
      size={36}
      color="var(--accent-emerald)"
      className="spin"
      style={{ animation: "spin 1.2s linear infinite" }}
    />
    <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
      <span
        style={{
          fontSize: "1.05rem",
          fontWeight: 600,
          color: "var(--text-primary)",
        }}
      >
        Preparing campaign...
      </span>
      <span
        style={{
          fontSize: "0.82rem",
          color: "var(--text-secondary)",
          maxWidth: 380,
          lineHeight: 1.45,
        }}
      >
        {startFocus === "world"
          ? "Staging participant characters into their starting locations. This may take a few moments."
          : "Initializing world timeline snapshots and baseline states."}
      </span>
    </div>
  </div>
);

export const NewCampaignStepBadges: React.FC<{
  step: CampaignWizardStep;
  selectedCharCount: number;
  canProceedCast?: boolean;
  isSubmitting: boolean;
  onSelectStep: (step: CampaignWizardStep) => void;
}> = ({ step, selectedCharCount, canProceedCast, isSubmitting, onSelectStep }) => {
  const castReady = canProceedCast ?? selectedCharCount > 0;
  const pillStyle = (num: CampaignWizardStep, gated = false): React.CSSProperties => ({
    cursor: (gated && !castReady) || isSubmitting ? (gated ? "not-allowed" : "default") : "pointer",
    background: step === num ? "var(--accent-emerald)" : "rgba(255, 255, 255, 0.05)",
    color: step === num ? "#000" : "var(--text-secondary)",
    opacity: gated && !castReady ? 0.5 : 1,
    fontSize: "0.7rem",
    padding: "2px 7px",
  });
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 5, flexWrap: "wrap" }}>
      <button
        type="button"
        className={`badge ${step === 1 ? "badge--active" : ""}`}
        onClick={() => !isSubmitting && onSelectStep(1)}
        style={pillStyle(1)}
      >
        1. Setup
      </button>
      <button
        type="button"
        className={`badge ${step === 2 ? "badge--active" : ""}`}
        onClick={() => !isSubmitting && onSelectStep(2)}
        style={pillStyle(2)}
      >
        2. Characters ({selectedCharCount})
      </button>
      <button
        type="button"
        className={`badge ${step === 3 ? "badge--active" : ""}`}
        onClick={() => {
          if (!isSubmitting && castReady) onSelectStep(3);
        }}
        disabled={!castReady}
        style={pillStyle(3, true)}
      >
        3. Locations &amp; Parties
      </button>
      <button
        type="button"
        className={`badge ${step === 4 ? "badge--active" : ""}`}
        onClick={() => {
          if (!isSubmitting && castReady) onSelectStep(4);
        }}
        disabled={!castReady}
        style={pillStyle(4, true)}
      >
        4. Opening Scene
      </button>
    </div>
  );
};
