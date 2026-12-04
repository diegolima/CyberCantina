import React from "react";
import { Lock, Plus, Search, UserCheck, Users, X } from "lucide-react";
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
}) => (
  <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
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
        At least 1 required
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

    {selectedCharIds.length === 0 && (
      <div style={{ fontSize: "0.74rem", color: "#fda4af" }}>
        Please select at least one character to participate in this campaign.
      </div>
    )}
  </div>
);
