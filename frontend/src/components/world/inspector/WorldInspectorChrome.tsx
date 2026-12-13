import React from "react";
import {
  AlertTriangle,
  ArrowUpCircle,
  BookOpen,
  Check,
  Compass,
  Globe,
  Image as ImageIcon,
  SlidersHorizontal,
  Upload,
  Users,
  X,
} from "lucide-react";
import type { WorldRecord } from "../../../types";
import type { WorldTab } from "../../../types/appShell";
import { SplitSaveButton } from "../../shared/SplitSaveButton";

export interface WorldInspectorHeaderAndTabsProps {
  titleId: string;
  mode: "inspector" | "wizard" | "campaign";
  isCampaignMode: boolean;
  campaignUnlockLore: boolean;
  world: WorldRecord;
  activeTab: WorldTab;
  mediaImageCount: number;
  bundledCastCount?: number;
  locationCount: number;
  invalidLocationLoreCount: number;
  loreCount: number;
  invalidWorldLoreCount: number;
  unsupportedKeysCount: number;
  stagedUnsupportedDeletesCount: number;
  onSelectTab: (tab: WorldTab) => void;
  onRequestClose: () => void;
  onRequestSeedUpdate?: (world: WorldRecord) => void;
  workspaceGmTrigger?: React.ReactNode;
}

export const WorldInspectorHeaderAndTabs: React.FC<
  WorldInspectorHeaderAndTabsProps
