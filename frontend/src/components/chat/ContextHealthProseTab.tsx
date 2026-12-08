import React, { useEffect, useRef, useState } from "react";
import {
  ArrowRight,
  Check,
  Plus,
  RefreshCw,
  Settings,
  Sparkles,
} from "lucide-react";
import { campaignsApi } from "../../api/campaigns";
import type {
  MechanicsTopicId,
  ProseDiagnosticsResponse,
} from "../../types";
import {
  PROSE_GUIDANCE_MAX_CHARS,
  type AppendNarratorHintStatus,
  hasNarratorGuidanceHint,
} from "../../utils/mentions";
import { MechanicsHelpButton } from "../shared/MechanicsHelpButton";
import {
  PROSE_DIAGNOSTICS_WINDOWS,
  formatTurnDepthSummary,
  getProseStatusMeta,
  getSeverityBadgeClass,
  getSeverityBadgeLabel,
} from "./proseDiagnosticsHelpers";

export interface ContextHealthProseTabProps {
  campaignId: string | null;
  leafTurnId?: string | null;
  composerInputText?: string;
  onInsertNarratorHint?: (hintText: string) => AppendNarratorHintStatus;
  onApplyTopNarratorHints?: (hints: readonly string[]) => {
    addedCount: number;
    duplicateCount: number;
    limitReached: boolean;
  };
  onFocusComposer?: () => void;
  onOpenSettings?: () => void;
  onOpenHelp?: (topicId: MechanicsTopicId) => void;
  initialDiagnostics?: ProseDiagnosticsResponse | null;
  initialDiagnosticsError?: string | null;
}

