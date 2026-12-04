import React, { useMemo, useState } from "react";
import { ChevronDown, ChevronRight, Expand, Search, Sparkles, X } from "lucide-react";
import {
  MAP_ICON_CATEGORIES,
  MAP_ICON_OPTIONS,
  filterMapIcons,
  getDefaultMapIconKey,
  getMapIconCategoryLabel,
  getMapIconOption,
  getSuggestedMapIcons,
  resolveMapIconComponent,
  type MapIconCategory,
  type MapIconOption,
} from "../mapIcons";

export const MapIconPicker: React.FC<{
  currentIconKey?: string | null;
  kind: "location" | "hub" | "container";
  depth?: 1 | 2 | 3 | 4;
  genre?: string;
  elementName?: string;
  elementTags?: string[];
  usedIconKeys?: string[];
  disabled?: boolean;
  onSelect: (iconKey: string | null) => void;
  onOpenBrowser?: () => void;
}> = ({
  currentIconKey,
  kind,
  depth,
  genre,
  elementName,
  elementTags,
  usedIconKeys = [],
  disabled = false,
  onSelect,
  onOpenBrowser,
}) => {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState<MapIconCategory | "all">("all");
  const [hoveredOption, setHoveredOption] = useState<MapIconOption | null>(null);

  const defaultKey = getDefaultMapIconKey(kind, depth);
  const effectiveKey = currentIconKey || defaultKey;
  const ActiveIcon = resolveMapIconComponent(currentIconKey, kind, depth);
  const activeOption = getMapIconOption(effectiveKey);

  const filteredIcons = useMemo(
    () => filterMapIcons(query, category),
    [query, category]
  );

  const suggestedIcons = useMemo(
    () =>
      getSuggestedMapIcons({
        kind,
        depth,
        genre,
        name: elementName,
        tags: elementTags,
        limit: 12,
      }),
    [kind, depth, genre, elementName, elementTags]
  );

  const usedIcons = useMemo(() => {
    const seen = new Set<string>();
    const list: MapIconOption[] = [];
    for (const k of usedIconKeys) {
      if (seen.has(k)) continue;
      const opt = getMapIconOption(k);
      if (opt) {
        seen.add(k);
        list.push(opt);
      }
    }
    return list;
  }, [usedIconKeys]);

  const showSections = query.trim() === "" && category === "all";
  const previewOption = hoveredOption ?? activeOption ?? null;

  const renderIconTile = (opt: MapIconOption, sectionPrefix: string) => {
    const Icon = opt.Icon;
    const isSelected = effectiveKey === opt.key;
    const catLabel = getMapIconCategoryLabel(opt.category);
    return (
      <button
        key={`${sectionPrefix}:${opt.key}`}
        type="button"
        role="option"
        aria-selected={isSelected}
        aria-label={`${opt.label} (${catLabel})`}
        title={`${opt.label} (${catLabel})`}
        onMouseEnter={() => setHoveredOption(opt)}
        onFocus={() => setHoveredOption(opt)}
        onMouseLeave={() => setHoveredOption(null)}
        onClick={() => {
          onSelect(opt.key);
          setOpen(false);
        }}
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          padding: 6,
          borderRadius: 5,
          border: isSelected
            ? "1px solid var(--accent-cyan)"
            : "1px solid transparent",
          background: isSelected
            ? "rgba(6, 182, 212, 0.18)"
            : "rgba(15, 23, 42, 0.55)",
          color: isSelected ? "#67e8f9" : "var(--text-secondary)",
          cursor: "pointer",
        }}
      >
        <Icon size={15} />
      </button>
    );
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
      <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
        <button
          type="button"
          className="btn"
          disabled={disabled}
          onClick={() => {
            setOpen((v) => !v);
            setHoveredOption(null);
          }}
          aria-expanded={open}
          aria-label="Choose map icon"
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: 6,
            padding: "4px 9px",
            fontSize: "0.73rem",
          }}
        >
          <ActiveIcon size={14} color="var(--accent-cyan)" />
          <span>{activeOption?.label ?? "Default Icon"}</span>
          {open ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
        </button>
        {onOpenBrowser && !disabled && (
          <button
            type="button"
            className="btn"
            style={{ padding: "3px 7px", fontSize: "0.68rem" }}
            onClick={() => {
              setOpen(false);
              onOpenBrowser();
            }}
            title={`Browse all ${MAP_ICON_OPTIONS.length} icons with full labels`}
          >
            <Expand size={11} /> Browse All
          </button>
        )}
        {currentIconKey && currentIconKey !== defaultKey && !disabled && (
          <button
            type="button"
            className="btn"
            style={{ padding: "3px 7px", fontSize: "0.68rem" }}
            onClick={() => {
              onSelect(null);
              setOpen(false);
            }}
            title="Reset to default icon for this node type"
          >
            Reset
          </button>
        )}
      </div>

      {open && !disabled && (
        <div
          style={{
            display: "flex",
            flexDirection: "column",
            gap: 6,
            padding: 7,
            background: "var(--bg-panel)",
            border: "1px solid var(--border-subtle)",
            borderRadius: 6,
          }}
          onKeyDown={(ev) => {
            if (ev.key === "Escape") {
              ev.preventDefault();
              ev.stopPropagation();
              setOpen(false);
            }
          }}
        >
          {/* Search input */}
          <div style={{ display: "flex", alignItems: "center", gap: 4 }}>
            <div style={{ position: "relative", flex: 1, display: "flex", alignItems: "center" }}>
              <Search
                size={12}
                color="var(--text-muted)"
                style={{ position: "absolute", left: 7, pointerEvents: "none" }}
              />
              <input
                type="text"
                aria-label="Filter map icons"
                placeholder="Search (tavern, dock, lab, crypt)..."
                value={query}
                onChange={(ev) => setQuery(ev.target.value)}
                className="field-input"
                style={{
                  width: "100%",
                  fontSize: "0.7rem",
                  padding: "4px 22px 4px 24px",
                }}
              />
              {query && (
                <button
                  type="button"
                  aria-label="Clear icon search"
                  onClick={() => setQuery("")}
                  style={{
                    position: "absolute",
                    right: 5,
                    background: "none",
                    border: "none",
                    color: "var(--text-muted)",
                    cursor: "pointer",
                    padding: 1,
                    display: "inline-flex",
                  }}
                >
                  <X size={11} />
                </button>
              )}
            </div>
          </div>

          {/* Category filter pills */}
          <div style={{ display: "flex", flexWrap: "wrap", gap: 3 }}>
            {[
              { id: "all" as const, shortLabel: "All" },
              ...MAP_ICON_CATEGORIES,
            ].map((cat) => {
              const active = category === cat.id;
              return (
                <button
                  key={cat.id}
                  type="button"
                  onClick={() => setCategory(cat.id)}
                  style={{
                    fontSize: "0.63rem",
                    padding: "2px 6px",
                    borderRadius: 999,
                    border: active
                      ? "1px solid var(--accent-cyan)"
                      : "1px solid var(--border-subtle)",
                    background: active
                      ? "rgba(6, 182, 212, 0.16)"
                      : "rgba(15, 23, 42, 0.45)",
                    color: active ? "#67e8f9" : "var(--text-muted)",
                    fontWeight: active ? 700 : 500,
                    cursor: "pointer",
                  }}
                >
                  {cat.shortLabel}
                </button>
              );
            })}
          </div>

          {/* Scrollable Icon Sections */}
          <div
            role="listbox"
            aria-label="Available map icons"
            style={{
              maxHeight: 225,
              overflowY: "auto",
              display: "flex",
              flexDirection: "column",
              gap: 8,
              paddingRight: 2,
            }}
          >
            {showSections ? (
              <>
                {usedIcons.length > 0 && (
                  <div>
                    <div
                      style={{
                        fontSize: "0.62rem",
                        fontWeight: 700,
                        color: "var(--text-muted)",
                        textTransform: "uppercase",
                        letterSpacing: "0.05em",
                        marginBottom: 4,
                      }}
                    >
                      Used in World
                    </div>
                    <div
                      style={{
                        display: "grid",
                        gridTemplateColumns: "repeat(6, minmax(0, 1fr))",
                        gap: 4,
                      }}
                    >
                      {usedIcons.map((opt) => renderIconTile(opt, "used"))}
                    </div>
                  </div>
                )}

                <div>
                  <div
                    style={{
                      fontSize: "0.62rem",
                      fontWeight: 700,
                      color: "#c084fc",
                      textTransform: "uppercase",
                      letterSpacing: "0.05em",
                      marginBottom: 4,
                      display: "flex",
                      alignItems: "center",
                      gap: 4,
                    }}
                  >
                    <Sparkles size={10} /> Suggested
                  </div>
                  <div
                    style={{
                      display: "grid",
                      gridTemplateColumns: "repeat(6, minmax(0, 1fr))",
                      gap: 4,
                    }}
                  >
                    {suggestedIcons.map((opt) => renderIconTile(opt, "suggested"))}
                  </div>
                </div>

                <div>
                  <div
                    style={{
                      fontSize: "0.62rem",
                      fontWeight: 700,
                      color: "var(--text-muted)",
                      textTransform: "uppercase",
                      letterSpacing: "0.05em",
                      marginBottom: 4,
                    }}
                  >
                    All Icons ({MAP_ICON_OPTIONS.length})
                  </div>
                  <div
                    style={{
                      display: "grid",
                      gridTemplateColumns: "repeat(6, minmax(0, 1fr))",
                      gap: 4,
                    }}
                  >
                    {MAP_ICON_OPTIONS.map((opt) => renderIconTile(opt, "all"))}
                  </div>
                </div>
              </>
            ) : filteredIcons.length === 0 ? (
              <div
                style={{
                  padding: "14px 8px",
                  textAlign: "center",
                  fontSize: "0.7rem",
                  color: "var(--text-muted)",
                }}
              >
                <div style={{ marginBottom: 6 }}>
                  No icons match &ldquo;{query.trim()}&rdquo;.
                </div>
                <button
                  type="button"
                  className="btn"
                  style={{ fontSize: "0.66rem", padding: "2px 8px" }}
                  onClick={() => {
                    setQuery("");
                    setCategory("all");
                  }}
                >
                  Show all icons
                </button>
              </div>
            ) : (
              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "repeat(6, minmax(0, 1fr))",
                  gap: 4,
                }}
              >
                {filteredIcons.map((opt) => renderIconTile(opt, "filtered"))}
              </div>
            )}
          </div>

          {/* Hover / active icon caption footer */}
          <div
            style={{
              borderTop: "1px solid var(--border-subtle)",
              paddingTop: 5,
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              gap: 6,
              fontSize: "0.66rem",
              color: "var(--text-secondary)",
            }}
          >
            <span
              style={{
                whiteSpace: "nowrap",
                overflow: "hidden",
                textOverflow: "ellipsis",
              }}
            >
              {previewOption
                ? `${previewOption.label} · ${getMapIconCategoryLabel(previewOption.category)}`
                : "Select an icon"}
            </span>
            {onOpenBrowser && (
              <button
                type="button"
                onClick={() => {
                  setOpen(false);
                  onOpenBrowser();
                }}
                style={{
                  background: "none",
                  border: "none",
                  color: "var(--accent-cyan)",
                  fontSize: "0.65rem",
                  fontWeight: 600,
                  cursor: "pointer",
                  padding: 0,
                  flexShrink: 0,
                }}
              >
                Browse all…
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  );
};
