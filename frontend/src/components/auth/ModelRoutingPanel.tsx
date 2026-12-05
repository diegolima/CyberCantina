import React, { useState } from "react";
import {
  ArrowDown,
  ArrowUp,
  Edit3,
  FlaskConical,
  GitBranch,
  Plus,
  RotateCcw,
  ShieldAlert,
  Sparkles,
  Trash2,
} from "lucide-react";
import { api } from "../../api";
import type {
  ModelProfile,
  ModelRoutingConfig,
  ModelRoutingRule,
  NarrativeModeTrigger,
  RoutingTestResponse,
} from "../../types";
import { MAX_ROUTING_RULES, STARTER_ROUTING_TEMPLATES } from "../../types";
import {
  applyRoutingRuleSave,
  createBlankRoutingRule,
  formatRoutingSourceLabel,
  instantiateRuleFromTemplate,
  reorderRoutingRules,
} from "../chat/routingHelpers";
import { ModelPicker } from "../models/ModelPicker";
import { InfoTooltip } from "../shared/InfoTooltip";
import { RoutingRuleEditorModal } from "./RoutingRuleEditorModal";

export interface ModelRoutingPanelProps {
  config: ModelRoutingConfig;
  onChange: (next: ModelRoutingConfig) => void;
  scope: "admin" | "user";
  defaultActorProfile: ModelProfile;
  defaultClerkProfile: ModelProfile;
  clerkMirrorsActor: boolean;
  isLocked?: boolean;
  onReset?: () => void;
}

