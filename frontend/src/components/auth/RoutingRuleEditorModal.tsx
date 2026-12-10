import React, { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { AlertTriangle, X } from "lucide-react";
import type {
  ModelProfile,
  ModelRoutingRule,
  NarrativeModeTrigger,
  RoutingScope,
} from "../../types";
import { TagChipsInput } from "../TagChipsInput";
import { DisclosureSection } from "../models/DisclosureSection";
import { ModelPicker } from "../models/ModelPicker";
import {
  resolveModelReasoningEfforts,
  resolveModelSupportedParameters,
} from "../models/modelPickerLogic";
import { NumericSliderField } from "../models/NumericSliderField";
import { ProseSamplerControl } from "../models/ProseSamplerControl";
import { ReasoningEffortControl } from "../models/ReasoningEffortControl";
import {
  CONFIDENCE_THRESHOLD_SPEC,
  DEFAULT_ACTOR_CONTEXT_SIZE,
  TEMPERATURE_SPEC,
  contextSizeSpec,
  maxTokensSpec,
} from "../models/modelLimits";
import { useProviders } from "../providers/ProvidersContext";
import { InfoTooltip } from "../shared/InfoTooltip";
import { shouldWarnMirroredClerk } from "../chat/routingHelpers";
import { cloneSamplers } from "../../utils/samplerPresets";

const NARRATIVE_MODE_OPTIONS: readonly {
  value: NarrativeModeTrigger;
  label: string;
}[] = [
  { value: "describe", label: "Narrator: Describe" },
  { value: "advance", label: "Narrator: Advance Time" },
  { value: "complication", label: "Narrator: Complication" },
  { value: "custom", label: "Narrator: Custom" },
];

export interface RoutingRuleEditorModalProps {
  rule: ModelRoutingRule;
  isNew?: boolean;
  scope: "admin" | "user";
  defaultActorProfile: ModelProfile;
  defaultClerkProfile: ModelProfile;
  clerkMirrorsActor: boolean;
  onSave: (updated: ModelRoutingRule) => void;
  onClose: () => void;
}

/** Handle routing rule modal submission while blocking React portal event bubbling. */
export function handleRoutingRuleFormSubmit(
  e: Pick<React.FormEvent, "preventDefault" | "stopPropagation">,
  opts: {
    formInvalid: boolean;
    draft: ModelRoutingRule;
    useCustomClerk: boolean;
    defaultClerkProfile: ModelProfile;
    onSave: (updated: ModelRoutingRule) => void;
  }
): void {
  e.preventDefault();
  e.stopPropagation();
  if (opts.formInvalid) return;
  const cleanedName = opts.draft.name.trim() || "Routing Rule";
  const finalRule: ModelRoutingRule = {
    ...opts.draft,
    name: cleanedName.slice(0, 60),
    condition: opts.draft.condition.trim().slice(0, 600),
    prompt_addendum: opts.draft.prompt_addendum.trim().slice(0, 600),
    clerk_profile:
      opts.draft.scope === "actor_and_clerk" && opts.useCustomClerk
        ? opts.draft.clerk_profile ?? { ...opts.defaultClerkProfile }
        : null,
  };
  opts.onSave(finalRule);
}

export const RoutingRuleEditorModal: React.FC<RoutingRuleEditorModalProps> = ({
  rule,
  isNew = false,
  scope,
  defaultActorProfile,
  defaultClerkProfile,
  clerkMirrorsActor,
  onSave,
  onClose,
}) => {
  const store = useProviders();
  const [draft, setDraft] = useState<ModelRoutingRule>(() => ({
    ...rule,
    fast_trigger_keywords: [...(rule.fast_trigger_keywords ?? [])],
    fast_trigger_narrative_modes: [...(rule.fast_trigger_narrative_modes ?? [])],
    actor_profile: {
      ...rule.actor_profile,
      samplers: cloneSamplers(rule.actor_profile.samplers),
    },
    clerk_profile: rule.clerk_profile ? { ...rule.clerk_profile } : null,
  }));

  const [useCustomClerk, setUseCustomClerk] = useState<boolean>(
    Boolean(rule.clerk_profile)
  );
  const [thresholdValid, setThresholdValid] = useState(true);
  const [tempValid, setTempValid] = useState(true);
  const [tokensValid, setTokensValid] = useState(true);
  const [contextValid, setContextValid] = useState(true);
  const [samplersValid, setSamplersValid] = useState(true);

  const actorProvider = store.byId(draft.actor_profile.provider_id ?? null);
  const isActorOllama =
    !actorProvider ||
    actorProvider.type === "ollama" ||
    actorProvider.type === "browser_ollama";
  const isActorWebGpu = actorProvider?.type === "webgpu";
  const actorProbeResult = draft.actor_profile.provider_id
    ? store.status[draft.actor_profile.provider_id]?.result
    : undefined;
  const actorProbeProtocol = actorProbeResult?.protocol;
  const actorSupportedParams = resolveModelSupportedParameters(
    actorProvider,
    actorProbeResult,
    draft.actor_profile.model
  );
  const actorSupportedEfforts = resolveModelReasoningEfforts(
    actorProvider,
    actorProbeResult,
    draft.actor_profile.model
  );
  const clerkProvider = draft.clerk_profile?.provider_id
    ? store.byId(draft.clerk_profile.provider_id)
    : undefined;
  const clerkProbeResult = draft.clerk_profile?.provider_id
    ? store.status[draft.clerk_profile.provider_id]?.result
    : undefined;
  const clerkSupportedEfforts = draft.clerk_profile
    ? resolveModelReasoningEfforts(clerkProvider, clerkProbeResult, draft.clerk_profile.model)
    : null;
  const isActorNativeOllama =
    (isActorOllama && actorProbeProtocol !== "openai_compat") || isActorWebGpu;
  const showContextSlider =
    isActorNativeOllama || draft.actor_profile.context_size != null;

  useEffect(() => {
    if (!showContextSlider) {
      setContextValid(true);
    }
  }, [showContextSlider]);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown, true);
    return () => window.removeEventListener("keydown", onKeyDown, true);
  }, [onClose]);

  const systemOnly = scope === "admin";
  const showMirroredClerkTip = shouldWarnMirroredClerk(draft, clerkMirrorsActor);
  const formInvalid =
    !thresholdValid ||
    !tempValid ||
    !tokensValid ||
    !samplersValid ||
    (showContextSlider && !contextValid);

  const advancedParts: string[] = [
    draft.scope === "actor_and_clerk"
      ? useCustomClerk
        ? "Actor + Custom Clerk"
        : "Actor + Clerk"
      : "Actor only",
  ];
  if (draft.fast_trigger_keywords.length > 0) {
    advancedParts.push(
      `${draft.fast_trigger_keywords.length} keyword${
        draft.fast_trigger_keywords.length === 1 ? "" : "s"
      }`
    );
  }
  if (draft.fast_trigger_narrative_modes.length > 0) {
    advancedParts.push(
      `${draft.fast_trigger_narrative_modes.length} mode${
        draft.fast_trigger_narrative_modes.length === 1 ? "" : "s"
      }`
    );
  }
  if (draft.prompt_addendum.trim()) {
    advancedParts.push("Addendum");
  }
  const advancedSummary = advancedParts.join(" · ");

  const toggleNarrativeMode = (mode: NarrativeModeTrigger) => {
    setDraft((prev) => {
      const exists = prev.fast_trigger_narrative_modes.includes(mode);
      return {
        ...prev,
        fast_trigger_narrative_modes: exists
          ? prev.fast_trigger_narrative_modes.filter((m) => m !== mode)
          : [...prev.fast_trigger_narrative_modes, mode],
      };
    });
  };

  const handleSubmit = (e: React.FormEvent) => {
    handleRoutingRuleFormSubmit(e, {
      formInvalid,
      draft,
      useCustomClerk,
      defaultClerkProfile,
      onSave,
    });
  };

  const modalTitle = isNew ? "Add Routing Rule" : "Edit Routing Rule";

  const modalNode = (
    <div
      className="modal-backdrop routing-rule-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label={`${isNew ? "Add" : "Edit"} routing rule ${draft.name}`}
      onClick={(e) => {
        e.stopPropagation();
        onClose();
      }}
    >
      <div
        className="modal-panel routing-rule-modal"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="modal-header">
          <h3 className="modal-title">{modalTitle}</h3>
          <button
            type="button"
            className="btn btn-icon"
            onClick={onClose}
            aria-label="Close rule editor"
          >
            <X size={16} />
          </button>
        </div>

        <form className="modal-sheet-form" onSubmit={handleSubmit}>
          <div className="modal-body routing-rule-form">
            <div className="routing-rule-top-row">
              <div className="field-group routing-rule-name-group">
                <label htmlFor="routing-rule-name">Rule Name</label>
                <input
                  id="routing-rule-name"
                  className="field-input"
                  type="text"
                  maxLength={60}
                  required
                  value={draft.name}
                  onChange={(e) =>
                    setDraft((prev) => ({ ...prev, name: e.target.value }))
                  }
                  placeholder="e.g. Mature / Intimate"
                />
              </div>

              <label className="routing-inline-toggle">
                <input
                  type="checkbox"
                  checked={draft.enabled}
                  onChange={(e) =>
                    setDraft((prev) => ({ ...prev, enabled: e.target.checked }))
                  }
                />
                <span>Enabled</span>
              </label>
            </div>

            <div className="field-group">
              <div className="routing-label-row">
                <label htmlFor="routing-rule-condition">
                  Classifier Condition
                </label>
                <InfoTooltip text="Natural-language scene description scored by the classifier. Leave blank to trigger strictly via deterministic fast-triggers or manual selection." />
              </div>
              <textarea
                id="routing-rule-condition"
                className="field-textarea"
                rows={3}
                maxLength={600}
                value={draft.condition}
                onChange={(e) =>
                  setDraft((prev) => ({ ...prev, condition: e.target.value }))
                }
                placeholder="Describe the scene tone, content, or situation that should trigger this route..."
              />
            </div>

            <div className="routing-two-col routing-threshold-cooldown-row">
              <NumericSliderField
                label="Confidence Threshold"
                value={draft.confidence_threshold}
                spec={CONFIDENCE_THRESHOLD_SPEC}
                onCommit={(nextVal) =>
                  setDraft((prev) => ({
                    ...prev,
                    confidence_threshold: nextVal,
                  }))
                }
                onValidityChange={setThresholdValid}
              />

              <div className="field-group">
                <div className="routing-label-row">
                  <label htmlFor="routing-rule-cooldown">
                    Sticky Cooldown Turns
                  </label>
                  <InfoTooltip
                    align="right"
                    text="Keeps this route active for subsequent turns unless location changes, the user releases stickiness, or a strict rule preempts. Set to 0 for stateless matching."
                  />
                </div>
                <input
                  id="routing-rule-cooldown"
                  className="field-input"
                  type="number"
                  min={0}
                  max={12}
                  value={draft.cooldown_turns}
                  onChange={(e) =>
                    setDraft((prev) => ({
                      ...prev,
                      cooldown_turns: Math.min(
                        12,
                        Math.max(0, Number(e.target.value) || 0)
                      ),
                    }))
                  }
                />
              </div>
            </div>

            <div className="routing-profile-box">
              <div className="routing-label-row">
                <div className="routing-profile-box-title">
                  Target Actor (Prose) Model
                </div>
                <InfoTooltip text="Model and generation parameters used when this rule triggers." />
              </div>
              <ModelPicker
                role={`routing-actor-${draft.id}`}
                value={{
                  providerId: draft.actor_profile.provider_id ?? null,
                  model: draft.actor_profile.model,
                }}
                onChange={(sel) =>
                  setDraft((prev) => ({
                    ...prev,
                    actor_profile: {
                      ...prev.actor_profile,
                      provider_id: sel.providerId,
                      model: sel.model,
                    },
                  }))
                }
                modelKind="chat"
                systemOnly={systemOnly}
              />

              <div className="model-card-flyout-stack">
                <NumericSliderField
                  label="Temperature"
                  value={draft.actor_profile.temperature}
                  spec={TEMPERATURE_SPEC}
                  onCommit={(nextVal) =>
                    setDraft((prev) => ({
                      ...prev,
                      actor_profile: {
                        ...prev.actor_profile,
                        temperature: nextVal,
                      },
                    }))
                  }
                  onValidityChange={setTempValid}
                />
                <NumericSliderField
                  label="Max Tokens"
                  value={draft.actor_profile.max_tokens}
                  spec={maxTokensSpec("actor")}
                  onCommit={(nextVal) =>
                    setDraft((prev) => ({
                      ...prev,
                      actor_profile: {
                        ...prev.actor_profile,
                        max_tokens: nextVal,
                      },
                    }))
                  }
                  onValidityChange={setTokensValid}
                />
                {isActorNativeOllama ? (
                  <NumericSliderField
                    label="Context size (num_ctx)"
                    unit="tokens"
                    value={
                      draft.actor_profile.context_size ??
                      defaultActorProfile.context_size ??
                      DEFAULT_ACTOR_CONTEXT_SIZE
                    }
                    spec={contextSizeSpec("actor")}
                    onCommit={(nextVal) =>
                      setDraft((prev) => ({
                        ...prev,
                        actor_profile: {
                          ...prev.actor_profile,
                          context_size: nextVal,
                        },
                      }))
                    }
                    onValidityChange={setContextValid}
                  />
                ) : (
                  <div className="routing-context-ceiling-box">
                    <label className="routing-inline-toggle">
                      <input
                        type="checkbox"
                        checked={draft.actor_profile.context_size != null}
                        onChange={(e) => {
                          const checked = e.target.checked;
                          setDraft((prev) => ({
                            ...prev,
                            actor_profile: {
                              ...prev.actor_profile,
                              context_size: checked
                                ? defaultActorProfile.context_size ??
                                  DEFAULT_ACTOR_CONTEXT_SIZE
                                : null,
                            },
                          }));
                        }}
                      />
                      <span>Custom context ceiling</span>
                      <InfoTooltip
                        align="left"
                        text="Override prompt context ceiling for this cloud rule; leave unchecked to inherit Primary / provider defaults."
                      />
                    </label>
                    {draft.actor_profile.context_size != null && (
                      <NumericSliderField
                        label="Context Ceiling"
                        unit="tokens"
                        value={draft.actor_profile.context_size}
                        spec={contextSizeSpec("actor")}
                        onCommit={(nextVal) =>
                          setDraft((prev) => ({
                            ...prev,
                            actor_profile: {
                              ...prev.actor_profile,
                              context_size: nextVal,
                            },
                          }))
                        }
                        onValidityChange={setContextValid}
                      />
                    )}
                  </div>
                )}
                <ProseSamplerControl
                  value={draft.actor_profile.samplers ?? null}
                  onChange={(nextSamplers) =>
                    setDraft((prev) => ({
                      ...prev,
                      actor_profile: {
                        ...prev.actor_profile,
                        samplers: nextSamplers,
                      },
                    }))
                  }
                  providerType={actorProvider?.type ?? null}
                  model={draft.actor_profile.model}
                  protocol={actorProbeProtocol ?? null}
                  supportedParameters={actorSupportedParams}
                  maxTokens={draft.actor_profile.max_tokens}
                  roleHint="actor"
                  onValidityChange={setSamplersValid}
                />
                <ReasoningEffortControl
                  value={draft.actor_profile.reasoning_effort ?? "auto"}
                  onChange={(nextEffort) =>
                    setDraft((prev) => ({
                      ...prev,
                      actor_profile: {
                        ...prev.actor_profile,
                        reasoning_effort: nextEffort,
                      },
                    }))
                  }
                  supportedEfforts={actorSupportedEfforts}
                  roleHint="actor"
                  maxTokens={draft.actor_profile.max_tokens}
                />
              </div>
            </div>

            <label className="routing-inline-toggle routing-strict-toggle">
              <input
                type="checkbox"
                checked={draft.strict_no_primary_fallback}
                onChange={(e) =>
                  setDraft((prev) => ({
                    ...prev,
                    strict_no_primary_fallback: e.target.checked,
                  }))
                }
              />
              <span>
                <strong>Strict</strong> — never fall back to Primary
              </span>
              <InfoTooltip text="Strict rules outrank all non-strict rules when both meet threshold, cannot be preempted by non-strict matches during cooldown, and abort the turn if their provider is offline." />
            </label>

            {showMirroredClerkTip && (
              <div className="provider-warning" role="status">
                <AlertTriangle size={13} />
                <span>
                  Clerk currently mirrors your Primary Actor. Switching{" "}
                  <strong>Pipeline Scope</strong> in Advanced to{" "}
                  <strong>Actor + Clerk</strong> prevents Phase 3 &amp; Phase 5
                  from sending sensitive content back to the Primary model.
                </span>
              </div>
            )}

            <DisclosureSection
              title="Advanced"
              summary={advancedSummary}
              defaultOpen={false}
            >
              <div className="routing-rule-advanced-body">
                <div className="field-group">
                  <div className="routing-label-row">
                    <label>Fast-Trigger Keywords</label>
                    <InfoTooltip text="Case-insensitive whole-word literal phrases; matches immediately and bypasses classifier latency." />
                  </div>
                  <TagChipsInput
                    value={draft.fast_trigger_keywords}
                    onChange={(nextTags) =>
                      setDraft((prev) => ({
                        ...prev,
                        fast_trigger_keywords: nextTags.slice(0, 20),
                      }))
                    }
                    placeholder="Type a keyword or phrase and press Enter..."
                  />
                </div>

                <div className="field-group">
                  <div className="routing-label-row">
                    <label>Fast-Trigger Narrator Modes</label>
                    <InfoTooltip text="Automatically select this route whenever a Narrator turn is sent with one of these modes." />
                  </div>
                  <div className="routing-mode-checks">
                    {NARRATIVE_MODE_OPTIONS.map((opt) => (
                      <label key={opt.value} className="routing-inline-toggle">
                        <input
                          type="checkbox"
                          checked={draft.fast_trigger_narrative_modes.includes(
                            opt.value
                          )}
                          onChange={() => toggleNarrativeMode(opt.value)}
                        />
                        <span>{opt.label}</span>
                      </label>
                    ))}
                  </div>
                </div>

                <div className="routing-profile-box">
                  <div className="field-group">
                    <div className="routing-label-row">
                      <label htmlFor="routing-rule-scope">Pipeline Scope</label>
                      <InfoTooltip text="Actor Only swaps Phase 4 prose & chapter writing; Actor + Clerk also swaps Phase 3 Cognition and Phase 5 post-turn extraction." />
                    </div>
                    <select
                      id="routing-rule-scope"
                      className="field-select"
                      value={draft.scope}
                      onChange={(e) =>
                        setDraft((prev) => ({
                          ...prev,
                          scope: e.target.value as RoutingScope,
                        }))
                      }
                    >
                      <option value="actor_only">
                        Actor Only (Phase 4 Prose + Chapters; Primary Clerk stays active)
                      </option>
                      <option value="actor_and_clerk">
                        Actor + Clerk (Also switches Phase 3 Cognition &amp; Phase 5 Clerk)
                      </option>
                    </select>
                  </div>

                  {draft.scope === "actor_and_clerk" && (
                    <div className="routing-clerk-sub">
                      <label className="routing-inline-toggle">
                        <input
                          type="checkbox"
                          checked={useCustomClerk}
                          onChange={(e) => {
                            const checked = e.target.checked;
                            setUseCustomClerk(checked);
                            if (checked && !draft.clerk_profile) {
                              setDraft((prev) => ({
                                ...prev,
                                clerk_profile: { ...defaultClerkProfile },
                              }));
                            }
                          }}
                        />
                        <span>Use a separate Clerk profile</span>
                        <InfoTooltip text="Unchecked mirrors the rule's target Actor model for Clerk/Cognition calls." />
                      </label>

                      {useCustomClerk && draft.clerk_profile && (
                        <>
                          <ModelPicker
                            role={`routing-clerk-${draft.id}`}
                            value={{
                              providerId: draft.clerk_profile.provider_id ?? null,
                              model: draft.clerk_profile.model,
                            }}
                            onChange={(sel) =>
                              setDraft((prev) => ({
                                ...prev,
                                clerk_profile: {
                                  ...(prev.clerk_profile ?? defaultClerkProfile),
                                  provider_id: sel.providerId,
                                  model: sel.model,
                                },
                              }))
                            }
                            modelKind="chat"
                            systemOnly={systemOnly}
                          />
                          <ReasoningEffortControl
                            value={draft.clerk_profile.reasoning_effort ?? "auto"}
                            onChange={(nextEffort) =>
                              setDraft((prev) => ({
                                ...prev,
                                clerk_profile: {
                                  ...(prev.clerk_profile ?? defaultClerkProfile),
                                  reasoning_effort: nextEffort,
                                },
                              }))
                            }
                            supportedEfforts={clerkSupportedEfforts}
                            roleHint="clerk"
                            maxTokens={draft.clerk_profile.max_tokens}
                          />
                        </>
                      )}
                    </div>
                  )}
                </div>

                <div className="field-group">
                  <div className="routing-label-row">
                    <label htmlFor="routing-rule-addendum">
                      Optional Zone 4 Tone / Style Addendum
                    </label>
                    <InfoTooltip text="Short directive injected into Zone 4 only while this rule is active, keeping Zone 1 system KV-cache untouched." />
                  </div>
                  <textarea
                    id="routing-rule-addendum"
                    className="field-textarea"
                    rows={2}
                    maxLength={600}
                    value={draft.prompt_addendum}
                    onChange={(e) =>
                      setDraft((prev) => ({
                        ...prev,
                        prompt_addendum: e.target.value,
                      }))
                    }
                    placeholder="Short guidance injected only while this rule is active..."
                  />
                </div>
              </div>
            </DisclosureSection>
          </div>

          <div className="modal-footer">
            <button type="button" className="btn" onClick={onClose}>
              Cancel
            </button>
            <button
              type="submit"
              className="btn btn-amber"
              disabled={formInvalid}
            >
              Save Rule
            </button>
          </div>
        </form>
      </div>
    </div>
  );

  return typeof document !== "undefined"
    ? createPortal(modalNode, document.body)
    : modalNode;
};
