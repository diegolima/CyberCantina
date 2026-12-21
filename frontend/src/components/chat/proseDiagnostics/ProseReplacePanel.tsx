import React, { useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  ChevronDown,
  ChevronRight,
  Pencil,
  Replace,
  RotateCcw,
  Search,
  X,
} from "lucide-react";
import { proseEditApi } from "../../../api/proseEdit";
import type {
  ProseReplaceModalConfig,
  ProseReplacePreviewResponse,
  ProseReplaceScope,
} from "../../../types";
import {
  type ProseReplacePrefill,
  buildApplyEditsPayload,
  buildCheckedPreviewTurnIds,
  countSelectedMatches,
  resolveOverrideProse,
} from "./proseReplaceHelpers";

export interface ProseReplacePanelProps {
  campaignId: string | null;
  leafTurnId?: string | null;
  proseReplace?: ProseReplaceModalConfig;
  prefill?: ProseReplacePrefill | null;
  onApplied?: () => void;
  initialOpen?: boolean;
  initialPreview?: ProseReplacePreviewResponse | null;
}

export const ProseReplacePanel: React.FC<ProseReplacePanelProps> = ({
  campaignId,
  leafTurnId = null,
  proseReplace,
  prefill = null,
  onApplied,
  initialOpen = false,
  initialPreview = null,
}) => {
  const hasUndo = Boolean(proseReplace?.lastUndoSnapshot?.length);
  const [isOpen, setIsOpen] = useState(
    Boolean(initialOpen || initialPreview || prefill || hasUndo),
  );
  const [searchText, setSearchText] = useState(prefill?.searchText ?? "");
  const [replaceText, setReplaceText] = useState("");
  const [variants, setVariants] = useState<string[]>(prefill?.variants ?? []);
  const [scope, setScope] = useState<ProseReplaceScope>("working_memory");
  const [wholeWord, setWholeWord] = useState(false);
  const [caseSensitive, setCaseSensitive] = useState(false);
  const [preserveCase, setPreserveCase] = useState(true);
  const [preview, setPreview] = useState<ProseReplacePreviewResponse | null>(
    initialPreview,
  );
  const [checkedIds, setCheckedIds] = useState<Set<string>>(() =>
    buildCheckedPreviewTurnIds(initialPreview),
  );
  const [overridesByTurnId, setOverridesByTurnId] = useState<
    Record<string, string>
  >({});
  const [expandedInlineIds, setExpandedInlineIds] = useState<Set<string>>(
    () => new Set(),
  );
  const [isPreviewing, setIsPreviewing] = useState(false);
  const [isApplying, setIsApplying] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  const panelRef = useRef<HTMLDivElement | null>(null);
  const replaceInputRef = useRef<HTMLInputElement | null>(null);
  const lastPrefillNonceRef = useRef<number | null>(prefill?.nonce ?? null);
  const lastContextKeyRef = useRef<string>(`${campaignId ?? ""}|${leafTurnId ?? ""}`);

  useEffect(() => {
    const nextKey = `${campaignId ?? ""}|${leafTurnId ?? ""}`;
    if (nextKey === lastContextKeyRef.current) return;
    lastContextKeyRef.current = nextKey;
    setPreview(null);
    setCheckedIds(new Set());
    setOverridesByTurnId({});
    setExpandedInlineIds(new Set());
    setErrorMsg(null);
    setStatusMsg(null);
  }, [campaignId, leafTurnId]);

  useEffect(() => {
    if (!prefill || prefill.nonce === lastPrefillNonceRef.current) return;
    lastPrefillNonceRef.current = prefill.nonce;
    setSearchText(prefill.searchText);
    setVariants(prefill.variants ?? []);
    setIsOpen(true);
    setPreview(null);
    setCheckedIds(new Set());
    setOverridesByTurnId({});
    setExpandedInlineIds(new Set());
    setErrorMsg(null);
    setStatusMsg(null);
    window.requestAnimationFrame(() => {
      panelRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
      replaceInputRef.current?.focus();
    });
  }, [prefill]);

  useEffect(() => {
    if (hasUndo) setIsOpen(true);
  }, [hasUndo]);

  const handlePreview = async () => {
    if (!campaignId || !searchText.trim()) return;
    setIsPreviewing(true);
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      const res = await proseEditApi.previewProseReplace(campaignId, {
        search_text: searchText,
        replace_text: replaceText,
        scope,
        leaf_turn_id: leafTurnId,
        whole_word: wholeWord,
        case_sensitive: caseSensitive,
        preserve_case: preserveCase,
      });
      setPreview(res);
      setCheckedIds(buildCheckedPreviewTurnIds(res));
      setOverridesByTurnId({});
      setExpandedInlineIds(new Set());
    } catch (err) {
      setErrorMsg(
        err instanceof Error && err.message.trim()
          ? err.message.trim()
          : "Failed to preview matches.",
      );
    } finally {
      setIsPreviewing(false);
    }
  };

  const handleApply = async () => {
    if (!preview || !proseReplace) return;
    const edits = buildApplyEditsPayload(preview, checkedIds, overridesByTurnId);
    if (edits.length === 0) {
      setErrorMsg("Select at least one non-empty turn edit to apply.");
      return;
    }
    setIsApplying(true);
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      const res = await proseReplace.onApply(edits);
      setPreview(null);
      setCheckedIds(new Set());
      setOverridesByTurnId({});
      setExpandedInlineIds(new Set());
      setStatusMsg(
        res.verbatim_reindexed
          ? `Replaced prose in ${res.applied_count} turn${res.applied_count === 1 ? "" : "s"}.`
          : `Replaced prose in ${res.applied_count} turn${res.applied_count === 1 ? "" : "s"} (memory index refresh deferred).`,
      );
      onApplied?.();
    } catch (err) {
      setErrorMsg(
        err instanceof Error && err.message.trim()
          ? err.message.trim()
          : "Failed to apply prose replacements.",
      );
    } finally {
      setIsApplying(false);
    }
  };

  const toggleChecked = (turnId: string) => {
    setCheckedIds((prev) => {
      const next = new Set(prev);
      if (next.has(turnId)) next.delete(turnId);
      else next.add(turnId);
      return next;
    });
  };

  const toggleInlineEdit = (turnId: string) => {
    setExpandedInlineIds((prev) => {
      const next = new Set(prev);
      if (next.has(turnId)) next.delete(turnId);
      else next.add(turnId);
      return next;
    });
  };

  const { selectedTurns, selectedMatches } = countSelectedMatches(
    preview,
    checkedIds,
    overridesByTurnId,
  );
  const canApply = Boolean(proseReplace && selectedTurns > 0 && !isApplying);
  const undoCount = proseReplace?.lastUndoSnapshot?.length ?? 0;

  return (
    <div ref={panelRef} className="prose-replace-panel" data-prose-replace-panel="true">
      <button
        type="button"
        className="prose-replace-header"
        aria-expanded={isOpen}
        onClick={() => setIsOpen((v) => !v)}
      >
        <span className="prose-replace-header-left">
          {isOpen ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
          <Replace size={13} aria-hidden="true" />
          <span>Find &amp; Replace (Unchaptered Prose)</span>
        </span>
        <span className="prose-replace-header-note">
          Closed chapters are never touched
        </span>
      </button>

      {undoCount > 0 && proseReplace && (
        <div className="prose-replace-undo-banner" role="status">
          <span>
            Replaced in {undoCount} turn{undoCount === 1 ? "" : "s"}.
          </span>
          <div className="prose-replace-undo-actions">
            <button
              type="button"
              className="btn turn-action-btn"
              disabled={proseReplace.isUndoing}
              onClick={() => void proseReplace.onUndoLast()}
            >
              <RotateCcw size={12} />
              <span>{proseReplace.isUndoing ? "Undoing..." : "Undo last replace"}</span>
            </button>
            {proseReplace.onDismissUndo && (
              <button
                type="button"
                className="prose-replace-dismiss-btn"
                aria-label="Dismiss undo banner"
                onClick={proseReplace.onDismissUndo}
              >
                <X size={12} />
              </button>
            )}
          </div>
        </div>
      )}

      {proseReplace?.undoError && (
        <div className="turn-prose-editor-error" role="alert">
          {proseReplace.undoError}
        </div>
      )}

      {isOpen && (
        <div className="prose-replace-body">
          <p className="turn-prose-editor-note">
            Literal match only (no regex). Edits prose only — mood, inventory, and world
            state stay unchanged.
          </p>

          <div className="prose-replace-inputs">
            <label className="prose-replace-field">
              <span>Search for</span>
              <input
                type="text"
                maxLength={200}
                value={searchText}
                placeholder="e.g. let out a breath"
                onChange={(e) => {
                  setSearchText(e.target.value);
                  setPreview(null);
                }}
              />
            </label>
            <label className="prose-replace-field">
              <span>Replace with (leave empty to delete)</span>
              <input
                ref={replaceInputRef}
                type="text"
                maxLength={500}
                value={replaceText}
                placeholder="Replacement text..."
                onChange={(e) => {
                  setReplaceText(e.target.value);
                  setPreview(null);
                }}
              />
            </label>
          </div>

          {variants.length > 1 && (
            <div className="prose-replace-variants">
              <span>Observed forms:</span>
              {variants.map((variant) => (
                <button
                  key={variant}
                  type="button"
                  className={`prose-replace-variant-chip ${
                    searchText === variant ? "active" : ""
                  }`}
                  onClick={() => {
                    setSearchText(variant);
                    setPreview(null);
                  }}
                >
                  {variant}
                </button>
              ))}
            </div>
          )}

          <div className="prose-replace-controls">
            <div className="prose-replace-scope-group" role="group" aria-label="Replace scope">
              <button
                type="button"
                className={`prose-replace-scope-btn ${
                  scope === "working_memory" ? "active" : ""
                }`}
                onClick={() => {
                  setScope("working_memory");
                  setPreview(null);
                }}
              >
                Working memory (unchaptered)
              </button>
              <button
                type="button"
                className={`prose-replace-scope-btn ${
                  scope === "all_unchaptered" ? "active" : ""
                }`}
                onClick={() => {
                  setScope("all_unchaptered");
                  setPreview(null);
                }}
              >
                All unchaptered turns
              </button>
            </div>

            <div className="prose-replace-toggles">
              <label>
                <input
                  type="checkbox"
                  checked={wholeWord}
                  onChange={(e) => {
                    setWholeWord(e.target.checked);
                    setPreview(null);
                  }}
                />
                Whole word
              </label>
              <label>
                <input
                  type="checkbox"
                  checked={caseSensitive}
                  onChange={(e) => {
                    setCaseSensitive(e.target.checked);
                    setPreview(null);
                  }}
                />
                Case-sensitive
              </label>
              <label>
                <input
                  type="checkbox"
                  checked={preserveCase}
                  disabled={caseSensitive}
                  onChange={(e) => {
                    setPreserveCase(e.target.checked);
                    setPreview(null);
                  }}
                />
                Preserve capitalization
              </label>
            </div>

            <button
              type="button"
              className="prose-diag-action-btn"
              disabled={!campaignId || !searchText.trim() || isPreviewing || isApplying}
              onClick={() => void handlePreview()}
            >
              <Search size={12} />
              <span>{isPreviewing ? "Scanning..." : "Preview matches"}</span>
            </button>
          </div>

          {errorMsg && (
            <div className="turn-prose-editor-error" role="alert">
              {errorMsg}
            </div>
          )}
          {statusMsg && (
            <div className="prose-diag-limit-note" role="status">
              {statusMsg}
            </div>
          )}

          {preview && (
            <>
              <div className="prose-replace-preview-summary">
                <span>
                  {preview.total_match_count} match
                  {preview.total_match_count === 1 ? "" : "es"} across{" "}
                  {preview.matches.length} turn
                  {preview.matches.length === 1 ? "" : "s"} (scanned{" "}
                  {preview.scanned_turn_count} eligible)
                </span>
                {preview.skipped_closed_chapter_count > 0 && (
                  <span>
                    {preview.skipped_closed_chapter_count} skipped in closed chapters
                  </span>
                )}
              </div>

              {preview.matches.length === 0 ? (
                <div className="ui-empty-state ui-empty-state--dashed">
                  <p style={{ margin: 0, fontSize: "0.82rem" }}>
                    No matches found in eligible unchaptered turns.
                  </p>
                </div>
              ) : (
                <>
                  <div className="prose-replace-preview-list">
                    {preview.matches.map((turn) => {
                      const isChecked = checkedIds.has(turn.turn_id);
                      const isInlineOpen = expandedInlineIds.has(turn.turn_id);
                      const overrideValue = resolveOverrideProse(
                        turn,
                        overridesByTurnId,
                      );
                      const effectiveDisabled = !overrideValue.trim();

                      return (
                        <div key={turn.turn_id} className="prose-replace-turn-card">
                          <div className="prose-replace-turn-head">
                            <label className="prose-replace-turn-check">
                              <input
                                type="checkbox"
                                checked={isChecked}
                                disabled={effectiveDisabled}
                                onChange={() => toggleChecked(turn.turn_id)}
                              />
                              <span>
                                Turn #{turn.depth_index} · {turn.actor_name} (
                                {turn.match_count}x)
                              </span>
                            </label>

                            <div className="prose-replace-badges">
                              {turn.already_edited && (
                                <span className="turn-edited-pill">Edited</span>
                              )}
                              {turn.would_become_empty && (
                                <span className="prose-diag-sev-badge prose-diag-sev-badge--high">
                                  Would be empty
                                </span>
                              )}
                              {turn.shared_branch_warning && (
                                <span
                                  className="turn-edited-pill"
                                  title={turn.shared_branch_warning}
                                >
                                  <AlertTriangle size={10} aria-hidden="true" />
                                  Shared branch
                                </span>
                              )}
                              <button
                                type="button"
                                className="prose-diag-replace-btn"
                                onClick={() => toggleInlineEdit(turn.turn_id)}
                              >
                                <Pencil size={10} />
                                <span>{isInlineOpen ? "Hide edit" : "Edit inline"}</span>
                              </button>
                            </div>
                          </div>

                          {turn.snippets.map((snip, idx) => (
                            <div key={idx} className="prose-replace-snippet">
                              {snip.before_prefix}
                              <span className="prose-replace-snippet-del">
                                {snip.before_match}
                              </span>
                              {snip.after_match ? (
                                <span className="prose-replace-snippet-ins">
                                  {snip.after_match}
                                </span>
                              ) : null}
                              {snip.before_suffix}
                            </div>
                          ))}

                          {isInlineOpen && (
                            <textarea
                              className="prose-replace-override-textarea"
                              aria-label={`Override prose for turn ${turn.depth_index}`}
                              value={overrideValue}
                              onChange={(e) => {
                                const nextVal = e.target.value;
                                setOverridesByTurnId((prev) => ({
                                  ...prev,
                                  [turn.turn_id]: nextVal,
                                }));
                                if (nextVal.trim()) {
                                  if (!isChecked) {
                                    setCheckedIds((prev) => {
                                      const next = new Set(prev);
                                      next.add(turn.turn_id);
                                      return next;
                                    });
                                  }
                                } else if (isChecked) {
                                  setCheckedIds((prev) => {
                                    const next = new Set(prev);
                                    next.delete(turn.turn_id);
                                    return next;
                                  });
                                }
                              }}
                            />
                          )}
                        </div>
                      );
                    })}
                  </div>

                  <div className="prose-replace-footer">
                    <span className="prose-replace-header-note">
                      {selectedTurns} turn{selectedTurns === 1 ? "" : "s"} selected (
                      {selectedMatches} match{selectedMatches === 1 ? "" : "es"})
                    </span>
                    <button
                      type="button"
                      className="btn btn-primary turn-action-btn"
                      disabled={!canApply}
                      onClick={() => void handleApply()}
                    >
                      <Replace size={12} />
                      <span>
                        {isApplying
                          ? "Applying..."
                          : `Apply (${selectedTurns} turn${selectedTurns === 1 ? "" : "s"})`}
                      </span>
                    </button>
                  </div>
                </>
              )}
            </>
          )}
        </div>
      )}
    </div>
  );
};