> = ({
  titleId,
  mode,
  isCampaignMode,
  campaignUnlockLore,
  world,
  activeTab,
  mediaImageCount,
  bundledCastCount = 0,
  locationCount,
  invalidLocationLoreCount,
  loreCount,
  invalidWorldLoreCount,
  unsupportedKeysCount,
  stagedUnsupportedDeletesCount,
  onSelectTab,
  onRequestClose,
  onRequestSeedUpdate,
  workspaceGmTrigger,
}) => (
  <>
    <div className="modal-header">
      <span id={titleId} style={{ display: "flex", alignItems: "center", gap: 8 }}>
        <Globe size={18} color="var(--accent-cyan)" />
        World Sheet
        {isCampaignMode && campaignUnlockLore && (
          <span
            style={{
              fontSize: "0.7rem",
              color: "var(--accent-amber)",
              background: "rgba(245, 158, 11, 0.14)",
              border: "1px solid rgba(245, 158, 11, 0.45)",
              padding: "2px 8px",
              borderRadius: 999,
              fontWeight: 600,
            }}
          >
            GM Mode Active
          </span>
        )}
        {mode === "wizard" && (
          <span
            style={{
              fontSize: "0.72rem",
              color: "var(--accent-cyan)",
              background: "rgba(34, 211, 238, 0.1)",
              border: "1px solid rgba(34, 211, 238, 0.3)",
              padding: "2px 8px",
              borderRadius: 999,
              fontWeight: 500,
            }}
          >
            1.2 Wizard Draft
          </span>
        )}
      </span>
      <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
        {!isCampaignMode && mode === "inspector" ? workspaceGmTrigger : null}
        <button
          type="button"
          className="btn"
          onClick={onRequestClose}
          aria-label="Close modal"
        >
          <X size={15} />
        </button>
      </div>
    </div>

    {!isCampaignMode &&
      mode === "inspector" &&
      world?.seed_update?.update_available &&
      onRequestSeedUpdate && (
        <div
          className={`seed-update-banner ${
            world.seed_update.is_dismissed ? "is-skipped" : "is-cyan"
          }`}
          role="region"
          aria-label="World seed update"
        >
          <div className="seed-update-banner-main">
            <ArrowUpCircle
              size={15}
              color={
                world.seed_update.is_dismissed
                  ? "var(--text-muted)"
                  : "var(--accent-cyan)"
              }
            />
            {world.seed_update.is_dismissed ? (
              <span>
                Built-in seed v{world.seed_update.latest_version} available (skipped)
              </span>
            ) : (
              <span>
                <strong>
                  Update available (v{world.seed_update.current_version} → v
                  {world.seed_update.latest_version})
                </strong>
                {world.seed_update.changelog
                  ? ` — ${world.seed_update.changelog}`
                  : ""}
              </span>
            )}
          </div>
          <button
            type="button"
            className={`btn btn-sm ${
              world.seed_update.is_dismissed ? "" : "seed-update-cyan-btn"
            }`}
            onClick={() => onRequestSeedUpdate(world)}
          >
            {world.seed_update.is_dismissed ? "Review Update" : "Update"}
          </button>
        </div>
      )}

    <div className="modal-tabs modal-tabs-cyan" role="tablist">
      <button
        type="button"
        role="tab"
        aria-selected={activeTab === "base"}
        className={`modal-tab-btn ${activeTab === "base" ? "active" : ""}`}
        onClick={() => onSelectTab("base")}
      >
        <Globe size={14} />
        <span>Base</span>
      </button>
      <button
        type="button"
        role="tab"
        aria-selected={activeTab === "media"}
        className={`modal-tab-btn ${activeTab === "media" ? "active" : ""}`}
        onClick={() => onSelectTab("media")}
      >
        <ImageIcon size={14} />
        <span>Media</span>
        <span className="modal-tab-badge">{mediaImageCount}</span>
      </button>
      {!isCampaignMode && mode === "inspector" && (
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "cast"}
          className={`modal-tab-btn ${activeTab === "cast" ? "active" : ""}`}
          onClick={() => onSelectTab("cast")}
        >
          <Users size={14} />
          <span>Cast</span>
          <span className="modal-tab-badge">{bundledCastCount}</span>
        </button>
      )}
      <button
        type="button"
        role="tab"
        aria-selected={activeTab === "map"}
        className={`modal-tab-btn ${activeTab === "map" ? "active" : ""}`}
        onClick={() => onSelectTab("map")}
      >
        <Compass size={14} />
        <span>Map</span>
        <span className="modal-tab-badge">{locationCount}</span>
        {invalidLocationLoreCount > 0 && (
          <span
            className="modal-tab-badge"
            style={{
              background: "rgba(244, 63, 94, 0.22)",
              color: "#fda4af",
              border: "1px solid rgba(244, 63, 94, 0.5)",
            }}
            title={`${invalidLocationLoreCount} incomplete location lore entry/entries`}
          >
            !{invalidLocationLoreCount}
          </span>
        )}
      </button>
      <button
        type="button"
        role="tab"
        aria-selected={activeTab === "codex"}
        className={`modal-tab-btn ${activeTab === "codex" ? "active" : ""}`}
        onClick={() => onSelectTab("codex")}
      >
        <BookOpen size={14} />
        <span>Codex</span>
        <span className="modal-tab-badge">{loreCount}</span>
        {invalidWorldLoreCount > 0 && (!isCampaignMode || campaignUnlockLore) && (
          <span
            className="modal-tab-badge"
            style={{
              background: "rgba(244, 63, 94, 0.22)",
              color: "#fda4af",
              border: "1px solid rgba(244, 63, 94, 0.5)",
            }}
            title={`${invalidWorldLoreCount} incomplete Codex lore entry/entries`}
          >
            !{invalidWorldLoreCount}
          </span>
        )}
      </button>
      <button
        type="button"
        role="tab"
        aria-selected={activeTab === "settings"}
        className={`modal-tab-btn ${activeTab === "settings" ? "active" : ""}`}
        onClick={() => onSelectTab("settings")}
      >
        <SlidersHorizontal size={14} />
        <span>World Settings</span>
      </button>
      {unsupportedKeysCount > 0 && (
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "unsupported"}
          className={`modal-tab-btn ${
            activeTab === "unsupported" ? "active" : ""
          }`}
          onClick={() => onSelectTab("unsupported")}
        >
          <AlertTriangle size={14} />
          <span>Unsupported</span>
          <span className="modal-tab-badge">
            {Math.max(0, unsupportedKeysCount - stagedUnsupportedDeletesCount)}
          </span>
        </button>
      )}
    </div>
  </>
);

