import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowRight,
  Check,
  Plus,
  RefreshCw,
  Settings,
  Sparkles,
} from "lucide-react";
import { campaignsApi } from "../../api/campaigns";
import { providersApi } from "../../api/providers";
import type {
  LLMProvider,
  MechanicsTopicId,
  ProseDiagnosticsResponse,
  ProviderType,
  TurnTelemetry,
} from "../../types";
import {
  PROSE_GUIDANCE_MAX_CHARS,
  type AppendNarratorHintStatus,
  hasNarratorGuidanceHint,
} from "../../utils/mentions";
import type { DiagnosticHintMeta } from "../../utils/proseGuidance";
import { resolveModelSupportedParameters } from "../models/modelPickerLogic";
import { MechanicsHelpButton } from "../shared/MechanicsHelpButton";
import type { ProseVarietyAutoModalConfig } from "./ContextHealthZoneBar";
import { ProseAutoModeBar } from "./proseDiagnostics/ProseAutoModeBar";
import { ProseGuidanceImpactPanel } from "./proseDiagnostics/ProseGuidanceImpactPanel";
import { ProseReplacePanel } from "./proseDiagnostics/ProseReplacePanel";
import type { ProseReplacePrefill } from "./proseDiagnostics/proseReplaceHelpers";
import { ProseTrendSparkline } from "./proseDiagnostics/ProseTrendSparkline";
import { ProseTurnPresenceStrip } from "./proseDiagnostics/ProseTurnPresenceStrip";
import {
  type ActorSamplerContext,
  PROSE_DIAGNOSTICS_WINDOWS,
  formatTurnDepthSummary,
  getProseStatusMeta,
  getSeverityBadgeClass,
  getSeverityBadgeLabel,
} from "./proseDiagnosticsHelpers";

export interface ContextHealthProseTabProps {
  campaignId: string | null;
  leafTurnId?: string | null;
  telemetry?: TurnTelemetry | null;
  composerInputText?: string;
  onInsertNarratorHint?: (
    hintText: string,
    meta?: DiagnosticHintMeta
  ) => AppendNarratorHintStatus;
  onApplyTopNarratorHints?: (
    hints: readonly string[],
    metas?: readonly (DiagnosticHintMeta | undefined)[]
  ) => {
    addedCount: number;
    duplicateCount: number;
    limitReached: boolean;
  };
  onFocusComposer?: () => void;
  onOpenSettings?: () => void;
  onOpenHelp?: (topicId: MechanicsTopicId) => void;
  proseVarietyAuto?: ProseVarietyAutoModalConfig;
  actorSamplerContext?: ActorSamplerContext | null;
  initialDiagnostics?: ProseDiagnosticsResponse | null;
  initialDiagnosticsError?: string | null;
}

