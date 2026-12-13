import React from "react";
import {
  BookOpen,
  ChevronDown,
  ChevronRight,
  Compass,
  Info,
  Layers,
  MapPin,
  Search,
  User,
  UserCheck,
  X,
} from "lucide-react";
import type { LoreNode, MechanicsSubcategoryId } from "../../../types";
import {
  CODEX_SECTIONS,
  MECHANICS_SECTION_META,
  extractLoreDisplayDateLabel,
  getLoreCategoryLabel,
  getLoreDisplayTitle,
  isEditableCodexSection,
  type CodexLocationTreeNode,
  type CodexMajorCharacterItem,
  type CodexSearchHit,
  type CodexSectionId,
  type CodexSectionMeta,
  type EditableCodexSectionId,
} from "../codexHelpers";
import type {
  MechanicsSearchHit,
  MechanicsTreeGroupNode,
} from "../mechanics/mechanicsHelpers";

export interface CodexMasterPaneProps {
  activeSection: CodexSectionId | null;
  activeSectionMeta: CodexSectionMeta | null;
  isCampaignMode: boolean;
  canEditWorldLore: boolean;
  unlockLore: boolean;
  activeLocationId?: string;
  isGlobalSearchMode: boolean;
  globalQuery: string;
  categoryQuery: string;
  selectedEntryKey: string | null;
  invalidCountsBySection: Record<EditableCodexSectionId, number>;
  globalSearchHits: CodexSearchHit[];
  globalMechanicsHits: MechanicsSearchHit[];
  totalGlobalSearchCount: number;
  editableLoreItems: Array<{ lore: LoreNode; isInvalid: boolean }>;
  locationRoots: CodexLocationTreeNode[];
  effectiveExpandedContainerIds: Set<string>;
  allLocationContainerIds: string[];
  majorCharacterItems: CodexMajorCharacterItem[];
  mechanicsRoots: MechanicsTreeGroupNode[];
  effectiveExpandedMechanicsSubcats: Set<MechanicsSubcategoryId>;
  allMechanicsSubcategoryIds: MechanicsSubcategoryId[];
  artifactUnlinkNotice: string | null;
  onOpenSection: (secId: CodexSectionId) => void;
  onChangeCategoryQuery: (query: string) => void;
  onClearGlobalSearch: () => void;
  onSearchAllFromCategory: (transferQuery: string) => void;
  onSetExpandedContainerIds: React.Dispatch<React.SetStateAction<Set<string>>>;
  onSetExpandedMechanicsSubcats: React.Dispatch<
    React.SetStateAction<Set<MechanicsSubcategoryId>>
  >;
  onSelectEntry: (key: string, options?: { clearCharFocus?: boolean; clearFrozen?: boolean }) => void;
  onSearchInputKeyDown: (
    e: React.KeyboardEvent<HTMLInputElement>,
    value: string,
    clear: () => void
  ) => void;
  onListKeyDown: (e: React.KeyboardEvent<HTMLDivElement>) => void;
}

