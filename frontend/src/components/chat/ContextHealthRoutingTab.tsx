import React from "react";
import { AlertTriangle, CheckCircle2, Clock, Cpu, GitBranch, ShieldAlert } from "lucide-react";
import type { ModelRoutingConfig, TurnNodeRecord } from "../../types";
import { formatDurationMs } from "./proseTelemetryHelpers";
import {
  formatClassifierModeLabel,
  formatRoutingSourceLabel,
  hasMeaningfulRoutingData,
} from "./routingHelpers";

export interface ContextHealthRoutingTabProps {
  inspectedTurn: TurnNodeRecord | null;
  routingConfig?: ModelRoutingConfig | null;
  turnDepth?: number | null;
}

export const ContextHealthRoutingTab: React.FC<ContextHealthRoutingTabProps> = ({
  inspectedTurn,
  routingConfig = null,
  turnDepth = null,
}) => {
  const routing = inspectedTurn?.routing ?? null;
  const scores = routing?.classification_scores ?? [];
  const depthLabel = inspectedTurn?.depth_index ?? turnDepth;
  const hasAnyData = hasMeaningfulRoutingData(routing);

  if (!routing || !hasAnyData) {
    return (
      <div className="context-health-tab-panel">
        <div className="ui-empty-state ui-empty-state--dashed">
          <p style={{ margin: 0, fontWeight: 600 }}>
            {routingConfig?.enabled
              ? "No routing diagnostics recorded for this turn."
              : "Situational routing was not active on this turn."}
          </p>
          <p
            style={{
              margin: "6px 0 0",
              color: "var(--text-muted)",
              fontSize: "0.84rem",
            }}
          >
            {inspectedTurn?.depth_index === 0
              ? "Opening scenes (Turn #0) do not run the situational routing classifier."
              : routingConfig?.enabled
                ? "Send a message with enabled routing rules to capture per-rule confidence scores and routing decisions."
                : "Enable Situational Model Routing in Settings to score turns and inspect rule matches here."}
          </p>
        </div>
      </div>
    );
  }

  const routeLabel = routing.rule_name || routing.rule_id || "Primary";
  const scopeLabel =
    routing.clerk_swapped || routing.scope === "actor_and_clerk"
      ? "Actor + Clerk"
      : "Actor only";
  const latencyLabel =
    routing.classifier_latency_ms != null
      ? formatDurationMs(routing.classifier_latency_ms) ??
        `${routing.classifier_latency_ms}ms`
      : null;
  const scorableEnabledCount = (routingConfig?.rules ?? []).filter(
    (r) => r.enabled && Boolean(r.condition.trim())
  ).length;

  return (
    <div className="context-health-tab-panel">
      <div className="context-health-routing-card context-health-routing-card--detail">
        <div className="context-health-routing-head">
          <GitBranch size={14} color="var(--accent-violet)" />
          <strong>
            {depthLabel != null ? `Turn #${depthLabel} Route:` : "Selected Route:"}{" "}
            {routeLabel}
          </strong>
          <span className="context-health-routing-chip">
            {formatRoutingSourceLabel(routing.source)}
            {routing.confidence != null
              ? ` · ${Math.round(routing.confidence * 100)}%`
              : ""}
          </span>
          <span className="context-health-routing-chip">{scopeLabel}</span>
          {routing.sticky_cooldown_remaining > 0 && (
            <span className="context-health-routing-chip">
              Cooldown: {routing.sticky_cooldown_remaining} turn
              {routing.sticky_cooldown_remaining === 1 ? "" : "s"} left
            </span>
          )}
        </div>

        <div className="context-health-routing-sub">
          Actor model: <code>{routing.actor_model || "Primary"}</code>
          {routing.actor_provider_name ? ` (${routing.actor_provider_name})` : ""}
          {routing.reason ? ` — ${routing.reason}` : ""}
        </div>

        {routing.fallback_triggered && routing.fallback_reason && (
          <div className="context-health-routing-warn">
            <AlertTriangle size={12} aria-hidden="true" />{" "}
            <span>Reactive safety fallback triggered: {routing.fallback_reason}</span>
          </div>
        )}

        {routing.sticky_preemption_blocked_rule_name && (
          <div className="context-health-routing-note">
            <ShieldAlert size={12} aria-hidden="true" />{" "}
            <span>
              Non-strict match <strong>{routing.sticky_preemption_blocked_rule_name}</strong>{" "}
              passed its threshold, but active Strict sticky cooldown stayed locked.
            </span>
          </div>
        )}

        {routing.warning && (
          <div className="context-health-routing-warn">
            <AlertTriangle size={12} aria-hidden="true" />{" "}
            <span>{routing.warning}</span>
          </div>
        )}
      </div>

      <div className="context-health-routing-meta-row">
        <span className="context-health-routing-meta-item">
          <Cpu size={12} aria-hidden="true" />
          <span>Classifier:</span>
          <strong>{formatClassifierModeLabel(routing.classifier_mode)}</strong>
        </span>
        {routing.classifier_model && (
          <span className="context-health-routing-meta-item">
            <span>Model:</span>
            <code>{routing.classifier_model}</code>
          </span>
        )}
        {latencyLabel && (
          <span className="context-health-routing-meta-item">
            <Clock size={12} aria-hidden="true" />
            <span>Latency:</span>
            <strong>{latencyLabel}</strong>
          </span>
        )}
      </div>

      <div className="context-health-routing-scores-section">
        <div className="internals-group-label">
          Rule Classification Scores ({scores.length})
        </div>

        {scores.length > 0 ? (
          <div className="routing-score-list">
            {scores.map((sc) => {
              const isWinner =
                Boolean(routing.rule_id) &&
                routing.rule_id === sc.rule_id &&
                (routing.source === "classifier_phase1" ||
                  routing.source === "classifier_standalone");
              return (
                <div
                  key={sc.rule_id}
                  className={`routing-score-row context-health-routing-score-row${
                    isWinner ? " is-winner" : ""
                  }`}
                >
                  <div className="routing-score-meta">
                    <span className="context-health-routing-score-name">
                      <span>{sc.rule_name || sc.rule_id}</span>
                      {sc.strict && (
                        <span className="routing-badge routing-badge--strict">
                          <ShieldAlert size={10} aria-hidden="true" />
                          Strict
                        </span>
                      )}
                      {isWinner && (
                        <span className="routing-badge context-health-routing-winner-badge">
                          <CheckCircle2 size={10} aria-hidden="true" />
                          Winner
                        </span>
                      )}
                    </span>
                    <span
                      className={
                        sc.passed
                          ? "routing-score-val routing-score-val--pass"
                          : "routing-score-val"
                      }
                    >
                      {Math.round(sc.confidence * 100)}% (min{" "}
                      {Math.round(sc.threshold * 100)}%)
                    </span>
                  </div>
                  <div className="routing-score-bar-track context-health-routing-bar-track">
                    <div
                      className={`routing-score-bar-fill${
                        sc.passed ? " routing-score-bar-fill--pass" : ""
                      }`}
                      style={{
                        width: `${Math.min(100, Math.max(0, sc.confidence * 100))}%`,
                      }}
                    />
                    <span
                      className="context-health-routing-threshold-marker"
                      style={{
                        left: `${Math.min(100, Math.max(0, sc.threshold * 100))}%`,
                      }}
                      title={`Threshold: ${Math.round(sc.threshold * 100)}%`}
                      aria-hidden="true"
                    />
                  </div>
                  {sc.reason && (
                    <div className="routing-score-reason">{sc.reason}</div>
                  )}
                </div>
              );
            })}
          </div>
        ) : (
          <div className="ui-empty-state ui-empty-state--dashed">
            <p style={{ margin: 0, fontWeight: 600 }}>
              {routing.classifier_mode === "skipped"
                ? "Classifier was skipped for this turn."
                : "No per-rule classification scores recorded."}
            </p>
            <p
              style={{
                margin: "6px 0 0",
                color: "var(--text-muted)",
                fontSize: "0.82rem",
              }}
            >
              {routing.classifier_mode === "skipped"
                ? scorableEnabledCount === 0 && routingConfig?.enabled
                  ? "None of your enabled rules have natural-language classifier conditions; only fast-triggers or manual overrides apply."
                  : `Route resolved directly via ${formatRoutingSourceLabel(
                      routing.source
                    )} without running the LLM classifier.`
                : "This turn was recorded before per-rule score snapshots were enabled, or the classifier returned no scores."}
            </p>
          </div>
        )}
      </div>
    </div>
  );
};