export const ModelRoutingPanel: React.FC<ModelRoutingPanelProps> = ({
  config,
  onChange,
  scope,
  defaultActorProfile,
  defaultClerkProfile,
  clerkMirrorsActor,
  isLocked = false,
  onReset,
}) => {
  const [editorState, setEditorState] = useState<{
    mode: "create" | "edit";
    rule: ModelRoutingRule;
  } | null>(null);
  const [templateMenuOpen, setTemplateMenuOpen] = useState(false);

  const [testOpen, setTestOpen] = useState(false);
  const [testMessage, setTestMessage] = useState("");
  const [testExcerpt, setTestExcerpt] = useState("");
  const [testMode, setTestMode] = useState<"standard" | NarrativeModeTrigger>(
    "standard"
  );
  const [testing, setTesting] = useState(false);
  const [testError, setTestError] = useState<string | null>(null);
  const [testResult, setTestResult] = useState<RoutingTestResponse | null>(null);

  const canAddMore = config.rules.length < MAX_ROUTING_RULES && !isLocked;

  const handleToggleEnabled = (enabled: boolean) => {
    if (isLocked) return;
    if (!enabled) {
      setTemplateMenuOpen(false);
    }
    onChange({ ...config, enabled });
  };

  const handleToggleDedicatedClassifier = (useDedicated: boolean) => {
    if (isLocked) return;
    onChange({
      ...config,
      classifier_profile: useDedicated
        ? config.classifier_profile ?? {
            ...defaultClerkProfile,
            temperature: 0.1,
            max_tokens: 512,
          }
        : null,
    });
  };

  const handleAddBlankRule = () => {
    if (!canAddMore) return;
    const rule = createBlankRoutingRule(defaultActorProfile);
    setEditorState({ mode: "create", rule });
    setTemplateMenuOpen(false);
  };

  const handleAddTemplate = (templateKey: string) => {
    if (!canAddMore) return;
    const tpl = STARTER_ROUTING_TEMPLATES.find(
      (t) => t.template_key === templateKey
    );
    if (!tpl) return;
    const rule = instantiateRuleFromTemplate(tpl, defaultActorProfile);
    setEditorState({ mode: "create", rule });
    setTemplateMenuOpen(false);
  };

  const handleSaveRule = (updated: ModelRoutingRule) => {
    const mode = editorState?.mode ?? "edit";
    onChange({
      ...config,
      rules: applyRoutingRuleSave(config.rules, mode, updated, MAX_ROUTING_RULES),
    });
    setEditorState(null);
  };

  const handleDeleteRule = (ruleId: string) => {
    if (isLocked) return;
    onChange({
      ...config,
      fallback_rule_id:
        config.fallback_rule_id === ruleId ? null : config.fallback_rule_id,
      rules: config.rules.filter((r) => r.id !== ruleId),
    });
  };

  const handleToggleRuleEnabled = (ruleId: string, enabled: boolean) => {
    if (isLocked) return;
    onChange({
      ...config,
      rules: config.rules.map((r) =>
        r.id === ruleId ? { ...r, enabled } : r
      ),
    });
  };

  const handleMoveRule = (index: number, direction: "up" | "down") => {
    if (isLocked) return;
    onChange({
      ...config,
      rules: reorderRoutingRules(config.rules, index, direction),
    });
  };

  const handleRunTest = async () => {
    const trimmed = testMessage.trim();
    if (!trimmed || testing) return;
    setTesting(true);
    setTestError(null);
    try {
      const res = await api.testModelRouting({
        user_message: trimmed,
        recent_turns_excerpt: testExcerpt.trim(),
        narrative_mode: testMode,
        draft_config: isLocked ? null : config,
      });
      setTestResult(res);
    } catch (err) {
      setTestError(
        err instanceof Error ? err.message : "Failed to run routing test."
      );
    } finally {
      setTesting(false);
    }
  };

  return (
    <div className="model-role-card routing-panel">
      <div className="routing-panel-header">
        <div className="model-role-title routing-panel-title">
          <GitBranch size={15} />
          <span>Situational Model Routing</span>
          <InfoTooltip
            align="left"
            placement="bottom"
            text="Automatically route matching turns and chapters to specialized models without manual switching or Zone 1 jailbreak prompt bloat."
          />
          {!config.enabled && config.rules.length > 0 && (
            <span className="routing-badge routing-badge--muted">
              {config.rules.length}{" "}
              {config.rules.length === 1 ? "rule" : "rules"} saved
            </span>
          )}
        </div>
        <div className="routing-panel-header-actions">
          {onReset && !isLocked && (
            <button
              type="button"
              className="btn btn-sm routing-reset-btn"
              title="Reset routing settings to system defaults"
              aria-label="Reset routing settings to system defaults"
              onClick={onReset}
            >
              <RotateCcw size={13} />
              <span>Reset Routing</span>
            </button>
          )}
          <label className="routing-inline-toggle">
            <input
              type="checkbox"
              checked={config.enabled}
              disabled={isLocked}
              onChange={(e) => handleToggleEnabled(e.target.checked)}
            />
            <span>{config.enabled ? "Enabled" : "Disabled"}</span>
          </label>
        </div>
      </div>

      {config.enabled && (
        <>
          {/* Classifier & Safety Fallback Row */}
      <div className="routing-global-controls">
        <div className="routing-control-box">
          <div className="routing-control-label">Classifier Execution</div>
          <label className="routing-inline-toggle">
            <input
              type="checkbox"
              checked={Boolean(config.classifier_profile)}
              disabled={isLocked}
              onChange={(e) => handleToggleDedicatedClassifier(e.target.checked)}
            />
            <span>Use dedicated Classifier model</span>
            <InfoTooltip
              align="left"
              text="When unchecked, piggybacks on Phase 1 Clerk with zero extra LLM calls."
            />
          </label>
          {config.classifier_profile && (
            <div style={{ marginTop: 8 }}>
              <ModelPicker
                role="routing-classifier"
                value={{
                  providerId: config.classifier_profile.provider_id ?? null,
                  model: config.classifier_profile.model,
                }}
                onChange={(sel) =>
                  onChange({
                    ...config,
                    classifier_profile: {
                      ...(config.classifier_profile ?? defaultClerkProfile),
                      provider_id: sel.providerId,
                      model: sel.model,
                    },
                  })
                }
                modelKind="chat"
                systemOnly={scope === "admin"}
                disabled={isLocked}
              />
            </div>
          )}
        </div>

        <div className="routing-control-box">
          <div className="routing-label-row">
            <label
              htmlFor={`routing-fallback-select-${scope}`}
              className="routing-control-label"
            >
              Reactive Hard-Block Fallback Rule
            </label>
            <InfoTooltip
              align="right"
              text="Retries once automatically if a provider returns an explicit safety or content-filter block before prose begins streaming."
            />
          </div>
          <select
            id={`routing-fallback-select-${scope}`}
            className="field-select"
            disabled={isLocked}
            value={config.fallback_rule_id ?? ""}
            onChange={(e) =>
              onChange({
                ...config,
                fallback_rule_id: e.target.value || null,
              })
            }
          >
            <option value="">None (no automatic safety retry)</option>
            {config.rules.map((r) => (
              <option key={r.id} value={r.id} disabled={!r.enabled}>
                {r.name} ({r.actor_profile.model || "unset"})
                {!r.enabled ? " [disabled]" : ""}
              </option>
            ))}
          </select>
        </div>
      </div>

      {/* Priority Rule List */}
      <div className="routing-rules-section">
        <div className="routing-rules-toolbar">
          <span className="routing-rules-count routing-label-row">
            <span>
              Routing Rules ({config.rules.length}/{MAX_ROUTING_RULES}) — strict
              tier first, then highest confidence
            </span>
            <InfoTooltip text="Matched rules in the Strict tier always outrank non-strict rules. Within each tier, the highest-confidence match wins, and list order (#1, #2...) breaks exact ties and fast-trigger ties." />
          </span>
          {!isLocked && (
            <div className="routing-add-actions">
              <div className="routing-template-anchor">
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={!canAddMore}
                  onClick={() => setTemplateMenuOpen((o) => !o)}
                >
                  <Sparkles size={12} />
                  <span>Add Starter Template</span>
                </button>
                {templateMenuOpen && (
                  <div
                    className="ui-popover routing-template-menu"
                    role="menu"
                  >
                    {STARTER_ROUTING_TEMPLATES.map((tpl) => (
                      <button
                        key={tpl.template_key}
                        type="button"
                        role="menuitem"
                        className="routing-template-item"
                        onClick={() => handleAddTemplate(tpl.template_key)}
                      >
                        <strong>{tpl.name}</strong>
                        <span>{tpl.description}</span>
                      </button>
                    ))}
                  </div>
                )}
              </div>
              <button
                type="button"
                className="btn btn-sm btn-amber"
                disabled={!canAddMore}
                onClick={handleAddBlankRule}
              >
                <Plus size={12} />
                <span>Custom Rule</span>
              </button>
            </div>
          )}
        </div>

        {config.rules.length === 0 ? (
          <div className="routing-empty-state">
            No routing rules configured yet. Add a curated starter template or
            create a custom rule.
          </div>
        ) : (
          <div className="routing-rule-list">
            {config.rules.map((rule, idx) => (
              <div
                key={rule.id}
                className={`routing-rule-card${
                  rule.enabled ? "" : " routing-rule-card--disabled"
                }`}
              >
                <div className="routing-rule-card-main">
                  <div className="routing-rule-card-title-row">
                    <span className="routing-rule-priority">#{idx + 1}</span>
                    <input
                      type="checkbox"
                      checked={rule.enabled}
                      disabled={isLocked}
                      aria-label={`Enable rule ${rule.name}`}
                      onChange={(e) =>
                        handleToggleRuleEnabled(rule.id, e.target.checked)
                      }
                    />
                    <strong className="routing-rule-name">{rule.name}</strong>
                    <span className="routing-badge">
                      {rule.actor_profile.model || "No model"}
                    </span>
                    <span className="routing-badge routing-badge--muted">
                      {rule.scope === "actor_and_clerk"
                        ? "Actor + Clerk"
                        : "Actor only"}
                    </span>
                    <span className="routing-badge routing-badge--muted">
                      {Math.round(rule.confidence_threshold * 100)}% · cooldown{" "}
                      {rule.cooldown_turns}
                    </span>
                    {rule.strict_no_primary_fallback && (
                      <span
                        className="routing-badge routing-badge--strict"
                        title="Strict: outranks non-strict rules, resists non-strict cooldown preemption, and never falls back to Primary"
                      >
                        <ShieldAlert size={10} />
                        Strict
                      </span>
                    )}
                  </div>
                  {rule.condition && (
                    <div className="routing-rule-condition">{rule.condition}</div>
                  )}
                  {rule.fast_trigger_keywords.length > 0 && (
                    <div className="routing-rule-keywords">
                      Keywords: {rule.fast_trigger_keywords.join(", ")}
                    </div>
                  )}
                </div>

                {!isLocked && (
                  <div className="routing-rule-actions">
                    <button
                      type="button"
                      className="btn btn-icon"
                      disabled={idx === 0}
                      title="Move rule up (higher priority)"
                      aria-label={`Move ${rule.name} up`}
                      onClick={() => handleMoveRule(idx, "up")}
                    >
                      <ArrowUp size={13} />
                    </button>
                    <button
                      type="button"
                      className="btn btn-icon"
                      disabled={idx === config.rules.length - 1}
                      title="Move rule down (lower priority)"
                      aria-label={`Move ${rule.name} down`}
                      onClick={() => handleMoveRule(idx, "down")}
                    >
                      <ArrowDown size={13} />
                    </button>
                    <button
                      type="button"
                      className="btn btn-icon"
                      title="Edit rule"
                      aria-label={`Edit ${rule.name}`}
                      onClick={() => setEditorState({ mode: "edit", rule })}
                    >
                      <Edit3 size={13} />
                    </button>
                    <button
                      type="button"
                      className="btn btn-icon btn-danger-subtle"
                      title="Delete rule"
                      aria-label={`Delete ${rule.name}`}
                      onClick={() => handleDeleteRule(rule.id)}
                    >
                      <Trash2 size={13} />
                    </button>
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Live Calibration Sandbox */}
      <div className="routing-sandbox">
        <button
          type="button"
          className="btn btn-sm"
          onClick={() => setTestOpen((o) => !o)}
        >
          <FlaskConical size={13} />
          <span>{testOpen ? "Hide Test Rules Sandbox" : "Test Rules Sandbox"}</span>
        </button>

        {testOpen && (
          <div className="routing-sandbox-body">
            <div className="field-group">
              <label htmlFor={`routing-test-msg-${scope}`}>
                Sample Player / Scene Message
              </label>
              <textarea
                id={`routing-test-msg-${scope}`}
                className="field-textarea"
                rows={2}
                value={testMessage}
                onChange={(e) => setTestMessage(e.target.value)}
                placeholder="Paste a sample player message to test which rule triggers..."
              />
            </div>

            <div className="routing-two-col">
              <div className="field-group">
                <label htmlFor={`routing-test-excerpt-${scope}`}>
                  Optional Recent Turns Context
                </label>
                <input
                  id={`routing-test-excerpt-${scope}`}
                  className="field-input"
                  type="text"
                  value={testExcerpt}
                  onChange={(e) => setTestExcerpt(e.target.value)}
                  placeholder="Optional prior turn summary..."
                />
              </div>

              <div className="field-group">
                <label htmlFor={`routing-test-mode-${scope}`}>
                  Turn Mode
                </label>
                <select
                  id={`routing-test-mode-${scope}`}
                  className="field-select"
                  value={testMode}
                  onChange={(e) =>
                    setTestMode(
                      e.target.value as "standard" | NarrativeModeTrigger
                    )
                  }
                >
                  <option value="standard">Standard RP Turn</option>
                  <option value="describe">Narrator: Describe</option>
                  <option value="advance">Narrator: Advance Time</option>
                  <option value="complication">Narrator: Complication</option>
                  <option value="custom">Narrator: Custom</option>
                </select>
              </div>
            </div>

            <div className="routing-sandbox-actions">
              <button
                type="button"
                className="btn btn-sm btn-amber"
                disabled={testing || !testMessage.trim()}
                onClick={() => void handleRunTest()}
              >
                {testing ? "Classifying..." : "Run Dry-Run Test"}
              </button>
              {testError && <span className="routing-test-error">{testError}</span>}
            </div>

            {testResult && (
              <div className="routing-test-results">
                <div className="routing-test-summary">
                  <strong>
                    Winner:{" "}
                    {testResult.winning_rule_name
                      ? testResult.winning_rule_name
                      : "Primary (no rule matched)"}
                  </strong>
                  <span>
                    {formatRoutingSourceLabel(testResult.source)} ·{" "}
                    {testResult.classifier_model} · {testResult.latency_ms}ms
                  </span>
                </div>
                {testResult.warning && (
                  <div className="routing-test-warning">{testResult.warning}</div>
                )}
                {testResult.scores.length > 0 && (
                  <div className="routing-score-list">
                    {testResult.scores.map((sc) => {
                      const rule = config.rules.find((r) => r.id === sc.rule_id);
                      const threshold = rule?.confidence_threshold ?? 0.7;
                      const passed = sc.confidence >= threshold;
                      return (
                        <div key={sc.rule_id} className="routing-score-row">
                          <div className="routing-score-meta">
                            <span>{rule?.name ?? sc.rule_id}</span>
                            <span
                              className={
                                passed
                                  ? "routing-score-val routing-score-val--pass"
                                  : "routing-score-val"
                              }
                            >
                              {Math.round(sc.confidence * 100)}% (min{" "}
                              {Math.round(threshold * 100)}%)
                            </span>
                          </div>
                          <div className="routing-score-bar-track">
                            <div
                              className={`routing-score-bar-fill${
                                passed ? " routing-score-bar-fill--pass" : ""
                              }`}
                              style={{
                                width: `${Math.min(100, Math.max(0, sc.confidence * 100))}%`,
                              }}
                            />
                          </div>
                          {sc.reason && (
                            <div className="routing-score-reason">{sc.reason}</div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </div>
        </>
      )}

      {editorState && (
        <RoutingRuleEditorModal
          key={editorState.rule.id}
          rule={editorState.rule}
          isNew={editorState.mode === "create"}
          scope={scope}
          defaultActorProfile={defaultActorProfile}
          defaultClerkProfile={defaultClerkProfile}
          clerkMirrorsActor={clerkMirrorsActor}
          onSave={handleSaveRule}
          onClose={() => setEditorState(null)}
        />
      )}
    </div>
  );
};
