import React, { useEffect, useId, useRef, useState } from "react";
import { createPortal } from "react-dom";
import {
  AlertCircle,
  AlertTriangle,
  CheckCircle2,
  Clock,
  CopyPlus,
  EyeOff,
  FolderPlus,
  Globe,
  Pencil,
  RefreshCw,
  ScrollText,
  Users,
  X,
} from "lucide-react";
import { api } from "../api";
import { useModalDialog } from "../hooks/useModalDialog";
import { useOverlayBackHandler } from "../hooks/useOverlayBackHandler";
import type {
  CampaignSaveWorldMode,
  CampaignSaveWorldPreviewResponse,
  CampaignSaveWorldResponse,
  WorldRecord,
} from "../types";
import {
  buildSaveWorldBranchLockPill,
  buildSaveWorldDeltaPills,
  formatSaveWorldDisabledReason,
  resolveDefaultNameForSaveMode,
  resolveExcludedFutureHistoryCount,
  resolveUseCurrentClockOnMajorEventsToggle,
} from "./world/saveWorldFromCampaignHelpers";

export interface SaveWorldFromCampaignModalProps {
  campaignId: string;
  isOpen: boolean;
  onClose: () => void;
  onWorldSaved: (result: CampaignSaveWorldResponse) => Promise<void> | void;
  onEditSavedWorld: (world: WorldRecord) => void;
  onStartNewCampaignWithWorld: (world: WorldRecord) => void;
  initialPreview?: CampaignSaveWorldPreviewResponse | null;
  initialSavedResult?: CampaignSaveWorldResponse | null;
}

export interface SaveWorldFromCampaignModalContentProps {
  titleId: string;
  nameInputId: string;
  loading: boolean;
  loadError: string | null;
  preview: CampaignSaveWorldPreviewResponse | null;
  savedResult: CampaignSaveWorldResponse | null;
  mode: CampaignSaveWorldMode;
  worldName: string;
  includeMajorEvents: boolean;
  useCurrentClock: boolean;
  allowFutureHistory?: boolean;
  bakeBranchLockOverrides?: boolean;
  includeCampaignCreatedCast?: boolean;
  saving: boolean;
  submitError: string | null;
  onRetryLoad: () => void;
  onChangeMode: (nextMode: CampaignSaveWorldMode) => void;
  onChangeWorldName: (nextName: string) => void;
  onChangeIncludeMajorEvents: (checked: boolean) => void;
  onChangeUseCurrentClock: (checked: boolean) => void;
  onChangeAllowFutureHistory?: (checked: boolean) => void;
  onChangeBakeBranchLockOverrides?: (checked: boolean) => void;
  onChangeIncludeCampaignCreatedCast?: (checked: boolean) => void;
  onSubmit: (e: React.FormEvent) => void;
  onClose: () => void;
  onEditSavedWorld: (world: WorldRecord) => void;
  onStartNewCampaignWithWorld: (world: WorldRecord) => void;
}

export const SaveWorldFromCampaignModalContent: React.FC<
  SaveWorldFromCampaignModalContentProps
