import React, { useEffect, useId, useMemo, useRef, useState } from "react";
import { useModalDialog } from "../hooks/useModalDialog";
import {
  ArrowUpCircle,
  Check,
  Download,
  FolderKanban,
  Globe,
  Plus,
  Search,
  Trash2,
  UserCheck,
  Users,
  X,
} from "lucide-react";
import {
  CampaignRecord,
  CharacterRecord,
  PersonaRecord,
  WorldRecord,
} from "../types";
import { EntityCategory, getEntityPrimaryImage } from "../utils/entityImages";
import {
  buildCharacterWorldFilterOptions,
  buildWorldMap,
  type CharacterWorldFilterValue,
  filterCharactersWithWorld,
  resolveEffectiveWorldFilter,
} from "../utils/characterWorldFilter";
import { CharacterWorldBadge } from "./shared/CharacterWorldBadge";
import { WorldFilterSelect } from "./shared/WorldFilterSelect";

export interface HomeEntityPickerModalProps {
  category: EntityCategory;
  personas: PersonaRecord[];
  characters: CharacterRecord[];
  worlds: WorldRecord[];
  campaigns: CampaignRecord[];
  activePersonaId?: string;
  onClose: () => void;
  onSelectCampaign: (campaign: CampaignRecord) => void;
  onSelectCharacter: (character: CharacterRecord) => void;
  onSelectWorld: (world: WorldRecord) => void;
  onSelectPersona: (persona: PersonaRecord) => void;
  onNewClick: (category: EntityCategory) => void;
  onExportCampaign?: (campaign: CampaignRecord) => void;
  onDeleteCampaign?: (campaign: CampaignRecord) => void;
  onDeleteCharacter?: (character: CharacterRecord) => void;
  onDeleteWorld?: (world: WorldRecord) => void;
  onUpdateCharacter?: (character: CharacterRecord) => void;
  onUpdateWorld?: (world: WorldRecord) => void;
  onDeletePersona?: (persona: PersonaRecord) => void;
}

