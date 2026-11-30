import React, { useState } from "react";
import { AlertTriangle, X } from "lucide-react";
import type {
  ModelProfile,
  ModelRoutingRule,
  NarrativeModeTrigger,
  RoutingScope,
} from "../../types";
import { TagChipsInput } from "../TagChipsInput";
import { ModelPicker } from "../models/ModelPicker";
import { shouldWarnMirroredClerk } from "../chat/routingHelpers";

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
  scope: "admin" | "user";
  defaultActorProfile: ModelProfile;
  defaultClerkProfile: ModelProfile;
  clerkMirrorsActor: boolean;
  onSave: (updated: ModelRoutingRule) => void;
  onClose: () => void;
}

export const RoutingRuleEditorModal: React.FC<RoutingRuleEditorModalProps> = ({
  rule,
  scope,
  defaultActorProfile,
  defaultClerkProfile,
  clerkMirrorsActor,
  onSave,
  onClose,
}) => {
  const [draft, setDraft] = useState<ModelRoutingRule>(() => ({
    ...rule,
    fast_trigger_keywords: [...(rule.fast_trigger_keywords ?? [])],
    fast_trigger_narrative_modes: [...(rule.fast_trigger_narrative_modes ?? [])],
    actor_profile: { ...rule.actor_profile },
    clerk_profile: rule.clerk_profile ? { ...rule.clerk_profile } : null,
  }));

  const [useCustomClerk, setUseCustomClerk] = useState<boolean>(
    Boolean(rule.clerk_profile)
  );

  const systemOnly = scope === "admin";
  const showMirroredClerkTip = shouldWarnMirroredClerk(draft, clerkMirrorsActor);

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
    e.preventDefault();
    const cleanedName = draft.name.trim() || "Routing Rule";
    const finalRule: ModelRoutingRule = {
      ...draft,
      name: cleanedName.slice(0, 60),
      condition: draft.condition.trim().slice(0, 600),
      prompt_addendum: draft.prompt_addendum.trim().slice(0, 600),
      clerk_profile:
        draft.scope === "actor_and_clerk" && useCustomClerk
          ? draft.clerk_profile ?? { ...defaultClerkProfile }
          : null,
    };
    onSave(finalRule);
  };

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label={`Edit routing rule ${draft.name}`}
      onClick={onClose}
    >
      <div
        className="modal routing-rule-modal"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="modal-header">
          <h3 className="modal-title">Edit Routing Rule</h3>
          <button
            type="button"
            className="btn btn-icon"
            onClick={onClose}
            aria-label="Close rule editor"
          >
            <X size={16} />
          </button>
        </div>

        <form className="modal-body routing-rule-form" onSubmit={handleSubmit}>
          <div className="routing-rule-top-row">
            <div className="field-group" style={{ flex: 1 }}>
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
            <label htmlFor="routing-rule-condition">
              Classifier Condition (natural language)
            </label>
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
            <div className="form-hint">
              Leave blank to trigger strictly via deterministic fast-triggers or
              manual selection.
            </div>
          </div>

          <div className="routing-two-col">
            <div className="field-group">
              <label htmlFor="routing-rule-threshold">
                Confidence Threshold ({Math.round(draft.confidence_threshold * 100)}%)
              </label>
              <input
                id="routing-rule-threshold"
                type="range"
                min={0.1}
                max={1.0}
                step={0.05}
                value={draft.confidence_threshold}
                onChange={(e) =>
                  setDraft((prev) => ({
                    ...prev,
                    confidence_threshold: Number(e.target.value),
                  }))
                }
              />
            </div>

            <div className="field-group">
              <label htmlFor="routing-rule-cooldown">
                Sticky Cooldown Turns (0 = stateless)
              </label>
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

          <div className="field-group">
            <label>Fast-Trigger Keywords (optional literal phrases)</label>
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
            <div className="form-hint">
              Case-insensitive whole-word literal matching; bypasses classifier latency
              when matched.
            </div>
          </div>

          <div className="field-group">
            <label>Fast-Trigger Narrator Modes (optional)</label>
            <div className="routing-mode-checks">
              {NARRATIVE_MODE_OPTIONS.map((opt) => (
                <label key={opt.value} className="routing-inline-toggle">
                  <input
                    type="checkbox"
                    checked={draft.fast_trigger_narrative_modes.includes(opt.value)}
                    onChange={() => toggleNarrativeMode(opt.value)}
                  />
                  <span>{opt.label}</span>
                </label>
              ))}
            </div>
          </div>

          <div className="routing-profile-box">
            <div className="routing-profile-box-title">
              Target Actor (Prose) Model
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
            <div className="routing-three-col">
              <div className="field-group">
                <label htmlFor="routing-actor-temp">Temperature</label>
                <input
                  id="routing-actor-temp"
                  className="field-input"
                  type="number"
                  min={0}
                  max={2}
                  step={0.05}
                  value={draft.actor_profile.temperature}
                  onChange={(e) =>
                    setDraft((prev) => ({
                      ...prev,
                      actor_profile: {
                        ...prev.actor_profile,
                        temperature: Math.min(2, Math.max(0, Number(e.target.value) || 0)),
                      },
                    }))
                  }
                />
              </div>
              <div className="field-group">
                <label htmlFor="routing-actor-tokens">Max Tokens</label>
                <input
                  id="routing-actor-tokens"
                  className="field-input"
                  type="number"
                  min={64}
                  max={8192}
                  value={draft.actor_profile.max_tokens}
                  onChange={(e) =>
                    setDraft((prev) => ({
                      ...prev,
                      actor_profile: {
                        ...prev.actor_profile,
                        max_tokens: Math.min(
                          8192,
                          Math.max(64, Number(e.target.value) || 1024)
                        ),
                      },
                    }))
                  }
                />
              </div>
              <div className="field-group">
                <label htmlFor="routing-actor-ctx">Context Size (optional)</label>
                <input
                  id="routing-actor-ctx"
                  className="field-input"
                  type="number"
                  min={4096}
                  max={262144}
                  step={1024}
                  placeholder={String(defaultActorProfile.context_size ?? 12288)}
                  value={draft.actor_profile.context_size ?? ""}
                  onChange={(e) => {
                    const raw = e.target.value.trim();
                    setDraft((prev) => ({
                      ...prev,
                      actor_profile: {
                        ...prev.actor_profile,
                        context_size: raw
                          ? Math.min(262144, Math.max(4096, Number(raw) || 12288))
                          : null,
                      },
                    }));
                  }}
                />
              </div>
            </div>
          </div>

          <div className="routing-profile-box">
            <div className="field-group">
              <label htmlFor="routing-rule-scope">Pipeline Scope</label>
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

            {showMirroredClerkTip && (
              <div className="provider-warning" role="status">
                <AlertTriangle size={13} />
                <span>
                  Clerk currently mirrors your Primary Actor. Switching to{" "}
                  <strong>Actor + Clerk</strong> prevents Phase 3 &amp; Phase 5 from
                  sending sensitive content back to the Primary model.
                </span>
              </div>
            )}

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
                  <span>Use a separate Clerk profile (otherwise mirrors target Actor)</span>
                </label>

                {useCustomClerk && draft.clerk_profile && (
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
                )}
              </div>
            )}
          </div>

          <div className="field-group">
            <label htmlFor="routing-rule-addendum">
              Optional Zone 4 Tone / Style Addendum
            </label>
            <textarea
              id="routing-rule-addendum"
              className="field-textarea"
              rows={2}
              maxLength={600}
              value={draft.prompt_addendum}
              onChange={(e) =>
                setDraft((prev) => ({ ...prev, prompt_addendum: e.target.value }))
              }
              placeholder="Short guidance injected only while this rule is active (keeps Zone 1 KV-cache untouched)..."
            />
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
              <strong>Strict (never fall back to Primary):</strong> Abort turn if this
              rule&apos;s model/provider is offline or unavailable.
            </span>
          </label>

          <div className="modal-footer">
            <button type="button" className="btn" onClick={onClose}>
              Cancel
            </button>
            <button type="submit" className="btn btn-amber">
              Save Rule
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