export const MechanicsTreeRows: React.FC<{
  mechanicsRoots: MechanicsTreeGroupNode[];
  categoryQuery: string;
  selectedEntryKey: string | null;
  effectiveExpandedMechanicsSubcats: Set<MechanicsSubcategoryId>;
  onClearCategoryQuery: () => void;
  onToggleSubcat: (subcatId: MechanicsSubcategoryId) => void;
  onSelectKey: (key: string) => void;
}> = ({
  mechanicsRoots,
  categoryQuery,
  selectedEntryKey,
  effectiveExpandedMechanicsSubcats,
  onClearCategoryQuery,
  onToggleSubcat,
  onSelectKey,
}) => {
  if (mechanicsRoots.length === 0) {
    return (
      <div className="ui-empty-state ui-empty-state--fill">
        <span>No guides match &ldquo;{categoryQuery.trim()}&rdquo;.</span>
        <button type="button" className="btn btn-sm" onClick={onClearCategoryQuery}>
          Clear filter
        </button>
      </div>
    );
  }
  return (
    <>
      {mechanicsRoots.map((group) => {
        const isExpanded = effectiveExpandedMechanicsSubcats.has(group.subcategoryId);
        return (
          <React.Fragment key={group.key}>
            <div
              className="codex-list-row codex-mechanics-group-row"
              style={{ paddingLeft: 8 }}
              title={group.subcategory.description}
              onClick={() => onToggleSubcat(group.subcategoryId)}
            >
              <button
                type="button"
                className="codex-tree-toggle"
                aria-expanded={isExpanded}
                aria-label={
                  isExpanded
                    ? `Collapse ${group.subcategory.label}`
                    : `Expand ${group.subcategory.label}`
                }
                onClick={(e) => {
                  e.stopPropagation();
                  onToggleSubcat(group.subcategoryId);
                }}
              >
                {isExpanded ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
              </button>
              <span className="codex-list-row-title">{group.subcategory.label}</span>
              <span className="codex-mechanics-group-count">
                {group.children.length}
              </span>
            </div>
            {isExpanded &&
              group.children.map((leaf) => {
                const isSelected = selectedEntryKey === leaf.key;
                return (
                  <div
                    key={leaf.key}
                    role="option"
                    aria-selected={isSelected}
                    tabIndex={0}
                    className={`codex-list-row ${isSelected ? "active" : ""}`}
                    style={{ paddingLeft: 24 }}
                    onClick={() => onSelectKey(leaf.key)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        onSelectKey(leaf.key);
                      }
                    }}
                  >
                    <Compass
                      size={12}
                      color="var(--accent-cyan)"
                      style={{ flexShrink: 0 }}
                    />
                    <span className="codex-list-row-title">{leaf.title}</span>
                  </div>
                );
              })}
          </React.Fragment>
        );
      })}
    </>
  );
};