export const HomeEntityPickerModal: React.FC<HomeEntityPickerModalProps> = ({
  category,
  personas,
  characters,
  worlds,
  campaigns,
  activePersonaId,
  onClose,
  onSelectCampaign,
  onSelectCharacter,
  onSelectWorld,
  onSelectPersona,
  onNewClick,
  onExportCampaign,
  onDeleteCampaign,
  onDeleteCharacter,
  onDeleteWorld,
  onUpdateCharacter,
  onUpdateWorld,
  onDeletePersona,
}) => {
  const [searchQuery, setSearchQuery] = useState("");
  const [worldFilter, setWorldFilter] = useState<CharacterWorldFilterValue>("");
  const [failedThumbUrls, setFailedThumbUrls] = useState<Record<string, boolean>>({});
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const titleId = useId();
  useModalDialog({
    isOpen: true,
    onClose,
    dialogRef,
  });

  useEffect(() => {
    setWorldFilter("");
  }, [category]);

  const categoryMeta = useMemo(() => {
    switch (category) {
      case "personas":
        return {
          title: "Personas",
          singular: "Persona",
          icon: <UserCheck size={18} color="var(--accent-emerald)" />,
          accentColor: "var(--accent-emerald)",
        };
      case "characters":
        return {
          title: "Characters",
          singular: "Character",
          icon: <Users size={18} color="var(--accent-amber)" />,
          accentColor: "var(--accent-amber)",
        };
      case "worlds":
        return {
          title: "Worlds",
          singular: "World",
          icon: <Globe size={18} color="var(--accent-cyan)" />,
          accentColor: "var(--accent-cyan)",
        };
      case "campaigns":
        return {
          title: "Campaigns",
          singular: "Campaign",
          icon: <FolderKanban size={18} color="var(--accent-violet)" />,
          accentColor: "var(--accent-violet)",
        };
    }
  }, [category]);

  const worldMap = useMemo(() => buildWorldMap(worlds), [worlds]);

  const activeCharacterWorlds = useMemo(
    () => worlds.filter((w) => !w.pending_deletion),
    [worlds]
  );

  const characterWorldMap = useMemo(
    () => buildWorldMap(activeCharacterWorlds),
    [activeCharacterWorlds]
  );

  const characterWorldFilterOptions = useMemo(
    () => buildCharacterWorldFilterOptions(characters, characterWorldMap),
    [characters, characterWorldMap]
  );

  const effectiveWorldFilter = useMemo(
    () => resolveEffectiveWorldFilter(worldFilter, characterWorldFilterOptions),
    [worldFilter, characterWorldFilterOptions]
  );

  const toggleCharacterWorldFilter = (targetWorldId: string) => {
    setWorldFilter((prev) =>
      resolveEffectiveWorldFilter(prev, characterWorldFilterOptions) === targetWorldId
        ? ""
        : targetWorldId
    );
  };

  const charMap = useMemo(() => {
    const map = new Map<string, CharacterRecord>();
    characters.forEach((c) => map.set(c.id, c));
    return map;
  }, [characters]);

  const filteredItems = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    switch (category) {
      case "personas":
        return personas.filter(
          (p) =>
            !q ||
            p.name.toLowerCase().includes(q) ||
            (p.species && p.species.toLowerCase().includes(q)) ||
            (p.persona_bio && p.persona_bio.toLowerCase().includes(q)) ||
            (p.tags && p.tags.some((t) => t.toLowerCase().includes(q))) ||
            (p.build_and_height && p.build_and_height.toLowerCase().includes(q)) ||
            (p.physical_appearance && p.physical_appearance.toLowerCase().includes(q))
        );
      case "characters":
        return filterCharactersWithWorld(characters, characterWorldMap, {
          query: searchQuery,
          worldFilter: effectiveWorldFilter,
          includeTagline: true,
        });
      case "worlds":
        return worlds.filter(
          (w) =>
            !q ||
            w.name.toLowerCase().includes(q) ||
            (w.global_rules?.genre && w.global_rules.genre.toLowerCase().includes(q))
        );
      case "campaigns":
        return campaigns.filter((camp) => {
          if (!q) return true;
          const matchName = camp.name.toLowerCase().includes(q);
          const w = worldMap.get(camp.world_id);
          const c = camp.character_id ? charMap.get(camp.character_id) : undefined;
          const matchWorld = w?.name.toLowerCase().includes(q);
          const matchChar = c?.name.toLowerCase().includes(q);
          return Boolean(matchName || matchWorld || matchChar);
        });
    }
  }, [
    category,
    personas,
    characters,
    worlds,
    campaigns,
    searchQuery,
    effectiveWorldFilter,
    worldMap,
    characterWorldMap,
    charMap,
  ]);

  const hasActiveFilter = Boolean(
    searchQuery.trim() || (category === "characters" && effectiveWorldFilter)
  );

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        className="modal-panel"
        style={{ width: "min(720px, 94vw)", maxHeight: "88vh", display: "flex", flexDirection: "column" }}
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="modal-header" style={{ flexShrink: 0 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            {categoryMeta.icon}
            <span id={titleId} style={{ fontWeight: 700, fontSize: "1.05rem" }}>
              Select {categoryMeta.singular}
            </span>
            <span
              style={{
                fontSize: "0.72rem",
                color: "var(--text-muted)",
                background: "rgba(255, 255, 255, 0.05)",
                padding: "2px 8px",
                borderRadius: 9999,
                border: "1px solid var(--border-subtle)",
              }}
            >
              {filteredItems.length} available
            </span>
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <button
              type="button"
              className="btn btn-sm"
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 5,
                padding: "3px 9px",
                fontSize: "0.75rem",
                borderColor: categoryMeta.accentColor,
              }}
              onClick={() => {
                onClose();
                onNewClick(category);
              }}
              title={`Create new ${categoryMeta.singular}`}
            >
              <Plus size={12} color={categoryMeta.accentColor} />
              <span>New {categoryMeta.singular}</span>
            </button>
            <button type="button" className="btn" onClick={onClose} title="Close">
              <X size={15} />
            </button>
          </div>
        </div>

        {/* Search Bar */}
        <div style={{ padding: "12px 18px 4px 18px", flexShrink: 0 }}>
          <div className="character-filter-row">
            <div className="ui-search-wrap" style={{ margin: 0 }}>
              <Search size={14} className="ui-search-icon" />
              <input
                type="text"
                className="ui-search-input"
                placeholder={
                  category === "characters"
                    ? "Search characters, tags, or worlds..."
                    : `Search ${categoryMeta.title.toLowerCase()}...`
                }
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                autoFocus
              />
              {searchQuery && (
                <button
                  type="button"
                  className="ui-search-clear"
                  onClick={() => setSearchQuery("")}
                  title="Clear search"
                  aria-label="Clear search"
                >
                  <X size={12} />
                </button>
              )}
            </div>
            {category === "characters" && (
              <WorldFilterSelect
                value={effectiveWorldFilter}
                options={characterWorldFilterOptions}
                onChange={setWorldFilter}
              />
            )}
          </div>
        </div>

        {/* Items List */}
        <div
          className="modal-body"
          style={{
            flex: 1,
            overflowY: "auto",
            display: "flex",
            flexDirection: "column",
            gap: 8,
            padding: "12px 18px 18px 18px",
          }}
        >
          {filteredItems.length === 0 ? (
            <div
              style={{
                textAlign: "center",
                padding: "40px 20px",
                color: "var(--text-muted)",
                fontSize: "0.85rem",
              }}
            >
              <div style={{ marginBottom: 12, opacity: 0.5 }}>
                {categoryMeta.icon}
              </div>
              {hasActiveFilter ? (
                <div>
                  <div>
                    {searchQuery.trim() && category === "characters" && effectiveWorldFilter
                      ? `No characters match "${searchQuery}" in the selected world filter`
                      : searchQuery.trim()
                        ? `No ${categoryMeta.title.toLowerCase()} match "${searchQuery}"`
                        : `No ${categoryMeta.title.toLowerCase()} match the selected world filter`}
                  </div>
                  <div style={{ marginTop: 12 }}>
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => {
                        setSearchQuery("");
                        setWorldFilter("");
                      }}
                    >
                      Clear filters
                    </button>
                  </div>
                </div>
              ) : (
                <div>
                  No {categoryMeta.title.toLowerCase()} created yet.
                  <div style={{ marginTop: 12 }}>
                    <button
                      type="button"
                      className="btn"
                      onClick={() => {
                        onClose();
                        onNewClick(category);
                      }}
                    >
                      <Plus size={13} /> Create First {categoryMeta.singular}
                    </button>
                  </div>
                </div>
              )}
            </div>
          ) : (
            filteredItems.map((item: any) => {
              if (category === "campaigns") {
                const camp = item as CampaignRecord;
                const world = worldMap.get(camp.world_id);
                const char = camp.character_id ? charMap.get(camp.character_id) : undefined;
                const charName = char?.name ?? camp.character_name ?? (camp.character_id ? "Unknown" : "World Cast");
                const worldName = world?.name ?? camp.world_name ?? "Unknown";
                const charImg =
                  (char ? getEntityPrimaryImage("characters", char) : null) ??
                  camp.character_portrait_url ??
                  null;

                return (
                  <div
                    key={camp.id}
                    className="home-picker-item"
                    onClick={() => {
                      onClose();
                      onSelectCampaign(camp);
                    }}
                  >
                    <div className="home-picker-thumb">
                      {charImg ? (
                        <img src={charImg} alt={charName} loading="lazy" decoding="async" />
                      ) : (
                        <FolderKanban size={20} color="var(--accent-violet)" />
                      )}
                    </div>
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div className="home-picker-item-title">{camp.name}</div>
                      <div className="home-picker-item-sub">
                        <span>Companion: <strong style={{ color: "var(--accent-amber)" }}>{charName}</strong></span>
                        <span>•</span>
                        <span>World: <strong style={{ color: "var(--accent-cyan)" }}>{worldName}</strong></span>
                      </div>
                    </div>
                    <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                      <button
                        type="button"
                        className="btn btn-sm btn-amber"
                        onClick={(e) => {
                          e.stopPropagation();
                          onClose();
                          onSelectCampaign(camp);
                        }}
                      >
                        Launch
                      </button>
                      {onExportCampaign && (
                        <button
                          type="button"
                          className="btn btn-sm"
                          onClick={(e) => {
                            e.stopPropagation();
                            onClose();
                            onExportCampaign(camp);
                          }}
                          title={`Export campaign ${camp.name} (.zcc)`}
                        >
                          <Download size={13} />
                        </button>
                      )}
                      {onDeleteCampaign && (
                        <button
                          type="button"
                          className="btn btn-sm home-picker-delete-btn"
                          onClick={(e) => {
                            e.stopPropagation();
                            onClose();
                            onDeleteCampaign(camp);
                          }}
                          title={`Delete campaign ${camp.name}`}
                        >
                          <Trash2 size={13} />
                        </button>
                      )}
                    </div>
                  </div>
                );
              }

              if (category === "characters") {
                const char = item as CharacterRecord;
                const img = getEntityPrimaryImage("characters", char);
                const associatedWorld = char.world_id
                  ? characterWorldMap.get(char.world_id)
                  : undefined;

                return (
                  <div
                    key={char.id}
                    className="home-picker-item"
                    onClick={() => {
                      onClose();
                      onSelectCharacter(char);
                    }}
                  >
                    <div className="home-picker-thumb">
                      {img ? (
                        <img src={img} alt={char.name} loading="lazy" decoding="async" />
                      ) : (
                        <Users size={20} color="var(--accent-amber)" />
                      )}
                    </div>
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div className="home-picker-item-title">{char.name}</div>
                      <div className="home-picker-item-sub">
                        {char.tagline || char.core_persona || "AI Actor"}
                      </div>
                      {(associatedWorld || (char.tags && char.tags.length > 0)) && (
                        <div style={{ display: "flex", gap: 4, flexWrap: "wrap", alignItems: "center", marginTop: 4 }}>
                          {associatedWorld && (
                            <CharacterWorldBadge
                              worldId={associatedWorld.id}
                              worldName={associatedWorld.name}
                              active={effectiveWorldFilter === associatedWorld.id}
                              onToggle={toggleCharacterWorldFilter}
                            />
                          )}
                          {char.tags?.slice(0, 4).map((tag) => (
                            <span key={tag} className="tag-chip">
                              #{tag}
                            </span>
                          ))}
                        </div>
                      )}
                    </div>
                    <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                      {onUpdateCharacter &&
                        char.seed_update?.update_available &&
                        !char.seed_update.is_dismissed && (
                          <button
                            type="button"
                            className="btn btn-sm btn-amber home-picker-update-btn"
                            onClick={(e) => {
                              e.stopPropagation();
                              onClose();
                              onUpdateCharacter(char);
                            }}
                            title={`Update ${char.name} to v${char.seed_update.latest_version}`}
                          >
                            <ArrowUpCircle size={12} />
                            <span>Update</span>
                          </button>
                        )}
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={(e) => {
                          e.stopPropagation();
                          onClose();
                          onSelectCharacter(char);
                        }}
                      >
                        Inspect
                      </button>
                      {onDeleteCharacter && (
                        <button
                          type="button"
                          className="btn btn-sm home-picker-delete-btn"
                          onClick={(e) => {
                            e.stopPropagation();
                            onClose();
                            onDeleteCharacter(char);
                          }}
                          title={`Remove character ${char.name}`}
                        >
                          <Trash2 size={13} />
                        </button>
                      )}
                    </div>
                  </div>
                );
              }

              if (category === "worlds") {
                const world = item as WorldRecord;
                const img = getEntityPrimaryImage("worlds", world);

                return (
                  <div
                    key={world.id}
                    className="home-picker-item"
                    onClick={() => {
                      onClose();
                      onSelectWorld(world);
                    }}
                  >
                    <div className="home-picker-thumb">
                      {img && !failedThumbUrls[img] ? (
                        <img
                          src={img}
                          alt={world.name}
                          loading="lazy"
                          decoding="async"
                          onError={() =>
                            setFailedThumbUrls((prev) => ({ ...prev, [img]: true }))
                          }
                        />
                      ) : (
                        <Globe size={20} color="var(--accent-cyan)" />
                      )}
                    </div>
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div className="home-picker-item-title">{world.name}</div>
                      <div className="home-picker-item-sub">
                        <span>Genre: <strong>{world.global_rules?.genre || "Generic"}</strong></span>
                        <span>•</span>
                        <span>{world.locations?.length ?? 0} locations</span>
                        <span>•</span>
                        <span>{world.edges?.length ?? 0} links</span>
                      </div>
                    </div>
                    <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                      {onUpdateWorld &&
                        world.seed_update?.update_available &&
                        !world.seed_update.is_dismissed && (
                          <button
                            type="button"
                            className="btn btn-sm home-picker-update-btn is-cyan"
                            onClick={(e) => {
                              e.stopPropagation();
                              onClose();
                              onUpdateWorld(world);
                            }}
                            title={`Update ${world.name} to v${world.seed_update.latest_version}`}
                          >
                            <ArrowUpCircle size={12} />
                            <span>Update</span>
                          </button>
                        )}
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={(e) => {
                          e.stopPropagation();
                          onClose();
                          onSelectWorld(world);
                        }}
                      >
                        Inspect
                      </button>
                      {onDeleteWorld && (
                        <button
                          type="button"
                          className="btn btn-sm home-picker-delete-btn"
                          onClick={(e) => {
                            e.stopPropagation();
                            onClose();
                            onDeleteWorld(world);
                          }}
                          title={`Remove world ${world.name}`}
                        >
                          <Trash2 size={13} />
                        </button>
                      )}
                    </div>
                  </div>
                );
              }

              if (category === "personas") {
                const persona = item as PersonaRecord;
                const isActive = activePersonaId === persona.id;
                const img = getEntityPrimaryImage("personas", persona);

                return (
                  <div
                    key={persona.id}
                    className={`home-picker-item ${isActive ? "active-persona" : ""}`}
                    onClick={() => {
                      onClose();
                      onSelectPersona(persona);
                    }}
                  >
                    <div className="home-picker-thumb">
                      {img ? (
                        <img src={img} alt={persona.name} loading="lazy" decoding="async" />
                      ) : (
                        <UserCheck size={20} color="var(--accent-emerald)" />
                      )}
                    </div>
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                        <span className="home-picker-item-title">{persona.name}</span>
                        {isActive && (
                          <span
                            style={{
                              fontSize: "0.65rem",
                              color: "var(--accent-emerald)",
                              border: "1px solid var(--accent-emerald)",
                              padding: "1px 5px",
                              borderRadius: 4,
                              display: "inline-flex",
                              alignItems: "center",
                              gap: 3,
                            }}
                            title="Selected by default when starting new campaigns"
                          >
                            <Check size={10} /> Default
                          </span>
                        )}
                      </div>
                      <div className="home-picker-item-sub">
                        {persona.tagline ||
                          persona.persona_bio ||
                          persona.build_and_height ||
                          (persona.distinctive_features?.length
                            ? persona.distinctive_features.join(", ")
                            : "") ||
                          persona.physical_appearance ||
                          `${persona.species || "Human"} Protagonist`}
                        {persona.lore_entries ? ` • ${persona.lore_entries.length} lore entries` : ""}
                      </div>
                    </div>
                    <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={(e) => {
                          e.stopPropagation();
                          onClose();
                          onSelectPersona(persona);
                        }}
                      >
                        Edit
                      </button>
                      {onDeletePersona && (
                        <button
                          type="button"
                          className="btn btn-sm home-picker-delete-btn"
                          onClick={(e) => {
                            e.stopPropagation();
                            onClose();
                            onDeletePersona(persona);
                          }}
                          title={`Delete persona ${persona.name}`}
                        >
                          <Trash2 size={13} />
                        </button>
                      )}
                    </div>
                  </div>
                );
              }

              return null;
            })
          )}
        </div>
      </div>
    </div>
  );
};
