import React, { useEffect, useMemo, useRef, useState } from "react";
import { BookPlus, GitBranch, Loader2, Sparkles, X } from "lucide-react";
import { api } from "../../api";
import { useModalDialog } from "../../hooks/useModalDialog";
import type {
  CampaignChapterRecord,
  CampaignStateBundle,
  ChapterEstimateResponse,
  ChapterLengthPreset,
  ChapterPovMode,
  ChapterRoutingMode,
  ModelRoutingConfig,
  TurnNodeRecord,
} from "../../types";
import {
  formatRoutingSourceLabel,
  isNonPrimaryRoutingDecision,
} from "../chat/routingHelpers";
import {
  getEligibleNewChapterEndTurns,
  getNextChapterStartTurn,
} from "./chapterHelpers";

export interface ChapterCreateModalProps {
  isOpen: boolean;
  campaignId: string;
  turns: readonly TurnNodeRecord[];
  chapters: readonly CampaignChapterRecord[];
  initialEndTurnId?: string | null;
  isBusy?: boolean;
  routingConfig?: ModelRoutingConfig | null;
  onClose: () => void;
  onCreateAndStream: (opts: {
    bundle: CampaignStateBundle;
    chapterId: string;
    povMode: ChapterPovMode;
    lengthPreset: ChapterLengthPreset;
    steeringNote: string;
    keepExistingTitle: boolean;
    routingMode?: ChapterRoutingMode;
    routingRuleId?: string | null;
  }) => void;
  onCreatedManual: (bundle: CampaignStateBundle, chapterId: string) => void;
}