export interface WorldInspectorFooterProps {
  mode: "inspector" | "wizard" | "campaign";
  isCampaignMode: boolean;
  isDirty: boolean;
  effectiveIsDirty: boolean;
  hasSubEditorDirty?: boolean;
  justSaved: boolean;
  saving: boolean;
  exportingWorld: boolean;
  locationsCount: number;
  mapHasBlockingErrors: boolean;
  isMutatingLocked: boolean;
  activeTab: WorldTab;
  onBackToSeed?: () => void;
  onRequestClose: () => void;
  onOpenExport: () => void;
  onSave: (closeAfter: boolean) => Promise<boolean>;
}

export const WorldInspectorFooter: React.FC<WorldInspectorFooterProps> = ({
  mode,
  isCampaignMode,
  isDirty,
  effectiveIsDirty,
  hasSubEditorDirty = false,
  justSaved,
  saving,
  exportingWorld,
  locationsCount,
  mapHasBlockingErrors,
  isMutatingLocked,
  activeTab,
  onBackToSeed,
  onRequestClose,
  onOpenExport,
  onSave,
}) => (
  <div
    className={`modal-footer${
      isCampaignMode && !effectiveIsDirty && activeTab === "codex"
        ? " modal-footer--hide-mobile-readonly"
        : ""
    }`}
  >
    {mode === "wizard" ? (
      <>
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          {onBackToSeed && (
            <button
              type="button"
              className="btn"
              disabled={saving}
              onClick={onBackToSeed}
            >
              ← Back to Seed
            </button>
          )}
          <span style={{ fontSize: "0.75rem", color: "var(--text-secondary)" }}>
            {isDirty
              ? "Draft customized. Ready to commit world & spatial graph."
              : "Click any field above or switch tabs to customize before committing."}
          </span>
        </div>
        <div style={{ display: "flex", gap: 10 }}>
          <button
            type="button"
            className="btn"
            disabled={saving}
            onClick={onRequestClose}
          >
            Cancel
          </button>
          <button
            type="button"
            className="btn btn-cyan"
            disabled={saving || locationsCount === 0 || mapHasBlockingErrors}
            onClick={() => {
              void onSave(true);
            }}
          >
            <Check size={15} />
            {saving ? "Saving..." : "Commit World & Spatial Graph"}
          </button>
        </div>
      </>
    ) : (
      <>
        <div style={{ fontSize: "0.75rem", color: "var(--text-secondary)" }}>
          {isCampaignMode
            ? effectiveIsDirty
              ? hasSubEditorDirty
                ? "Unsaved campaign changes ready to save."
                : "Unsaved campaign setting change ready. Applies from future turns only."
              : justSaved
              ? "Changes saved."
              : "Adjust World Settings to customize this campaign independently."
            : mapHasBlockingErrors
            ? "Resolve unlinked locations or hierarchy errors on the Map tab before saving."
            : isDirty
            ? "Unsaved edits ready. Saving preserves existing campaigns via silent versioning."
            : justSaved
            ? "Changes saved."
            : "Click any field above to edit."}
        </div>
        <div style={{ display: "flex", gap: 10 }}>
          {!isCampaignMode && (
            <button
              type="button"
              className="btn"
              disabled={exportingWorld}
              onClick={onOpenExport}
              title="Export this world as a .zcc package"
              style={{ display: "flex", alignItems: "center", gap: 6 }}
            >
              <Upload size={14} color="var(--accent-cyan)" />
              {exportingWorld ? "Exporting..." : "Export (.zcc)"}
            </button>
          )}
          <button type="button" className="btn" onClick={onRequestClose}>
            {effectiveIsDirty ? "Cancel" : "Close"}
          </button>
          {effectiveIsDirty && (
            <SplitSaveButton
              variantClass="btn-amber"
              disabled={
                saving ||
                (!isCampaignMode && mapHasBlockingErrors) ||
                (isCampaignMode && isMutatingLocked)
              }
              menuDirection="up"
              menuAlign="right"
              testId="world-modal-save-btn"
              onSave={() => onSave(false)}
              onSaveAndClose={() => onSave(true)}
              label={
                <>
                  <Check size={14} />
                  {saving ? "Saving..." : "Save Changes"}
                </>
              }
            />
          )}
        </div>
      </>
    )}
  </div>
);