export const CodexMasterPane: React.FC<CodexMasterPaneProps> = ({
  activeSection,
  activeSectionMeta,
  isCampaignMode,
  canEditWorldLore,
  unlockLore,
  activeLocationId,
  isGlobalSearchMode,
  globalQuery,
  categoryQuery,
  selectedEntryKey,
  invalidCountsBySection,
  globalSearchHits,
  globalMechanicsHits,
  totalGlobalSearchCount,
  editableLoreItems,
  locationRoots,
  effectiveExpandedContainerIds,
  allLocationContainerIds,
  majorCharacterItems,
  mechanicsRoots,
  effectiveExpandedMechanicsSubcats,
  allMechanicsSubcategoryIds,
  artifactUnlinkNotice,
  onOpenSection,
  onChangeCategoryQuery,
  onClearGlobalSearch,
  onSearchAllFromCategory,
  onSetExpandedContainerIds,
  onSetExpandedMechanicsSubcats,
  onSelectEntry,
  onSearchInputKeyDown,
  onListKeyDown,
}) => {
  const toggleMechanicsSubcat = (subcatId: MechanicsSubcategoryId) => {
    onSetExpandedMechanicsSubcats((prev) => {
      const next = new Set(prev);
      if (next.has(subcatId)) next.delete(subcatId);
      else next.add(subcatId);
      return next;
    });
  };

  const renderLocationTreeNode = (
    node: CodexLocationTreeNode,
    depthIndent: number
  ): React.ReactNode => {
    const isExpanded =
      node.kind === "container" && effectiveExpandedContainerIds.has(node.id);
    const isSelected = selectedEntryKey === node.key;

    return (
      <React.Fragment key={node.key}>
        <div
          role="option"
          aria-selected={isSelected}
          tabIndex={0}
          className={`codex-list-row ${isSelected ? "active" : ""}`}
          style={{ paddingLeft: 8 + depthIndent * 14 }}
          onClick={() => onSelectEntry(node.key)}
          onKeyDown={(e) => {
            if (e.key === "Enter" || e.key === " ") {
              e.preventDefault();
              onSelectEntry(node.key);
            }
          }}
        >
          {node.kind === "container" ? (
            <>
              <button
                type="button"
                className="codex-tree-toggle"
                aria-label={isExpanded ? `Collapse ${node.name}` : `Expand ${node.name}`}
                onClick={(e) => {
                  e.stopPropagation();
                  onSetExpandedContainerIds((prev) => {
                    const next = new Set(prev);
                    if (next.has(node.id)) next.delete(node.id);
                    else next.add(node.id);
                    return next;
                  });
                }}
              >
                {isExpanded ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
              </button>
              <Layers size={12} color="var(--accent-cyan)" style={{ flexShrink: 0 }} />
            </>
          ) : (
            <MapPin size={12} color="var(--accent-cyan)" style={{ flexShrink: 0 }} />
          )}

          <span className="codex-list-row-title">{node.name}</span>

          <div className="codex-list-row-meta">
            {node.localLoreCount > 0 && (
              <span
                className="codex-lore-indicator"
                title={`${node.localLoreCount} local lore ${
                  node.localLoreCount === 1 ? "entry" : "entries"
                }`}
                aria-label={`${node.localLoreCount} local lore ${
                  node.localLoreCount === 1 ? "entry" : "entries"
                }`}
              >
                <BookOpen size={11} />
              </span>
            )}
            {node.kind === "location" && (
              <>
                {activeLocationId && node.id === activeLocationId && (
                  <span className="badge codex-badge--amber">Current</span>
                )}
                {node.location?.is_starting_location && (
                  <span className="badge codex-badge--emerald">Start</span>
                )}
                {(!isCampaignMode || unlockLore) &&
                  node.location?.is_character_starting_location &&
                  !node.location?.is_starting_location && (
                    <span className="badge codex-badge--location">Character Spawn</span>
                  )}
              </>
            )}
          </div>
        </div>

        {isExpanded &&
          node.children.map((child) => renderLocationTreeNode(child, depthIndent + 1))}
      </React.Fragment>
    );
  };

  return (
    <div className="codex-left-pane">
      {/* Category Switcher Pills */}
      <div className="codex-section-pills" role="tablist">
        {CODEX_SECTIONS.map((sec) => {
          const pillDisabled = sec.campaignOnly && !isCampaignMode;
          if (pillDisabled) return null;
          const isSelected = activeSection === sec.id;
          const inv =
            canEditWorldLore && isEditableCodexSection(sec.id)
              ? invalidCountsBySection[sec.id]
              : 0;
          return (
            <button
              key={sec.id}
              type="button"
              role="tab"
              aria-selected={isSelected}
              className={`codex-section-pill ${isSelected ? "active" : ""}`}
              onClick={() => onOpenSection(sec.id)}
            >
              <span>{sec.label}</span>
              {inv > 0 && <span className="codex-invalid-dot">!</span>}
            </button>
          );
        })}
        <span className="codex-pill-divider" aria-hidden="true" />
        <button
          type="button"
          role="tab"
          aria-selected={activeSection === "mechanics"}
          className={`codex-section-pill ${
            activeSection === "mechanics" ? "active" : ""
          }`}
          onClick={() => onOpenSection("mechanics")}
        >
          <span>{MECHANICS_SECTION_META.label}</span>
        </button>
      </div>

      {/* Category-Scoped Filter Input (mounted ONLY inside Category 2-Pane View) */}
      {activeSection !== null && (
        <div className="codex-left-filter-row">
          <div className="ui-search-wrap ui-search-wrap--codex" style={{ flex: 1 }}>
            <Search size={12} className="ui-search-icon" />
            <input
              type="text"
              className="ui-search-input ui-search-input--panel ui-search-input--cyan"
              placeholder={`Filter ${activeSectionMeta?.label ?? "entries"}...`}
              aria-label={`Filter ${activeSectionMeta?.label ?? "entries"}`}
              value={categoryQuery}
              onChange={(e) => onChangeCategoryQuery(e.target.value)}
              onKeyDown={(e) =>
                onSearchInputKeyDown(e, categoryQuery, () => onChangeCategoryQuery(""))
              }
            />
            {categoryQuery.length > 0 && (
              <button
                type="button"
                className="ui-search-clear"
                aria-label="Clear filter"
                onClick={() => onChangeCategoryQuery("")}
              >
                <X size={12} />
              </button>
            )}
          </div>
          <button
            type="button"
            className="btn btn-sm"
            style={{ fontSize: "0.68rem", padding: "4px 7px", whiteSpace: "nowrap" }}
            onClick={() => onSearchAllFromCategory(categoryQuery.trim())}
            title="Search across all Codex categories"
          >
            Search all
          </button>
        </div>
      )}

      {/* Locations Expand/Collapse Toolbar */}
      {activeSection === "locations" && allLocationContainerIds.length > 0 && (
        <div className="codex-tree-toolbar">
          <span style={{ fontSize: "0.7rem", color: "var(--text-muted)" }}>
            Hierarchy
          </span>
          <div style={{ display: "flex", gap: 6 }}>
            <button
              type="button"
              className="codex-link-btn"
              onClick={() => onSetExpandedContainerIds(new Set(allLocationContainerIds))}
            >
              Expand All
            </button>
            <button
              type="button"
              className="codex-link-btn"
              onClick={() => onSetExpandedContainerIds(new Set())}
            >
              Collapse All
            </button>
          </div>
        </div>
      )}

      {/* Game Mechanics Expand/Collapse Toolbar */}
      {activeSection === "mechanics" && allMechanicsSubcategoryIds.length > 0 && (
        <div className="codex-tree-toolbar">
          <span style={{ fontSize: "0.7rem", color: "var(--text-muted)" }}>
            Topics
          </span>
          <div style={{ display: "flex", gap: 6 }}>
            <button
              type="button"
              className="codex-link-btn"
              onClick={() =>
                onSetExpandedMechanicsSubcats(new Set(allMechanicsSubcategoryIds))
              }
            >
              Expand All
            </button>
            <button
              type="button"
              className="codex-link-btn"
              onClick={() => onSetExpandedMechanicsSubcats(new Set())}
            >
              Collapse All
            </button>
          </div>
        </div>
      )}

      {/* Scrollable Master List / Tree */}
      <div
        className="codex-list-scroll"
        role="listbox"
        aria-label="Codex entries"
        onKeyDown={onListKeyDown}
      >
        {isGlobalSearchMode ? (
          totalGlobalSearchCount === 0 ? (
            <div className="ui-empty-state ui-empty-state--fill">
              <span>No entries match &ldquo;{globalQuery.trim()}&rdquo;.</span>
              <button type="button" className="btn btn-sm" onClick={onClearGlobalSearch}>
                Clear search
              </button>
            </div>
          ) : (
            <>
              {globalSearchHits.map((hit) => {
                const isSelected = selectedEntryKey === hit.key;
                const tierText =
                  hit.matchTier === 1
                    ? "Title"
                    : hit.matchTier === 2
                      ? "Keyword"
                      : "Content";
                return (
                  <div
                    key={hit.key}
                    role="option"
                    aria-selected={isSelected}
                    tabIndex={0}
                    className={`codex-list-row ${isSelected ? "active" : ""}`}
                    onClick={() => onSelectEntry(hit.key, { clearCharFocus: true })}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        onSelectEntry(hit.key, { clearCharFocus: true });
                      }
                    }}
                  >
                    <span
                      className={`codex-list-row-title ${
                        hit.title === "Untitled Entry" ? "is-untitled" : ""
                      }`}
                    >
                      {hit.title}
                    </span>
                    <div className="codex-list-row-meta">
                      {hit.isInvalid && (
                        <span className="codex-invalid-dot" title="Incomplete entry">
                          !
                        </span>
                      )}
                      {hit.lore?.category === "history" && hit.lore.event_timestamp && (
                        <span className="badge codex-badge--muted" title={hit.lore.event_timestamp}>
                          {extractLoreDisplayDateLabel(hit.lore.event_timestamp)}
                        </span>
                      )}
                      {hit.lore?.category === "history" && hit.lore.is_major_event && (
                        <span className="badge codex-badge--amber">Major</span>
                      )}
                      <span className={`lore-cat-badge ${hit.badgeClass}`}>
                        {hit.badgeLabel}
                      </span>
                      <span className="codex-match-tier">{tierText}</span>
                    </div>
                  </div>
                );
              })}

              {globalMechanicsHits.length > 0 && (
                <>
                  <div className="codex-search-group-header">
                    Game Mechanics ({globalMechanicsHits.length})
                  </div>
                  {globalMechanicsHits.map((hit) => {
                    const isSelected = selectedEntryKey === hit.key;
                    const tierText =
                      hit.matchTier === 1
                        ? "Title"
                        : hit.matchTier === 2
                          ? "Keyword"
                          : "Content";
                    return (
                      <div
                        key={hit.key}
                        role="option"
                        aria-selected={isSelected}
                        tabIndex={0}
                        className={`codex-list-row ${isSelected ? "active" : ""}`}
                        onClick={() => onSelectEntry(hit.key, { clearCharFocus: true })}
                        onKeyDown={(e) => {
                          if (e.key === "Enter" || e.key === " ") {
                            e.preventDefault();
                            onSelectEntry(hit.key, { clearCharFocus: true });
                          }
                        }}
                      >
                        <Compass
                          size={12}
                          color="var(--accent-cyan)"
                          style={{ flexShrink: 0 }}
                        />
                        <span className="codex-list-row-title">{hit.title}</span>
                        <div className="codex-list-row-meta">
                          <span className="badge codex-badge--location">
                            {hit.badgeLabel}
                          </span>
                          <span className="codex-match-tier">{tierText}</span>
                        </div>
                      </div>
                    );
                  })}
                </>
              )}
            </>
          )
        ) : activeSection && isEditableCodexSection(activeSection) ? (
          editableLoreItems.length === 0 ? (
            <div className="ui-empty-state ui-empty-state--fill">
              {categoryQuery.trim() ? (
                <>
                  <span>No entries match &ldquo;{categoryQuery.trim()}&rdquo;.</span>
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => onChangeCategoryQuery("")}
                  >
                    Clear filter
                  </button>
                </>
              ) : (
                <span>No entries in this category yet.</span>
              )}
            </div>
          ) : (
            editableLoreItems.map(({ lore, isInvalid }) => {
              const isSelected = selectedEntryKey === lore.id;
              const displayTitle = getLoreDisplayTitle(lore.title);
              return (
                <div
                  key={lore.id}
                  role="option"
                  aria-selected={isSelected}
                  tabIndex={0}
                  className={`codex-list-row ${isSelected ? "active" : ""}`}
                  onClick={() => onSelectEntry(lore.id, { clearFrozen: true })}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault();
                      onSelectEntry(lore.id, { clearFrozen: true });
                    }
                  }}
                >
                  <span
                    className={`codex-list-row-title ${
                      !lore.title.trim() ? "is-untitled" : ""
                    }`}
                  >
                    {displayTitle}
                  </span>
                  <div className="codex-list-row-meta">
                    {isInvalid && canEditWorldLore && (
                      <span
                        className="codex-invalid-dot"
                        title="Missing title, content, or keywords"
                      >
                        !
                      </span>
                    )}
                    {lore.category === "history" && lore.event_timestamp && (
                      <span className="badge codex-badge--muted" title={lore.event_timestamp}>
                        {extractLoreDisplayDateLabel(lore.event_timestamp)}
                      </span>
                    )}
                    {lore.category === "history" && lore.is_major_event && (
                      <span className="badge codex-badge--amber">Major</span>
                    )}
                    <span className={`lore-cat-badge lore-cat-badge--${lore.category}`}>
                      {getLoreCategoryLabel(lore.category)}
                    </span>
                  </div>
                </div>
              );
            })
          )
        ) : activeSection === "locations" ? (
          locationRoots.length === 0 ? (
            <div className="ui-empty-state ui-empty-state--fill">
              {categoryQuery.trim() ? (
                <>
                  <span>No locations match &ldquo;{categoryQuery.trim()}&rdquo;.</span>
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => onChangeCategoryQuery("")}
                  >
                    Clear filter
                  </button>
                </>
              ) : (
                <span>No locations mapped yet.</span>
              )}
            </div>
          ) : (
            locationRoots.map((node) => renderLocationTreeNode(node, 0))
          )
        ) : activeSection === "major_characters" ? (
          majorCharacterItems.length === 0 ? (
            <div className="ui-empty-state ui-empty-state--fill">
              {categoryQuery.trim() ? (
                <>
                  <span>
                    No cast members match &ldquo;{categoryQuery.trim()}&rdquo;.
                  </span>
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => onChangeCategoryQuery("")}
                  >
                    Clear filter
                  </button>
                </>
              ) : (
                <span>No active persona or campaign characters.</span>
              )}
            </div>
          ) : (
            (() => {
              const primaryCastItems = majorCharacterItems.filter(
                (item) => item.group !== "world_bundled"
              );
              const bundledCastItems = majorCharacterItems.filter(
                (item) => item.group === "world_bundled"
              );
              const renderCastItem = (item: CodexMajorCharacterItem) => {
                const isSelected = selectedEntryKey === item.key;
                const isBundled = item.group === "world_bundled";
                return (
                  <div
                    key={item.key}
                    role="option"
                    aria-selected={isSelected}
                    tabIndex={0}
                    className={`codex-list-row ${isSelected ? "active" : ""}`}
                    onClick={() => onSelectEntry(item.key, { clearCharFocus: true })}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        onSelectEntry(item.key, { clearCharFocus: true });
                      }
                    }}
                  >
                    {item.kind === "persona" ? (
                      <UserCheck
                        size={12}
                        color="var(--accent-emerald)"
                        style={{ flexShrink: 0 }}
                      />
                    ) : (
                      <User
                        size={12}
                        color={isBundled ? "var(--accent-amber)" : "var(--accent-cyan)"}
                        style={{ flexShrink: 0 }}
                      />
                    )}
                    <span className="codex-list-row-title">{item.title}</span>
                    <div className="codex-list-row-meta">
                      {item.kind === "persona" ? (
                        <span className="badge codex-badge--persona">Persona</span>
                      ) : (
                        <>
                          {isBundled && (
                            <span className="badge codex-badge--amber">Local</span>
                          )}
                          {typeof item.characterEntry?.isPresent === "boolean" && (
                            <span
                              className={`badge ${
                                item.characterEntry.isPresent
                                  ? "codex-badge--emerald"
                                  : "codex-badge--violet"
                              }`}
                            >
                              {item.characterEntry.isPresent ? "Present" : "Elsewhere"}
                            </span>
                          )}
                        </>
                      )}
                    </div>
                  </div>
                );
              };
              return (
                <>
                  {primaryCastItems.map(renderCastItem)}
                  {bundledCastItems.length > 0 && (
                    <>
                      <div
                        className="codex-tree-toolbar"
                        style={{
                          marginTop: primaryCastItems.length > 0 ? 6 : 0,
                          borderTop:
                            primaryCastItems.length > 0
                              ? "1px solid var(--border-subtle)"
                              : undefined,
                          paddingTop: primaryCastItems.length > 0 ? 8 : undefined,
                          fontSize: "0.7rem",
                          color: "var(--accent-amber)",
                          fontWeight: 600,
                          textTransform: "uppercase",
                          letterSpacing: "0.04em",
                        }}
                      >
                        <span>World Cast / Locals</span>
                        <span>{bundledCastItems.length}</span>
                      </div>
                      {bundledCastItems.map(renderCastItem)}
                    </>
                  )}
                </>
              );
            })()
          )
        ) : activeSection === "mechanics" ? (
          <MechanicsTreeRows
            mechanicsRoots={mechanicsRoots}
            categoryQuery={categoryQuery}
            selectedEntryKey={selectedEntryKey}
            effectiveExpandedMechanicsSubcats={effectiveExpandedMechanicsSubcats}
            onClearCategoryQuery={() => onChangeCategoryQuery("")}
            onToggleSubcat={toggleMechanicsSubcat}
            onSelectKey={(key) => onSelectEntry(key)}
          />
        ) : null}
      </div>

      {artifactUnlinkNotice &&
        activeSection !== null &&
        !isEditableCodexSection(activeSection) && (
          <div className="codex-inline-notice" style={{ marginTop: 6 }}>
            <Info size={12} />
            <span>{artifactUnlinkNotice}</span>
          </div>
        )}
    </div>
  );
};