export const ChapterCreateModal: React.FC<ChapterCreateModalProps> = ({
  isOpen,
  campaignId,
  turns,
  chapters,
  initialEndTurnId = null,
  isBusy = false,
  routingConfig = null,
  onClose,
  onCreateAndStream,
  onCreatedManual,
}) => {
  const dialogRef = useRef<HTMLDivElement | null>(null);
  useModalDialog({ isOpen, onClose, dialogRef });

  const startTurn = useMemo(
    () => getNextChapterStartTurn(turns, chapters),
    [turns, chapters]
  );
  const eligibleEndTurns = useMemo(
    () => getEligibleNewChapterEndTurns(turns, chapters),
    [turns, chapters]
  );

  const [endTurnId, setEndTurnId] = useState<string>("");
  const [title, setTitle] = useState("");
  const [steeringNote, setSteeringNote] = useState("");
  const [povMode, setPovMode] = useState<ChapterPovMode>("third_person");
  const [lengthPreset, setLengthPreset] =
    useState<ChapterLengthPreset>("standard");
  const [selectedRouteOverride, setSelectedRouteOverride] =
    useState<string>("auto");
  const [estimate, setEstimate] = useState<ChapterEstimateResponse | null>(null);
  const [estimating, setEstimating] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const chapterRoutingMode: ChapterRoutingMode =
    selectedRouteOverride === "primary"
      ? "primary"
      : selectedRouteOverride === "auto"
        ? "auto"
        : "rule";
  const chapterRoutingRuleId: string | null =
    selectedRouteOverride !== "auto" && selectedRouteOverride !== "primary"
      ? selectedRouteOverride
      : null;

  useEffect(() => {
    if (!isOpen) return;
    const defaultEnd =
      (initialEndTurnId &&
      eligibleEndTurns.some((t) => t.id === initialEndTurnId)
        ? initialEndTurnId
        : eligibleEndTurns[eligibleEndTurns.length - 1]?.id) ?? "";
    setEndTurnId(defaultEnd);
    setTitle("");
    setSteeringNote("");
    setPovMode("third_person");
    setLengthPreset("standard");
    setSelectedRouteOverride("auto");
    setErrorMsg(null);
  }, [isOpen, initialEndTurnId, eligibleEndTurns]);

  useEffect(() => {
    if (!isOpen || !endTurnId || !campaignId) {
      setEstimate(null);
      return;
    }
    const ctrl = new AbortController();
    setEstimating(true);
    api
      .estimateCampaignChapter(
        campaignId,
        {
          end_turn_id: endTurnId,
          pov_mode: povMode,
          length_preset: lengthPreset,
          steering_note: steeringNote,
          routing_mode: chapterRoutingMode,
          routing_rule_id: chapterRoutingRuleId,
        },
        ctrl.signal
      )
      .then((res) => {
        if (!ctrl.signal.aborted) {
          setEstimate(res);
        }
      })
      .catch(() => {
        if (!ctrl.signal.aborted) {
          setEstimate(null);
        }
      })
      .finally(() => {
        if (!ctrl.signal.aborted) {
          setEstimating(false);
        }
      });
    return () => ctrl.abort();
  }, [
    isOpen,
    campaignId,
    endTurnId,
    povMode,
    lengthPreset,
    steeringNote,
    chapterRoutingMode,
    chapterRoutingRuleId,
  ]);

  if (!isOpen) return null;

  const selectedEndTurn = eligibleEndTurns.find((t) => t.id === endTurnId) ?? null;
  const nextChapterNumber = chapters.length + 1;
  const startDepth = startTurn?.depth_index ?? 0;
  const endDepth = selectedEndTurn?.depth_index ?? startDepth;
  const turnCount =
    startTurn && selectedEndTurn
      ? Math.max(
          1,
          turns.findIndex((t) => t.id === selectedEndTurn.id) -
            turns.findIndex((t) => t.id === startTurn.id) +
            1
        )
      : 0;

  const handleCreate = async (generate: boolean) => {
    if (!endTurnId || submitting || isBusy) return;
    setSubmitting(true);
    setErrorMsg(null);
    try {
      const cleanTitle = title.trim();
      const res = await api.createCampaignChapter(campaignId, {
        end_turn_id: endTurnId,
        title: cleanTitle || null,
        pov_mode: povMode,
        length_preset: lengthPreset,
        steering_note: steeringNote.trim(),
        generate,
      });
      if (generate) {
        onCreateAndStream({
          bundle: res.bundle,
          chapterId: res.chapter.id,
          povMode,
          lengthPreset,
          steeringNote: steeringNote.trim(),
          keepExistingTitle: Boolean(cleanTitle),
          routingMode: chapterRoutingMode,
          routingRuleId: chapterRoutingRuleId,
        });
      } else {
        onCreatedManual(res.bundle, res.chapter.id);
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="modal-backdrop" onClick={onClose} style={{ zIndex: 82 }}>
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-label={`Close Chapter ${nextChapterNumber}`}
        tabIndex={-1}
        className="modal-panel chapter-create-modal"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="modal-header">
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <BookPlus size={18} color="var(--accent-amber)" />
            <h2 className="modal-title" style={{ margin: 0 }}>
              Close Chapter {nextChapterNumber}
            </h2>
          </div>
          <button
            type="button"
            className="btn btn-ghost"
            onClick={onClose}
            aria-label="Close modal"
            style={{ padding: 6 }}
          >
            <X size={16} />
          </button>
        </div>

        <div className="chapter-create-body">
          {!startTurn || eligibleEndTurns.length === 0 ? (
            <div className="ui-empty-state ui-empty-state--dashed-dark">
              No unchaptered turns beyond Turn #0 are available to close into a new chapter on this branch.
            </div>
          ) : (
            <>
              <div className="chapter-create-range-banner">
                <div>
                  <div className="chapter-create-range-label">
                    Contiguous Span: Turns #{startDepth}–#{endDepth} ({turnCount}{" "}
                    {turnCount === 1 ? "turn" : "turns"})
                  </div>
                  <div className="chapter-create-range-sub">
                    {startDepth === 0
                      ? "Starts at Turn #0 (opening scene) so the chapter folds cleanly from the beginning."
                      : `Continues immediately after Chapter ${chapters.length}.`}
                  </div>
                </div>
                <div className="chapter-estimate-pill">
                  {estimating ? (
                    <>
                      <Loader2 size={12} className="spin" />
                      <span>Estimating…</span>
                    </>
                  ) : estimate ? (
                    <span>
                      ~{estimate.estimated_input_tokens.toLocaleString()} tok ·{" "}
                      {estimate.will_chunk
                        ? `Auto multi-chunk (${estimate.chunk_count} sections)`
                        : "Single-pass"}
                    </span>
                  ) : (
                    <span>Ready</span>
                  )}
                </div>
              </div>

              {(routingConfig?.enabled ||
                estimate?.classification_deferred ||
                isNonPrimaryRoutingDecision(estimate?.routing_decision)) && (
                <div className="chapter-routing-row">
                  <div className="chapter-routing-badge">
                    <GitBranch size={12} aria-hidden="true" />
                    <span>
                      {estimate?.routing_decision &&
                      isNonPrimaryRoutingDecision(estimate.routing_decision)
                        ? `Route: ${
                            estimate.routing_decision.rule_name ||
                            estimate.routing_decision.actor_model
                          } (${formatRoutingSourceLabel(
                            estimate.routing_decision.source
                          )})`
                        : estimate?.classification_deferred
                          ? "Route: Auto-detect at generation start"
                          : "Route: Primary Model"}
                    </span>
                  </div>
                  {routingConfig?.enabled &&
                    routingConfig.rules.some((r) => r.enabled) && (
                      <select
                        id="chapter-create-route"
                        aria-label="Chapter Model Route"
                        className="field-select chapter-routing-select"
                        value={selectedRouteOverride}
                        onChange={(e) =>
                          setSelectedRouteOverride(e.target.value)
                        }
                        disabled={submitting}
                      >
                        <option value="auto">
                          Auto (Inherit turns / Classify)
                        </option>
                        <option value="primary">
                          Force Primary Model
                        </option>
                        {routingConfig.rules
                          .filter((r) => r.enabled)
                          .map((r) => (
                            <option key={r.id} value={r.id}>
                              Rule: {r.name} ({r.actor_profile.model})
                            </option>
                          ))}
                      </select>
                    )}
                </div>
              )}

              <div className="form-group">
                <label htmlFor="chapter-create-end-turn">Closing Turn</label>
                <select
                  id="chapter-create-end-turn"
                  className="field-select"
                  value={endTurnId}
                  onChange={(e) => setEndTurnId(e.target.value)}
                  disabled={submitting}
                >
                  {eligibleEndTurns.map((t) => {
                    const snippet =
                      t.actor_id === "__arrival__"
                        ? "Scene arrival"
                        : (t.user_message || t.raw_prose).replace(/\s+/g, " ").trim().slice(0, 48);
                    return (
                      <option key={t.id} value={t.id}>
                        Turn #{t.depth_index} — {snippet || "Scene turn"}
                      </option>
                    );
                  })}
                </select>
              </div>

              <div className="form-group">
                <label htmlFor="chapter-create-title">
                  Custom Title <span className="field-optional">(optional — auto-titled if blank)</span>
                </label>
                <input
                  id="chapter-create-title"
                  type="text"
                  className="field-input"
                  maxLength={120}
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  placeholder={`Leave blank to auto-title Chapter ${nextChapterNumber}`}
                  disabled={submitting}
                />
              </div>

              <div className="chapter-create-options-grid">
                <div className="form-group">
                  <label htmlFor="chapter-create-pov">Narrative POV</label>
                  <select
                    id="chapter-create-pov"
                    className="field-select"
                    value={povMode}
                    onChange={(e) => setPovMode(e.target.value as ChapterPovMode)}
                    disabled={submitting}
                  >
                    <option value="third_person">3rd Person Past (Default)</option>
                    <option value="first_person">1st Person Past (&ldquo;I&rdquo;)</option>
                    <option value="second_person">2nd Person (&ldquo;You&rdquo;)</option>
                  </select>
                </div>

                <div className="form-group">
                  <label htmlFor="chapter-create-length">Pacing &amp; Length</label>
                  <select
                    id="chapter-create-length"
                    className="field-select"
                    value={lengthPreset}
                    onChange={(e) =>
                      setLengthPreset(e.target.value as ChapterLengthPreset)
                    }
                    disabled={submitting}
                  >
                    <option value="concise">Concise (Brisk)</option>
                    <option value="standard">Standard (Balanced)</option>
                    <option value="detailed">Detailed (Literary)</option>
                  </select>
                </div>
              </div>

              <div className="form-group">
                <label htmlFor="chapter-create-steering">
                  Direction / Steering Note <span className="field-optional">(optional)</span>
                </label>
                <input
                  id="chapter-create-steering"
                  type="text"
                  className="field-input"
                  maxLength={600}
                  value={steeringNote}
                  onChange={(e) => setSteeringNote(e.target.value)}
                  placeholder="e.g. Tighter pacing, lean into the interrogation tension"
                  disabled={submitting}
                />
              </div>
            </>
          )}

          {errorMsg && (
            <div className="story-major-event-error" role="alert">
              {errorMsg}
            </div>
          )}
        </div>

        <div className="chapter-create-footer">
          <button
            type="button"
            className="btn"
            onClick={onClose}
            disabled={submitting}
          >
            Cancel
          </button>
          {startTurn && eligibleEndTurns.length > 0 && (
            <>
              <button
                type="button"
                className="btn"
                onClick={() => void handleCreate(false)}
                disabled={submitting || isBusy || !endTurnId}
              >
                Create Manual / Fold Only
              </button>
              <button
                type="button"
                className="btn btn-amber"
                onClick={() => void handleCreate(true)}
                disabled={submitting || isBusy || !endTurnId}
              >
                {submitting ? (
                  <Loader2 size={14} className="spin" />
                ) : (
                  <Sparkles size={14} />
                )}
                <span>Generate with Prose LLM</span>
              </button>
            </>
          )}
        </div>
      </div>
    </div>
  );
};