> = ({
  titleId,
  nameInputId,
  loading,
  loadError,
  preview,
  savedResult,
  mode,
  worldName,
  includeMajorEvents,
  useCurrentClock,
  allowFutureHistory = false,
  bakeBranchLockOverrides = false,
  includeCampaignCreatedCast = true,
  saving,
  submitError,
  onRetryLoad,
  onChangeMode,
  onChangeWorldName,
  onChangeIncludeMajorEvents,
  onChangeUseCurrentClock,
  onChangeAllowFutureHistory,
  onChangeBakeBranchLockOverrides,
  onChangeIncludeCampaignCreatedCast,
  onSubmit,
  onClose,
  onEditSavedWorld,
  onStartNewCampaignWithWorld,
}) => {
  const baseDeltaPills = preview ? buildSaveWorldDeltaPills(preview.delta) : [];
  const lockPill = buildSaveWorldBranchLockPill(preview);
  const deltaPills = lockPill ? [...baseDeltaPills, lockPill] : baseDeltaPills;
  const branchLockChanges = preview?.branch_lock_changes ?? [];
  const branchLockCount =
    preview?.branch_lock_override_count ?? branchLockChanges.length;
  const campaignCreatedCastCount = preview?.campaign_created_cast_count ?? 0;
  const excludedFutureHistoryCount = resolveExcludedFutureHistoryCount(
    preview,
    includeMajorEvents,
    useCurrentClock
  );
  const targetClockLabel = preview
    ? useCurrentClock
      ? preview.current_world_timestamp
      : preview.base_starting_timestamp
    : "";
  const hasValidationErrors = Boolean(preview && preview.validation_errors.length > 0);
  const canSubmit =
    Boolean(preview) &&
    !loading &&
    !saving &&
    !hasValidationErrors &&
    worldName.trim().length > 0;

  return (
    <>
      <div className="modal-header">
        <div className="save-world-modal-title-row">
          <Globe size={18} color="var(--accent-cyan)" />
          <span id={titleId} className="save-world-modal-title">
            Save World to Library
          </span>
        </div>
        <button
          type="button"
          className="btn"
          disabled={saving}
          onClick={onClose}
          aria-label="Close modal"
        >
          <X size={15} />
        </button>
      </div>

      {savedResult ? (
        <div className="modal-body save-world-modal-body">
          <div className="save-world-success-banner">
            <CheckCircle2 size={20} color="var(--accent-emerald)" />
            <div>
              <div className="save-world-success-heading">
                {savedResult.mode === "update_existing"
                  ? `Updated "${savedResult.world.name}" in World Library`
                  : `Saved "${savedResult.world.name}" to World Library`}
              </div>
              <div className="save-world-success-subtext">
                {preview && !preview.unlock_lore ? (
                  <>
                    Ready for future campaigns. Any unrevealed secrets from this
                    world were preserved in the saved copy.
                  </>
                ) : (
                  <>
                    {savedResult.world.locations.length} locations,{" "}
                    {savedResult.world.edges.length} passages, and{" "}
                    {savedResult.world.lore_nodes.length} world lore entries are
                    ready for future campaigns.
                  </>
                )}
                {savedResult.major_events_included > 0 &&
                  ` Included ${savedResult.major_events_included} Major Event${
                    savedResult.major_events_included === 1 ? "" : "s"
                  } as world history.`}
              </div>
            </div>
          </div>

          <div className="save-world-success-actions">
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => onEditSavedWorld(savedResult.world)}
            >
              <Pencil size={14} />
              Edit in World Editor
            </button>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => onStartNewCampaignWithWorld(savedResult.world)}
            >
              <FolderPlus size={14} />
              Start New Campaign
            </button>
            <button type="button" className="btn btn-cyan" onClick={onClose}>
              Done
            </button>
          </div>
        </div>
      ) : loading ? (
        <div className="modal-body save-world-modal-body">
          <div className="save-world-loading-row">
            Inspecting active campaign branch...
          </div>
        </div>
      ) : loadError || !preview ? (
        <div className="modal-body save-world-modal-body">
          <div className="save-world-error-banner" role="alert">
            <AlertCircle size={15} />
            <span>{loadError || "Failed to load world snapshot preview."}</span>
          </div>
          <div className="save-world-modal-footer">
            <button type="button" className="btn" onClick={onClose}>
              Close
            </button>
            <button type="button" className="btn btn-cyan" onClick={onRetryLoad}>
              <RefreshCw size={13} /> Retry
            </button>
          </div>
        </div>
      ) : (
        <form onSubmit={onSubmit} className="modal-body save-world-modal-body">
          <div className="save-world-summary-card">
            <div className="save-world-summary-counts">
              <span>
                <strong>{preview.counts.locations}</strong> locations
              </span>
              <span>·</span>
              <span>
                <strong>{preview.counts.containers}</strong> containers
              </span>
              <span>·</span>
              <span>
                <strong>{preview.counts.edges}</strong> passages
              </span>
              <span>·</span>
              <span>
                <strong>{preview.counts.lore_nodes}</strong> lore
              </span>
              <span>·</span>
              <span>
                <strong>{preview.counts.props}</strong> props
              </span>
              {(preview.bundled_cast_count ?? 0) > 0 && (
                <>
                  <span>·</span>
                  <span>
                    <strong>{preview.bundled_cast_count}</strong> bundled cast
                  </span>
                </>
              )}
            </div>
            {deltaPills.length > 0 ? (
              <div className="save-world-delta-row">
                {deltaPills.map((pill) => (
                  <span
                    key={pill.label}
                    className={`save-world-delta-pill is-${pill.tone}`}
                  >
                    {pill.label}
                  </span>
                ))}
              </div>
            ) : (
              <div className="save-world-delta-none">
                Matches base world topology and lore.
              </div>
            )}
          </div>

          {hasValidationErrors && (
            <div className="save-world-error-banner" role="alert">
              <AlertCircle size={15} />
              <span>{preview.validation_errors[0]}</span>
            </div>
          )}

          {!preview.unlock_lore && (
            <div className="save-world-notice-banner">
              <EyeOff size={15} color="var(--accent-amber)" />
              <span>
                Secrets and hidden passages from this world are preserved in the
                saved copy. Opening the saved world in the World Editor will reveal
                them.
              </span>
            </div>
          )}

          <div className="save-world-mode-group">
            <label
              className={`save-world-mode-option ${
                mode === "save_as" ? "is-selected" : ""
              }`}
            >
              <input
                type="radio"
                name="save-world-mode"
                value="save_as"
                checked={mode === "save_as"}
                disabled={saving}
                onChange={() => onChangeMode("save_as")}
              />
              <div className="save-world-mode-text">
                <span className="save-world-mode-title">
                  <CopyPlus size={14} color="var(--accent-cyan)" />
                  Save as New World
                </span>
                <span className="save-world-mode-desc">
                  Creates an independent user-owned world copy in your library.
                </span>
              </div>
            </label>

            <label
              className={`save-world-mode-option ${
                mode === "update_existing" ? "is-selected" : ""
              } ${!preview.can_update_existing ? "is-disabled" : ""}`}
            >
              <input
                type="radio"
                name="save-world-mode"
                value="update_existing"
                checked={mode === "update_existing"}
                disabled={!preview.can_update_existing || saving}
                onChange={() => onChangeMode("update_existing")}
              />
              <div className="save-world-mode-text">
                <span className="save-world-mode-title">
                  <RefreshCw size={14} color="var(--accent-amber)" />
                  Update Existing World
                </span>
                <span className="save-world-mode-desc">
                  {preview.can_update_existing
                    ? `Updates "${preview.source_world_name}" for new campaigns while keeping running campaigns safely pinned.`
                    : formatSaveWorldDisabledReason(preview.update_disabled_reason)}
                </span>
              </div>
            </label>
          </div>

          {mode === "update_existing" && preview.update_impact && (
            <div className="save-world-impact-warning">
              <AlertTriangle size={15} color="var(--accent-amber)" />
              <div className="save-world-impact-details">
                <div>
                  <strong>Impact:</strong>{" "}
                  {preview.update_impact.linked_characters.length > 0
                    ? `${preview.update_impact.linked_characters.length} linked library character${
                        preview.update_impact.linked_characters.length === 1
                          ? ""
                          : "s"
                      } (${preview.update_impact.linked_characters
                        .map((c) => c.name)
                        .join(", ")}) will repoint to the updated world.`
                    : "No library characters are currently linked to this world."}{" "}
                  {preview.update_impact.other_campaigns_count > 0 &&
                    `${preview.update_impact.other_campaigns_count} other running campaign${
                      preview.update_impact.other_campaigns_count === 1 ? "" : "s"
                    } will remain pinned to the previous world snapshot.`}
                </div>
                {preview.update_impact.broken_artifact_links.length > 0 && (
                  <div className="save-world-impact-broken">
                    Removed artifact lore will unlink:{" "}
                    {preview.update_impact.broken_artifact_links
                      .map(
                        (b) =>
                          `${b.character_name}'s "${b.item_name}" (${b.artifact_title})`
                      )
                      .join("; ")}
                    .
                  </div>
                )}
              </div>
            </div>
          )}

          <div className="save-world-field">
            <label htmlFor={nameInputId} className="save-world-field-label">
              World Name
            </label>
            <input
              id={nameInputId}
              type="text"
              maxLength={160}
              value={worldName}
              disabled={saving}
              onChange={(e) => onChangeWorldName(e.target.value)}
              placeholder="Enter world name..."
            />
          </div>

          <div className="save-world-sequel-options">
            <div className="save-world-field-label">Sequel World Options</div>
            <label
              className={`save-world-checkbox-row ${
                preview.counts.major_events === 0 ? "is-disabled" : ""
              }`}
            >
              <input
                type="checkbox"
                checked={includeMajorEvents}
                disabled={saving || preview.counts.major_events === 0}
                onChange={(e) => onChangeIncludeMajorEvents(e.target.checked)}
              />
              <ScrollText size={13} color="var(--accent-amber)" />
              <span>
                Include Major Events as World History ({preview.counts.major_events})
              </span>
            </label>
            <label className="save-world-checkbox-row">
              <input
                type="checkbox"
                checked={useCurrentClock}
                disabled={saving}
                onChange={(e) => onChangeUseCurrentClock(e.target.checked)}
              />
              <Clock size={13} color="var(--accent-cyan)" />
              <span>
                Advance starting clock to current campaign time (
                {preview.current_world_timestamp})
              </span>
            </label>
            {campaignCreatedCastCount > 0 && (
              <label className="save-world-checkbox-row">
                <input
                  type="checkbox"
                  checked={Boolean(includeCampaignCreatedCast)}
                  disabled={saving}
                  onChange={(e) =>
                    onChangeIncludeCampaignCreatedCast?.(e.target.checked)
                  }
                />
                <Users size={13} color="var(--accent-emerald)" />
                <span>
                  Include campaign-created cast ({campaignCreatedCastCount})
                </span>
              </label>
            )}
            {excludedFutureHistoryCount > 0 && (
              <div className="save-world-time-travel-wrap">
                <label className="save-world-checkbox-row">
                  <input
                    type="checkbox"
                    checked={Boolean(allowFutureHistory)}
                    disabled={saving}
                    onChange={(e) => onChangeAllowFutureHistory?.(e.target.checked)}
                  />
                  <AlertTriangle size={13} color="var(--accent-amber)" />
                  <span>
                    Include history dated after starting clock (time-travel / alternate timeline) (
                    {excludedFutureHistoryCount}{" "}
                    {excludedFutureHistoryCount === 1 ? "entry" : "entries"} after{" "}
                    {targetClockLabel})
                  </span>
                </label>
                <div className="save-world-time-travel-hint">
                  By default, dated history entries after the target starting clock are excluded so future events stay out of earlier timelines.
                  {!useCurrentClock && " Enable \"Advance starting clock\" above to include campaign-dated history without enabling time-travel."}
                </div>
              </div>
            )}
            {branchLockCount > 0 && (
              <div className="save-world-branch-locks-wrap">
                <label className="save-world-checkbox-row">
                  <input
                    type="checkbox"
                    checked={Boolean(bakeBranchLockOverrides)}
                    disabled={saving}
                    onChange={(e) =>
                      onChangeBakeBranchLockOverrides?.(e.target.checked)
                    }
                  />
                  <span>
                    Bake campaign branch lock overrides into saved world links (
                    {branchLockCount})
                  </span>
                </label>
                <div className="save-world-branch-locks-hint">
                  Unchecked keeps base passage locks as originally authored. Enable
                  to permanently apply this branch&apos;s unlocked/relocked doors in
                  the saved world.
                </div>
                {branchLockChanges.length > 0 && (
                  <ul className="save-world-branch-locks-list">
                    {branchLockChanges.map((chg) => (
                      <li key={chg.edge_id} className="save-world-branch-locks-item">
                        <span>
                          {chg.from_name} {chg.direction_label} {chg.to_name}
                        </span>
                        <span
                          className={`save-world-delta-pill ${
                            chg.effective_is_blocked ? "is-rose" : "is-emerald"
                          }`}
                        >
                          {chg.effective_is_blocked
                            ? "Relocked on branch"
                            : "Unlocked on branch"}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}
          </div>

          <div className="save-world-exclusion-note">
            Timelines, characters, character memories, parties, and discovery /
            fog-of-war state are reset and excluded. The starting-clock cutoff
            filters dated history lore while branch map and location states
            snapshot as-is unless overridden above.
          </div>

          {submitError && (
            <div className="save-world-error-banner" role="alert">
              <AlertCircle size={15} />
              <span>{submitError}</span>
            </div>
          )}

          <div className="save-world-modal-footer">
            <button
              type="button"
              className="btn"
              disabled={saving}
              onClick={onClose}
            >
              Cancel
            </button>
            <button
              type="submit"
              className={`btn ${
                mode === "update_existing" ? "btn-amber" : "btn-cyan"
              }`}
              disabled={!canSubmit}
            >
              {saving
                ? "Saving..."
                : mode === "update_existing"
                ? "Update World"
                : "Save World"}
            </button>
          </div>
        </form>
      )}
    </>
  );
};

export const SaveWorldFromCampaignModal: React.FC<
  SaveWorldFromCampaignModalProps
> = ({
  campaignId,
  isOpen,
  onClose,
  onWorldSaved,
  onEditSavedWorld,
  onStartNewCampaignWithWorld,
  initialPreview = null,
  initialSavedResult = null,
}) => {
  const [loading, setLoading] = useState(!initialPreview && !initialSavedResult);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [preview, setPreview] =
    useState<CampaignSaveWorldPreviewResponse | null>(initialPreview);
  const [savedResult, setSavedResult] =
    useState<CampaignSaveWorldResponse | null>(initialSavedResult);
  const [mode, setMode] = useState<CampaignSaveWorldMode>("save_as");
  const [worldName, setWorldName] = useState(
    initialPreview?.suggested_copy_name ?? ""
  );
  const [nameEdited, setNameEdited] = useState(false);
  const [includeMajorEvents, setIncludeMajorEvents] = useState(false);
  const [useCurrentClock, setUseCurrentClock] = useState(false);
  const [allowFutureHistory, setAllowFutureHistory] = useState(false);
  const [bakeBranchLockOverrides, setBakeBranchLockOverrides] = useState(false);
  const [includeCampaignCreatedCast, setIncludeCampaignCreatedCast] =
    useState(true);
  const [saving, setSaving] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [reloadNonce, setReloadNonce] = useState(0);

  const dialogRef = useRef<HTMLDivElement | null>(null);
  const titleId = useId();
  const nameInputId = useId();

  useOverlayBackHandler({
    id: "save-world-modal",
    isOpen,
    priority: 20,
    onClose: () => {
      if (!saving) onClose();
    },
  });

  useModalDialog({
    isOpen,
    onClose: () => {
      if (!saving) onClose();
    },
    disableEscape: saving,
    dialogRef,
  });

  useEffect(() => {
    if (!isOpen || initialPreview || initialSavedResult) return;
    const ctrl = new AbortController();
    setLoading(true);
    setLoadError(null);
    setSubmitError(null);
    setSavedResult(null);
    setMode("save_as");
    setNameEdited(false);
    setIncludeMajorEvents(false);
    setUseCurrentClock(false);
    setAllowFutureHistory(false);
    setBakeBranchLockOverrides(false);
    setIncludeCampaignCreatedCast(true);

    void api
      .getCampaignSaveWorldPreview(campaignId, ctrl.signal)
      .then((res) => {
        if (ctrl.signal.aborted) return;
        setPreview(res);
        setWorldName(res.suggested_copy_name);
        setLoading(false);
      })
      .catch((err: any) => {
        if (ctrl.signal.aborted) return;
        setLoadError(err?.message || "Failed to load world save preview.");
        setLoading(false);
      });

    return () => ctrl.abort();
  }, [campaignId, isOpen, reloadNonce, initialPreview, initialSavedResult]);

  if (!isOpen) {
    return null;
  }

  const handleModeChange = (nextMode: CampaignSaveWorldMode) => {
    setMode(nextMode);
    if (preview && !nameEdited) {
      setWorldName(resolveDefaultNameForSaveMode(preview, nextMode));
    }
  };

  const handleNameChange = (nextName: string) => {
    setNameEdited(true);
    setWorldName(nextName);
  };

  const handleIncludeMajorEventsChange = (checked: boolean) => {
    setIncludeMajorEvents(checked);
    setUseCurrentClock((prev) =>
      resolveUseCurrentClockOnMajorEventsToggle(checked, prev)
    );
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleanedName = worldName.trim();
    if (
      !preview ||
      preview.validation_errors.length > 0 ||
      (mode === "update_existing" && !preview.can_update_existing) ||
      !cleanedName ||
      saving
    ) {
      return;
    }
    setSaving(true);
    setSubmitError(null);
    try {
      const res = await api.saveWorldFromCampaign(campaignId, {
        mode,
        name: cleanedName,
        include_major_events: includeMajorEvents,
        use_current_clock: useCurrentClock,
        allow_future_history: allowFutureHistory,
        bake_branch_lock_overrides: bakeBranchLockOverrides,
        include_campaign_created_cast: includeCampaignCreatedCast,
      });
      setSavedResult(res);
      try {
        await onWorldSaved(res);
      } catch {
        // Non-fatal catalog refresh error; world save already succeeded.
      }
    } catch (err: any) {
      setSubmitError(err?.message || "Failed to save world to library.");
    } finally {
      setSaving(false);
    }
  };

  const modalNode = (
    <div
      className="modal-backdrop save-world-modal-backdrop"
      onClick={() => {
        if (!saving) onClose();
      }}
    >
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        className="modal-panel save-world-modal-panel"
        onClick={(e) => e.stopPropagation()}
      >
        <SaveWorldFromCampaignModalContent
          titleId={titleId}
          nameInputId={nameInputId}
          loading={loading}
          loadError={loadError}
          preview={preview}
          savedResult={savedResult}
          mode={mode}
          worldName={worldName}
          includeMajorEvents={includeMajorEvents}
          useCurrentClock={useCurrentClock}
          allowFutureHistory={allowFutureHistory}
          bakeBranchLockOverrides={bakeBranchLockOverrides}
          includeCampaignCreatedCast={includeCampaignCreatedCast}
          saving={saving}
          submitError={submitError}
          onRetryLoad={() => setReloadNonce((n) => n + 1)}
          onChangeMode={handleModeChange}
          onChangeWorldName={handleNameChange}
          onChangeIncludeMajorEvents={handleIncludeMajorEventsChange}
          onChangeUseCurrentClock={setUseCurrentClock}
          onChangeAllowFutureHistory={setAllowFutureHistory}
          onChangeBakeBranchLockOverrides={setBakeBranchLockOverrides}
          onChangeIncludeCampaignCreatedCast={setIncludeCampaignCreatedCast}
          onSubmit={handleSubmit}
          onClose={onClose}
          onEditSavedWorld={onEditSavedWorld}
          onStartNewCampaignWithWorld={onStartNewCampaignWithWorld}
        />
      </div>
    </div>
  );

  return typeof document !== "undefined"
    ? createPortal(modalNode, document.body)
    : modalNode;
};