export const ContextHealthProseTab: React.FC<ContextHealthProseTabProps> = ({
  campaignId,
  leafTurnId = null,
  composerInputText = "",
  onInsertNarratorHint,
  onApplyTopNarratorHints,
  onFocusComposer,
  onOpenSettings,
  onOpenHelp,
  initialDiagnostics,
  initialDiagnosticsError = null,
}) => {
  const [windowSize, setWindowSize] = useState<number>(20);
  const [refreshSeq, setRefreshSeq] = useState(0);
  const [diagnostics, setDiagnostics] = useState<ProseDiagnosticsResponse | null>(
    initialDiagnostics ?? null
  );
  const [loading, setLoading] = useState<boolean>(
    initialDiagnostics === undefined &&
      initialDiagnosticsError == null &&
      Boolean(campaignId)
  );
  const [errorMsg, setErrorMsg] = useState<string | null>(initialDiagnosticsError);
  const [limitNotice, setLimitNotice] = useState<string | null>(null);
  const [batchAddedAny, setBatchAddedAny] = useState(false);
  const reqSeqRef = useRef(0);

  useEffect(() => {
    if (initialDiagnostics !== undefined || initialDiagnosticsError != null) {
      setDiagnostics(initialDiagnostics ?? null);
      setErrorMsg(initialDiagnosticsError);
      setLoading(false);
      return;
    }
    if (!campaignId) {
      setDiagnostics(null);
      setLoading(false);
      return;
    }

    const requestId = ++reqSeqRef.current;
    const controller = new AbortController();
    let cancelled = false;
    setLoading(true);
    setErrorMsg(null);

    campaignsApi
      .getProseDiagnostics(campaignId, {
        window: windowSize,
        leafTurnId,
        signal: controller.signal,
      })
      .then((res) => {
        if (cancelled || reqSeqRef.current !== requestId) return;
        setDiagnostics(res);
        setLoading(false);
      })
      .catch((err) => {
        if (cancelled || reqSeqRef.current !== requestId) return;
        const msg =
          err instanceof Error && err.message
            ? err.message
            : "Failed to analyze campaign prose.";
        setErrorMsg(msg);
        setLoading(false);
      });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [
    campaignId,
    leafTurnId,
    windowSize,
    refreshSeq,
    initialDiagnostics,
    initialDiagnosticsError,
  ]);

  const handleInsertSingle = (hintText: string) => {
    if (!onInsertNarratorHint) return;
    const status = onInsertNarratorHint(hintText);
    if (status === "limit_reached") {
      setLimitNotice(
        `Composer @narrator guidance is capped at ${PROSE_GUIDANCE_MAX_CHARS} characters. Remove an older @narrator line before adding another.`
      );
      return;
    }
    setLimitNotice(null);
    if (status === "added") {
      setBatchAddedAny(true);
    }
  };

  const handleInsertTop = () => {
    if (!diagnostics || !onApplyTopNarratorHints) return;
    const hintTexts = diagnostics.corrective_hints.map((h) => h.hint_text);
    const res = onApplyTopNarratorHints(hintTexts);
    if (res.addedCount > 0) {
      setBatchAddedAny(true);
    }
    if (res.limitReached) {
      setLimitNotice(
        res.addedCount > 0
          ? `Added ${res.addedCount} hint(s); remaining hints would exceed the ${PROSE_GUIDANCE_MAX_CHARS}-character @narrator cap.`
          : `Composer @narrator guidance is capped at ${PROSE_GUIDANCE_MAX_CHARS} characters.`
      );
    } else {
      setLimitNotice(null);
    }
  };

  const renderHintButton = (hintText: string) => {
    const added = hasNarratorGuidanceHint(composerInputText, hintText);
    return (
      <button
        type="button"
        className={`prose-diag-hint-btn${added ? " is-added" : ""}`}
        disabled={added || !onInsertNarratorHint}
        onClick={() => handleInsertSingle(hintText)}
      >
        {added ? <Check size={11} /> : <Plus size={11} />}
        <span>{added ? "Added" : "@narrator:"}</span>
      </button>
    );
  };

  const statusMeta = diagnostics
    ? getProseStatusMeta(diagnostics.overall_status)
    : null;
  const mattrPct = diagnostics
    ? `${Math.round(diagnostics.lexical_diversity_mattr * 100)}%`
    : "—";
  const hasAnyAddedHint = Boolean(
    diagnostics &&
      (diagnostics.corrective_hints.some((h) =>
        hasNarratorGuidanceHint(composerInputText, h.hint_text)
      ) ||
        diagnostics.mannerism_hits.some((h) =>
          hasNarratorGuidanceHint(composerInputText, h.hint_text)
        ) ||
        diagnostics.repeated_phrases.some((p) =>
          hasNarratorGuidanceHint(composerInputText, p.hint_text)
        ) ||
        diagnostics.sentence_openers.some((o) =>
          hasNarratorGuidanceHint(composerInputText, o.hint_text)
        ))
  );

  return (
    <div
      role="tabpanel"
      aria-labelledby="context-health-tab-prose-variety"
      className="context-health-tab-panel"
    >
      <div className="prose-diag-toolbar">
        <div
          className="prose-diag-window-group"
          role="group"
          aria-label="Analysis window"
        >
          {PROSE_DIAGNOSTICS_WINDOWS.map((win) => (
            <button
              key={win}
              type="button"
              className={`prose-diag-window-btn${windowSize === win ? " is-active" : ""}`}
              disabled={loading}
              onClick={() => setWindowSize(win)}
            >
              Last {win}
            </button>
          ))}
        </div>

        <div className="prose-diag-toolbar-actions">
          <button
            type="button"
            className="prose-diag-action-btn"
            disabled={loading || !campaignId}
            onClick={() => setRefreshSeq((n) => n + 1)}
          >
            <RefreshCw size={12} />
            <span>Refresh</span>
          </button>
          {onOpenSettings && (
            <button
              type="button"
              className="prose-diag-action-btn"
              onClick={onOpenSettings}
            >
              <Settings size={12} />
              <span>Actor Samplers</span>
            </button>
          )}
          <MechanicsHelpButton
            topicId="directing-prose-diagnostics"
            label="Prose Variety & Repetition Diagnostics"
            onOpenHelp={onOpenHelp}
          />
        </div>
      </div>

      {errorMsg ? (
        <div className="ui-empty-state ui-empty-state--dashed">
          <p style={{ margin: 0, fontWeight: 600 }}>{errorMsg}</p>
          <div style={{ marginTop: 8 }}>
            <button
              type="button"
              className="prose-diag-action-btn"
              onClick={() => setRefreshSeq((n) => n + 1)}
            >
              <RefreshCw size={12} />
              <span>Retry</span>
            </button>
          </div>
        </div>
      ) : loading && !diagnostics ? (
        <div className="ui-empty-state ui-empty-state--dashed">
          <p style={{ margin: 0, fontWeight: 600 }}>
            Analyzing branch prose repetition...
          </p>
        </div>
      ) : !diagnostics ? (
        <div className="ui-empty-state ui-empty-state--dashed">
          <p style={{ margin: 0, fontWeight: 600 }}>
            Open a campaign to inspect prose variety diagnostics.
          </p>
        </div>
      ) : (
        <>
          <div className="context-health-summary-bar">
            <div className="context-health-summary-stat">
              <span className="context-health-stat-label">Variety Status</span>
              <span
                className={`prose-diag-status-pill ${statusMeta?.className ?? ""}`}
              >
                {statusMeta?.label}
              </span>
            </div>
            <div className="context-health-summary-stat">
              <span className="context-health-stat-label">Generated Turns</span>
              <strong>{diagnostics.analyzed_turn_count}</strong>
            </div>
            <div className="context-health-summary-stat">
              <span className="context-health-stat-label">Words</span>
              <strong>{diagnostics.total_words}</strong>
            </div>
            <div className="context-health-summary-stat">
              <span className="context-health-stat-label">Lexical Variety</span>
              <strong>{mattrPct}</strong>
            </div>
          </div>

          {limitNotice && (
            <div className="prose-diag-limit-note" role="status">
              {limitNotice}
            </div>
          )}

          {diagnostics.overall_status === "insufficient_data" ? (
            <div className="ui-empty-state ui-empty-state--dashed">
              <p style={{ margin: 0, fontWeight: 600 }}>
                Need at least 3 generated turns on this branch.
              </p>
              <p
                style={{
                  margin: "6px 0 0",
                  color: "var(--text-muted)",
                  fontSize: "0.84rem",
                }}
              >
                Turn #0 opening prose is excluded. Play a few turns to surface recurring phrases,
                mannerisms, and sentence openers.
              </p>
            </div>
          ) : diagnostics.overall_status === "clean" &&
            diagnostics.corrective_hints.length === 0 ? (
            <div className="ui-empty-state ui-empty-state--dashed">
              <p style={{ margin: 0, fontWeight: 600 }}>
                No notable repetition detected across the last{" "}
                {diagnostics.analyzed_turn_count} generated turns.
              </p>
              <p
                style={{
                  margin: "6px 0 0",
                  color: "var(--text-muted)",
                  fontSize: "0.84rem",
                }}
              >
                Lexical diversity (MATTR {mattrPct}) and sentence openers look healthy.
              </p>
            </div>
          ) : (
            <>
              {diagnostics.corrective_hints.length > 0 && (
                <div className="prose-diag-hints-panel">
                  <div className="prose-diag-hints-head">
                    <span className="prose-diag-hints-title">
                      <Sparkles size={13} />
                      Ephemeral @narrator Corrective Hints (Next Turn Only)
                    </span>
                    <div className="prose-diag-hints-actions">
                      {onApplyTopNarratorHints && (
                        <button
                          type="button"
                          className="prose-diag-primary-hint-btn"
                          onClick={handleInsertTop}
                        >
                          <Plus size={12} />
                          <span>Add Top Hints to @narrator:</span>
                        </button>
                      )}
                      {(batchAddedAny || hasAnyAddedHint) && onFocusComposer && (
                        <button
                          type="button"
                          className="prose-diag-return-btn"
                          onClick={onFocusComposer}
                        >
                          <span>Return to Composer</span>
                          <ArrowRight size={12} />
                        </button>
                      )}
                    </div>
                  </div>
                  {diagnostics.corrective_hints.map((hint) => (
                    <div key={hint.id} className="prose-diag-card">
                      <div className="prose-diag-card-top">
                        <div className="prose-diag-term">
                          <span
                            className={`prose-diag-sev-badge ${getSeverityBadgeClass(hint.severity)}`}
                          >
                            {getSeverityBadgeLabel(hint.severity)}
                          </span>
                          <span>{hint.label}</span>
                        </div>
                        {renderHintButton(hint.hint_text)}
                      </div>
                      <div className="prose-diag-meta">{hint.hint_text}</div>
                    </div>
                  ))}
                </div>
              )}

              {diagnostics.mannerism_hits.length > 0 && (
                <div className="prose-diag-section">
                  <div className="prose-diag-section-title">
                    Mannerisms &amp; Body Tics ({diagnostics.mannerism_hits.length})
                  </div>
                  {diagnostics.mannerism_hits.map((hit) => (
                    <div key={hit.family_id} className="prose-diag-card">
                      <div className="prose-diag-card-top">
                        <div className="prose-diag-term">
                          <span
                            className={`prose-diag-sev-badge ${getSeverityBadgeClass(hit.severity)}`}
                          >
                            {getSeverityBadgeLabel(hit.severity)}
                          </span>
                          <span>{hit.family_label}</span>
                        </div>
                        {renderHintButton(hit.hint_text)}
                      </div>
                      <div className="prose-diag-meta">
                        <span>
                          {hit.count}x across {hit.turn_count} turns
                        </span>
                        <span>{formatTurnDepthSummary(hit.turn_depths)}</span>
                        {hit.speaker_names.length > 0 && (
                          <span>Speakers: {hit.speaker_names.join(", ")}</span>
                        )}
                      </div>
                      {hit.matched_variants.length > 0 && (
                        <div className="prose-diag-snippet">
                          Forms: {hit.matched_variants.join(", ")}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )}

              {diagnostics.repeated_phrases.length > 0 && (
                <div className="prose-diag-section">
                  <div className="prose-diag-section-title">
                    Repeated Phrases ({diagnostics.repeated_phrases.length})
                  </div>
                  {diagnostics.repeated_phrases.map((item) => (
                    <div key={item.phrase} className="prose-diag-card">
                      <div className="prose-diag-card-top">
                        <div className="prose-diag-term">
                          <span
                            className={`prose-diag-sev-badge ${getSeverityBadgeClass(item.severity)}`}
                          >
                            {getSeverityBadgeLabel(item.severity)}
                          </span>
                          <span>&ldquo;{item.phrase}&rdquo;</span>
                        </div>
                        {renderHintButton(item.hint_text)}
                      </div>
                      <div className="prose-diag-meta">
                        <span>
                          {item.count}x across {item.turn_count} turns
                        </span>
                        <span>{formatTurnDepthSummary(item.turn_depths)}</span>
                      </div>
                      {item.sample_snippet && (
                        <div className="prose-diag-snippet">
                          &ldquo;{item.sample_snippet}&rdquo;
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )}

              {diagnostics.sentence_openers.length > 0 && (
                <div className="prose-diag-section">
                  <div className="prose-diag-section-title">
                    Sentence Openers ({diagnostics.sentence_openers.length})
                  </div>
                  {diagnostics.sentence_openers.map((item) => (
                    <div key={item.opener} className="prose-diag-card">
                      <div className="prose-diag-card-top">
                        <div className="prose-diag-term">
                          <span
                            className={`prose-diag-sev-badge ${getSeverityBadgeClass(item.severity)}`}
                          >
                            {getSeverityBadgeLabel(item.severity)}
                          </span>
                          <span>&ldquo;{item.opener}...&rdquo;</span>
                        </div>
                        {renderHintButton(item.hint_text)}
                      </div>
                      <div className="prose-diag-meta">
                        <span>
                          {item.count}x ({item.share_pct.toFixed(1)}% of narrative
                          sentences)
                        </span>
                        <span>{formatTurnDepthSummary(item.turn_depths)}</span>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </>
          )}
        </>
      )}
    </div>
  );
};