export const ContextHealthProseTab: React.FC<ContextHealthProseTabProps> = ({
  campaignId,
  leafTurnId = null,
  telemetry = null,
  composerInputText = "",
  onInsertNarratorHint,
  onApplyTopNarratorHints,
  onFocusComposer,
  onOpenSettings,
  onOpenHelp,
  proseVarietyAuto,
  actorSamplerContext,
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
  const [replacePrefill, setReplacePrefill] = useState<ProseReplacePrefill | null>(null);
  const prefillReplace = (searchText: string, variants?: string[]) =>
    setReplacePrefill({ searchText, variants, nonce: Date.now() });
  const renderReplaceBtn = (searchText: string, variants?: string[]) =>
    campaignId ? (
      <button type="button" className="prose-diag-replace-btn" onClick={() => prefillReplace(searchText, variants)}>
        Replace…
      </button>
    ) : null;
  const [providersList, setProvidersList] = useState<LLMProvider[]>([]);
  const reqSeqRef = useRef(0);
  const autoRefreshNonce = proseVarietyAuto?.diagnosticsRefreshNonce ?? 0;

  const explicitActorSamplerContext =
    actorSamplerContext !== undefined
      ? actorSamplerContext
      : proseVarietyAuto?.actorSamplerContext;
  const phase4Call = telemetry?.phases?.phase4_prose?.calls?.[0] ?? null;
  const actorProviderId =
    phase4Call?.provider_id ?? proseVarietyAuto?.actorProfile?.provider_id ?? null;
  const actorProviderType =
    (phase4Call?.provider_type as ProviderType | undefined) ?? null;
  const actorModel =
    phase4Call?.model ?? proseVarietyAuto?.actorProfile?.model ?? "";

  useEffect(() => {
    if (
      explicitActorSamplerContext !== undefined ||
      initialDiagnostics !== undefined ||
      (!actorProviderId && !actorModel.trim())
    ) {
      return;
    }
    const controller = new AbortController();
    let cancelled = false;
    providersApi
      .listProviders(controller.signal)
      .then((items) => {
        if (!cancelled) setProvidersList(items);
      })
      .catch(() => {
        if (!cancelled) setProvidersList([]);
      });
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [
    explicitActorSamplerContext,
    initialDiagnostics,
    actorProviderId,
    actorModel,
  ]);

  const resolvedActorSamplerContext = useMemo<ActorSamplerContext | null>(() => {
    if (explicitActorSamplerContext !== undefined) {
      return explicitActorSamplerContext;
    }
    const byId = actorProviderId
      ? providersList.find((p) => p.id === actorProviderId)
      : undefined;
    const typeMatches =
      !byId && actorProviderType
        ? providersList.filter((p) => p.type === actorProviderType)
        : [];
    const matchedProvider =
      byId ?? (typeMatches.length === 1 ? typeMatches[0] : undefined);
    const effectiveType = matchedProvider?.type ?? actorProviderType ?? null;
    if (!effectiveType) {
      return null;
    }
    return {
      providerType: effectiveType,
      model: actorModel,
      protocol: null,
      supportedParameters: resolveModelSupportedParameters(
        matchedProvider,
        undefined,
        actorModel
      ),
    };
  }, [
    explicitActorSamplerContext,
    actorProviderId,
    actorProviderType,
    actorModel,
    providersList,
  ]);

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
    autoRefreshNonce,
    initialDiagnostics,
    initialDiagnosticsError,
  ]);

  const effectiveAutoEnabled =
    proseVarietyAuto?.autoModeEnabled ?? diagnostics?.auto_mode_enabled ?? false;
  const effectiveSensitivity =
    proseVarietyAuto?.autoSensitivity ??
    diagnostics?.auto_sensitivity ??
    "balanced";

  const activeAutoIdSet = useMemo(() => {
    if (!effectiveAutoEnabled) return new Set<string>();
    if (proseVarietyAuto) {
      return new Set(proseVarietyAuto.activeAutoHintIds);
    }
    return new Set(
      (diagnostics?.active_auto_hints ?? []).map((hint) => hint.hint_id)
    );
  }, [effectiveAutoEnabled, proseVarietyAuto, diagnostics?.active_auto_hints]);

  const handleInsertSingle = (hintText: string, meta?: DiagnosticHintMeta) => {
    if (!onInsertNarratorHint) return;
    const status = onInsertNarratorHint(hintText, meta);
    if (status === "limit_reached") {
      setLimitNotice(
        `Staged Prose Guidance is capped at ${PROSE_GUIDANCE_MAX_CHARS} characters. Remove or shorten an entry before adding another.`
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
    const eligible = diagnostics.corrective_hints.filter(
      (h) => !activeAutoIdSet.has(h.id)
    );
    const hintTexts = eligible.map((h) => h.hint_text);
    const metas: DiagnosticHintMeta[] = eligible.map((h) => ({
      hintId: h.id,
      category: h.category,
      targetTerm: h.target_term,
      label: h.label,
    }));
    const res = onApplyTopNarratorHints(hintTexts, metas);
    if (res.addedCount > 0) {
      setBatchAddedAny(true);
    }
    if (res.limitReached) {
      setLimitNotice(
        res.addedCount > 0
          ? `Added ${res.addedCount} hint(s); remaining hints would exceed the ${PROSE_GUIDANCE_MAX_CHARS}-character Prose Guidance cap.`
          : `Staged Prose Guidance is capped at ${PROSE_GUIDANCE_MAX_CHARS} characters.`
      );
    } else {
      setLimitNotice(null);
    }
  };

  const renderHintButton = (hintText: string, meta?: DiagnosticHintMeta) => {
    const isAutoActive = Boolean(meta?.hintId && activeAutoIdSet.has(meta.hintId));
    if (isAutoActive) {
      return (
        <button
          type="button"
          className="prose-diag-hint-btn is-auto-active"
          disabled
          title="Currently staged automatically by Auto Mode"
        >
          <Sparkles size={11} />
          <span>Auto-active</span>
        </button>
      );
    }
    const added = hasNarratorGuidanceHint(composerInputText, hintText);
    return (
      <button
        type="button"
        className={`prose-diag-hint-btn${added ? " is-added" : ""}`}
        disabled={added || !onInsertNarratorHint}
        onClick={() => handleInsertSingle(hintText, meta)}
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
  const windowTurnDepths = diagnostics?.window_turn_depths ?? [];
  const activeDepth =
    windowTurnDepths.length > 0
      ? windowTurnDepths[windowTurnDepths.length - 1]
      : 0;
  const turnTrend = diagnostics?.turn_trend ?? [];
  const guidanceImpacts = diagnostics?.guidance_impacts ?? [];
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

          <ProseAutoModeBar
            autoModeEnabled={effectiveAutoEnabled}
            autoSensitivity={effectiveSensitivity}
            activeAutoCount={activeAutoIdSet.size}
            snoozedHints={diagnostics.snoozed_hints ?? []}
            activeDepth={activeDepth}
            selectedWindow={windowSize}
            isUpdating={proseVarietyAuto?.isUpdatingSettings}
            onToggleAutoMode={proseVarietyAuto?.onToggleAutoMode}
            onChangeSensitivity={proseVarietyAuto?.onChangeSensitivity}
            onUnmuteSnooze={proseVarietyAuto?.onUnmuteSnooze}
          />
          <ProseReplacePanel
            campaignId={campaignId}
            leafTurnId={leafTurnId}
            proseReplace={proseVarietyAuto?.proseReplace}
            prefill={replacePrefill}
            onApplied={() => setRefreshSeq((n) => n + 1)}
          />

          {!effectiveAutoEnabled &&
            diagnostics.overall_status === "elevated" &&
            proseVarietyAuto?.onToggleAutoMode && (
              <div className="prose-auto-elevated-callout" role="status">
                <span>
                  Repetition is elevated — enable Auto Mode to automatically steer
                  top recurring tics on upcoming turns.
                </span>
                <button
                  type="button"
                  className="prose-impact-samplers-btn"
                  disabled={proseVarietyAuto.isUpdatingSettings}
                  onClick={() => proseVarietyAuto.onToggleAutoMode?.(true)}
                >
                  <Sparkles size={11} aria-hidden="true" />
                  <span>Enable Auto Mode</span>
                </button>
              </div>
            )}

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
          ) : (
            <>
              <ProseTrendSparkline turnTrend={turnTrend} />
              <ProseGuidanceImpactPanel
                impacts={guidanceImpacts}
                onOpenSettings={onOpenSettings}
                actorSamplerContext={resolvedActorSamplerContext}
                autoModeEnabled={effectiveAutoEnabled}
                autoSensitivity={effectiveSensitivity}
                isUpdatingAutoSettings={proseVarietyAuto?.isUpdatingSettings}
                onEnableAutoMode={
                  proseVarietyAuto?.onToggleAutoMode
                    ? () => proseVarietyAuto.onToggleAutoMode?.(true)
                    : undefined
                }
                onUpgradeAutoSensitivity={
                  proseVarietyAuto?.onChangeSensitivity
                    ? () => proseVarietyAuto.onChangeSensitivity?.("strict")
                    : undefined
                }
              />

              {diagnostics.overall_status === "clean" &&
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
                            {renderHintButton(hint.hint_text, {
                              hintId: hint.id,
                              category: hint.category,
                              targetTerm: hint.target_term,
                              label: hint.label,
                            })}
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
                      {diagnostics.mannerism_hits.map((hit) => {
                        const hintId = `mannerism:${hit.family_id}`;
                        return (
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
                              <div className="prose-diag-card-actions">
                                {renderReplaceBtn(hit.matched_variants[0] ?? hit.family_label, hit.matched_variants)}
                                {renderHintButton(hit.hint_text, {
                                  hintId,
                                  category: "mannerism",
                                  targetTerm: hit.family_label,
                                  label: `${hit.family_label} (${hit.count}x)`,
                                })}
                              </div>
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
                            <ProseTurnPresenceStrip
                              windowTurnDepths={windowTurnDepths}
                              hitTurnDepths={hit.turn_depths}
                              turnTrend={turnTrend}
                              hintId={hintId}
                            />
                            {hit.matched_variants.length > 0 && (
                              <div className="prose-diag-snippet">
                                Forms: {hit.matched_variants.join(", ")}
                              </div>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  )}

                  {diagnostics.repeated_phrases.length > 0 && (
                    <div className="prose-diag-section">
                      <div className="prose-diag-section-title">
                        Repeated Phrases ({diagnostics.repeated_phrases.length})
                      </div>
                      {diagnostics.repeated_phrases.map((item) => {
                        const hintId = `phrase:${item.phrase.replace(/ /g, "_")}`;
                        return (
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
                              <div className="prose-diag-card-actions">
                                {renderReplaceBtn(item.phrase)}
                                {renderHintButton(item.hint_text, {
                                  hintId,
                                  category: "phrase",
                                  targetTerm: item.phrase,
                                  label: `'${item.phrase}' (${item.count}x)`,
                                })}
                              </div>
                            </div>
                            <div className="prose-diag-meta">
                              <span>
                                {item.count}x across {item.turn_count} turns
                              </span>
                              <span>{formatTurnDepthSummary(item.turn_depths)}</span>
                            </div>
                            <ProseTurnPresenceStrip
                              windowTurnDepths={windowTurnDepths}
                              hitTurnDepths={item.turn_depths}
                              turnTrend={turnTrend}
                              hintId={hintId}
                            />
                            {item.sample_snippet && (
                              <div className="prose-diag-snippet">
                                &ldquo;{item.sample_snippet}&rdquo;
                              </div>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  )}

                  {diagnostics.sentence_openers.length > 0 && (
                    <div className="prose-diag-section">
                      <div className="prose-diag-section-title">
                        Sentence Openers ({diagnostics.sentence_openers.length})
                      </div>
                      {diagnostics.sentence_openers.map((item) => {
                        const hintId = `opener:${item.opener.replace(/ /g, "_")}`;
                        return (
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
                              <div className="prose-diag-card-actions">
                                {renderReplaceBtn(item.opener)}
                                {renderHintButton(item.hint_text, {
                                  hintId,
                                  category: "opener",
                                  targetTerm: item.opener,
                                  label: `Opener '${item.opener}' (${item.share_pct.toFixed(1)}%)`,
                                })}
                              </div>
                            </div>
                            <div className="prose-diag-meta">
                              <span>
                                {item.count}x ({item.share_pct.toFixed(1)}% of narrative
                                sentences)
                              </span>
                              <span>{formatTurnDepthSummary(item.turn_depths)}</span>
                            </div>
                            <ProseTurnPresenceStrip
                              windowTurnDepths={windowTurnDepths}
                              hitTurnDepths={item.turn_depths}
                              turnTrend={turnTrend}
                              hintId={hintId}
                            />
                          </div>
                        );
                      })}
                    </div>
                  )}
                </>
              )}
            </>
          )}
        </>
      )}
    </div>
  );
};
