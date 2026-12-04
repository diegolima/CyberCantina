import React from "react";
import { Compass, Search, X } from "lucide-react";
import type { MechanicsSubcategoryId } from "../../../types";
import type { MechanicsTreeGroupNode } from "../mechanics/mechanicsHelpers";
import { MechanicsTreeRows } from "./CodexMasterPane";

export interface CodexMobileTopicsSheetProps {
  mechanicsRoots: MechanicsTreeGroupNode[];
  categoryQuery: string;
  selectedEntryKey: string | null;
  effectiveExpandedMechanicsSubcats: Set<MechanicsSubcategoryId>;
  onClose: () => void;
  onChangeCategoryQuery: (query: string) => void;
  onSearchInputKeyDown: (
    e: React.KeyboardEvent<HTMLInputElement>,
    value: string,
    clear: () => void
  ) => void;
  onToggleSubcat: (subcatId: MechanicsSubcategoryId) => void;
  onSelectEntry: (key: string) => void;
}

export const CodexMobileTopicsSheet: React.FC<CodexMobileTopicsSheetProps> = ({
  mechanicsRoots,
  categoryQuery,
  selectedEntryKey,
  effectiveExpandedMechanicsSubcats,
  onClose,
  onChangeCategoryQuery,
  onSearchInputKeyDown,
  onToggleSubcat,
  onSelectEntry,
}) => (
  <div
    className="codex-mobile-topics-backdrop"
    role="dialog"
    aria-modal="true"
    aria-label="Game Mechanics Topics"
    onClick={onClose}
  >
    <div
      className="codex-mobile-topics-sheet"
      onClick={(e) => e.stopPropagation()}
    >
      <div className="codex-mobile-topics-header">
        <span className="codex-mobile-topics-title">
          <Compass size={14} color="var(--accent-cyan)" aria-hidden="true" />
          <span>Game Mechanics Topics</span>
        </span>
        <button
          type="button"
          className="btn btn-sm"
          aria-label="Close topics"
          onClick={onClose}
        >
          <X size={14} />
        </button>
      </div>

      <div className="codex-mobile-topics-search">
        <div className="ui-search-wrap" style={{ flex: 1 }}>
          <Search size={12} className="ui-search-icon" />
          <input
            type="text"
            className="ui-search-input ui-search-input--panel ui-search-input--cyan"
            placeholder="Filter Game Mechanics..."
            aria-label="Filter Game Mechanics topics"
            value={categoryQuery}
            onChange={(e) => onChangeCategoryQuery(e.target.value)}
            onKeyDown={(e) =>
              onSearchInputKeyDown(e, categoryQuery, () =>
                onChangeCategoryQuery("")
              )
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
      </div>

      <div
        className="codex-list-scroll codex-mobile-topics-list"
        role="listbox"
        aria-label="Game Mechanics topic list"
      >
        <MechanicsTreeRows
          mechanicsRoots={mechanicsRoots}
          categoryQuery={categoryQuery}
          selectedEntryKey={selectedEntryKey}
          effectiveExpandedMechanicsSubcats={effectiveExpandedMechanicsSubcats}
          onClearCategoryQuery={() => onChangeCategoryQuery("")}
          onToggleSubcat={onToggleSubcat}
          onSelectKey={onSelectEntry}
        />
      </div>
    </div>
  </div>
);
