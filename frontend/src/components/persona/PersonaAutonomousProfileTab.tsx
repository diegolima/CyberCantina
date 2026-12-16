import React, { useState } from "react";
import {
  ChevronDown,
  ChevronRight,
  Cpu,
  HeartPulse,
  Loader2,
  Sparkles,
  Trash2,
} from "lucide-react";
import {
  BASELINE_MOOD_PRESETS,
  TEMPERAMENT_ARCHETYPE_OPTIONS,
  getTemperamentPresetMeta,
  hasMinimumAutonomousProfile,
  type BaselinePsyche,
  type PersonaAutonomousProfile,
  type TemperamentArchetype,
} from "../../types";
import { TagChipsInput } from "../TagChipsInput";
import { ClickToEditField } from "../shared/ClickToEditField";
import { createDefaultAutonomousProfile } from "./personaEditorHelpers";

export interface PersonaAutonomousProfileTabProps {
  isActive: boolean;
  readOnly: boolean;
  profile: PersonaAutonomousProfile | null;
  onChange: (next: PersonaAutonomousProfile | null) => void;
  onDraftWithAi: (directorNote?: string) => Promise<void>;
  isDraftingAi: boolean;
  draftError: string | null;
  canDraftWithAi: boolean;
}

export const PersonaAutonomousProfileTab: React.FC<
  PersonaAutonomousProfileTabProps
> = ({
  isActive,
  readOnly,
  profile,
  onChange,
  onDraftWithAi,
  isDraftingAi,
  draftError,
  canDraftWithAi,
}) => {
  const [directorNote, setDirectorNote] = useState("");
  const [showAdvancedCare, setShowAdvancedCare] = useState(false);
  const [customMoodOverride, setCustomMoodOverride] = useState(false);

  const isMinimumReady = hasMinimumAutonomousProfile(profile);
  const psyche = profile?.baseline_psyche;

  const matchedPreset = psyche
    ? BASELINE_MOOD_PRESETS.find(
        (p) =>
          p.label.toLowerCase() === (psyche.mood_label || "").toLowerCase() &&
          Math.abs(p.valence - psyche.valence) < 0.05 &&
          Math.abs(p.arousal - psyche.arousal) < 0.05
      )
    : undefined;
  const isCustomMood =
    Boolean(psyche) &&
    (customMoodOverride ||
      (!matchedPreset && Boolean(psyche?.mood_label?.trim())));

  const updateProfile = (patch: Partial<PersonaAutonomousProfile>) => {
    if (readOnly || !profile) return;
    onChange({ ...profile, ...patch });
  };

  const updatePsyche = (patch: Partial<BaselinePsyche>) => {
    if (readOnly || !profile) return;
    onChange({
      ...profile,
      baseline_psyche: { ...profile.baseline_psyche, ...patch },
    });
  };

  const handleMoodPresetChange = (presetId: string) => {
    if (presetId === "custom") {
      setCustomMoodOverride(true);
      return;
    }
    const preset = BASELINE_MOOD_PRESETS.find((p) => p.id === presetId);
    if (!preset) return;
    setCustomMoodOverride(false);
    updatePsyche({
      mood_label: preset.label,
      valence: preset.valence,
      arousal: preset.arousal,
    });
  };

  const activeArchetypeMeta = getTemperamentPresetMeta(
    psyche?.temperament?.archetype
  );
  const wv = psyche?.initial_worldview ?? activeArchetypeMeta.worldview;

  return (
    <div
      style={{
        display: isActive ? "flex" : "none",
        flexDirection: "column",
        gap: 14,
      }}
    >
      <div
        style={{
          background: "rgba(168, 85, 247, 0.07)",
          border: "1px solid rgba(168, 85, 247, 0.28)",
          borderRadius: 8,
          padding: "10px 12px",
          display: "flex",
          flexDirection: "column",
          gap: 8,
        }}
      >
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 8,
            flexWrap: "wrap",
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <Cpu size={15} color="var(--accent-violet, #a855f7)" />
            <strong style={{ fontSize: "0.84rem" }}>
              Optional Autonomous AI Profile
            </strong>
          </div>
          <span
            className="badge"
            style={{
              fontSize: "0.7rem",
              background: isMinimumReady
                ? "rgba(16, 185, 129, 0.14)"
                : profile
                  ? "rgba(245, 158, 11, 0.14)"
                  : "rgba(255, 255, 255, 0.06)",
              color: isMinimumReady
                ? "var(--accent-emerald)"
                : profile
                  ? "var(--accent-amber)"
                  : "var(--text-muted)",
              border: isMinimumReady
                ? "1px solid rgba(16, 185, 129, 0.35)"
                : profile
                  ? "1px solid rgba(245, 158, 11, 0.35)"
                  : "1px solid var(--border-subtle)",
            }}
          >
            {isMinimumReady
              ? "Ready for Viewpoint Switching"
              : profile
                ? "Incomplete (Needs Demeanor + Style)"
                : "Not Configured (Optional)"}
          </span>
        </div>

        <p
          style={{
            margin: 0,
            fontSize: "0.78rem",
            color: "var(--text-secondary)",
            lineHeight: 1.45,
          }}
        >
          Optional until you switch viewpoint away from this Persona in a
          campaign. Requires Core Demeanor, at least one Communication Style
          cue, and a CARE Baseline Psyche.
        </p>

        {!readOnly && (
          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: 8,
              flexWrap: "wrap",
            }}
          >
            <input
              type="text"
              className="field-input"
              style={{ flex: 1, minWidth: 200, fontSize: "0.78rem" }}
              placeholder="Optional guidance for AI draft (e.g. 'guarded fixer, dry humor')..."
              value={directorNote}
              disabled={isDraftingAi}
              onChange={(e) => setDirectorNote(e.target.value)}
            />
            <button
              type="button"
              className="btn btn-sm"
              disabled={isDraftingAi || !canDraftWithAi}
              onClick={() => void onDraftWithAi(directorNote.trim() || undefined)}
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 5,
                color: "var(--accent-amber)",
                borderColor: "rgba(245, 158, 11, 0.45)",
              }}
              title="Generate or refine Autonomous Profile from Persona Bio & Secrets"
            >
              {isDraftingAi ? (
                <>
                  <Loader2 size={13} className="spin" />
                  <span>Drafting...</span>
                </>
              ) : (
                <>
                  <Sparkles size={13} />
                  <span>
                    {profile ? "Regenerate with AI" : "AI Draft from Bio"}
                  </span>
                </>
              )}
            </button>
            {profile ? (
              <button
                type="button"
                className="btn btn-sm"
                disabled={isDraftingAi}
                onClick={() => onChange(null)}
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 4,
                  color: "var(--accent-rose)",
                }}
              >
                <Trash2 size={12} />
                <span>Clear Profile</span>
              </button>
            ) : (
              <button
                type="button"
                className="btn btn-sm"
                disabled={isDraftingAi}
                onClick={() => onChange(createDefaultAutonomousProfile())}
              >
                Set Up Manually
              </button>
            )}
          </div>
        )}

        {draftError && (
          <div style={{ fontSize: "0.76rem", color: "var(--accent-rose)" }}>
            {draftError}
          </div>
        )}
      </div>

      {!profile ? (
        <div className="ui-empty-state ui-empty-state--compact ui-empty-state--dashed">
          {readOnly
            ? "No autonomous profile configured on this default persona."
            : "No autonomous profile configured yet. Keep it blank for pure player control, or draft one with AI above."}
        </div>
      ) : (
        <>
          <ClickToEditField
            label="Core Demeanor & Behavioral Habits (Required for Autonomy)"
            readOnlyLabel="Core Demeanor"
            value={profile.core_persona}
            readOnly={readOnly}
            multiline
            rows={3}
            placeholder="How this persona acts, deflects, and carries themselves when AI-controlled..."
            onChange={(val) => updateProfile({ core_persona: val })}
          />

          <div className="field-group">
            <label>
              {readOnly
                ? "Communication Style"
                : "Communication Style & Dialogue Mannerisms (Required — Type & Press Enter)"}
            </label>
            {readOnly ? (
              <div
                className="editable-field-box read-only"
                style={{ cursor: "default" }}
              >
                {(profile.communication_style ?? []).join(", ") || "—"}
              </div>
            ) : (
              <TagChipsInput
                value={profile.communication_style ?? []}
                onChange={(next) => updateProfile({ communication_style: next })}
                placeholder="e.g. clipped sentences, dry understatement, deflects personal questions..."
                accentVariant="cyan"
              />
            )}
          </div>

          <div className="field-group">
            <label>Personality Traits (Optional)</label>
            {readOnly ? (
              <div
                className="editable-field-box read-only"
                style={{ cursor: "default" }}
              >
                {(profile.personality_traits ?? []).join(", ") || "—"}
              </div>
            ) : (
              <TagChipsInput
                value={profile.personality_traits ?? []}
                onChange={(next) => updateProfile({ personality_traits: next })}
                placeholder="e.g. hyper-observant, pragmatic, fiercely loyal..."
                accentVariant="violet"
              />
            )}
          </div>

          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
            <div className="field-group">
              <label>Moral Code &amp; Boundaries (Optional)</label>
              {readOnly ? (
                <div
                  className="editable-field-box read-only"
                  style={{ cursor: "default" }}
                >
                  {(profile.moral_code ?? []).join(", ") || "—"}
                </div>
              ) : (
                <TagChipsInput
                  value={profile.moral_code ?? []}
                  onChange={(next) => updateProfile({ moral_code: next })}
                  placeholder="e.g. honors debts, refuses collateral harm..."
                  accentVariant="amber"
                />
              )}
            </div>

            <div className="field-group">
              <label>Quirks &amp; Flaws (Optional)</label>
              {readOnly ? (
                <div
                  className="editable-field-box read-only"
                  style={{ cursor: "default" }}
                >
                  {(profile.quirks_flaws ?? []).join(", ") || "—"}
                </div>
              ) : (
                <TagChipsInput
                  value={profile.quirks_flaws ?? []}
                  onChange={(next) => updateProfile({ quirks_flaws: next })}
                  placeholder="e.g. checks exits twice, overthinks motives..."
                  accentVariant="amber"
                />
              )}
            </div>
          </div>

          {psyche && (
            <div
              style={{
                background: "var(--bg-card)",
                border: "1px solid var(--border-subtle)",
                borderRadius: 8,
                padding: 12,
                display: "flex",
                flexDirection: "column",
                gap: 10,
              }}
            >
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: 6,
                  fontSize: "0.82rem",
                  fontWeight: 600,
                  color: "#ec4899",
                }}
              >
                <HeartPulse size={15} /> CARE Baseline Psyche
              </div>

              <div
                style={{
                  display: "grid",
                  gridTemplateColumns:
                    isCustomMood && !readOnly ? "1fr 1fr 1fr" : "1fr 1fr",
                  gap: 10,
                }}
              >
                <div className="field-group">
                  <label>Starting Mood</label>
                  {readOnly ? (
                    <div
                      className="editable-field-box read-only"
                      style={{ cursor: "default" }}
                    >
                      {psyche.mood_label}
                    </div>
                  ) : (
                    <select
                      className="field-select"
                      value={isCustomMood ? "custom" : matchedPreset?.id ?? "custom"}
                      onChange={(e) => handleMoodPresetChange(e.target.value)}
                    >
                      {BASELINE_MOOD_PRESETS.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.label}
                        </option>
                      ))}
                      <option value="custom">Custom Mood...</option>
                    </select>
                  )}
                </div>

                {isCustomMood && !readOnly && (
                  <>
                    <div className="field-group">
                      <label>Valence (-1 to +1)</label>
                      <input
                        type="number"
                        step="0.1"
                        min="-1"
                        max="1"
                        className="field-input"
                        value={psyche.valence}
                        onChange={(e) =>
                          updatePsyche({
                            valence: Math.max(
                              -1,
                              Math.min(1, Number(e.target.value) || 0)
                            ),
                          })
                        }
                      />
                    </div>
                    <div className="field-group">
                      <label>Arousal (0 to 1)</label>
                      <input
                        type="number"
                        step="0.1"
                        min="0"
                        max="1"
                        className="field-input"
                        value={psyche.arousal}
                        onChange={(e) =>
                          updatePsyche({
                            arousal: Math.max(
                              0,
                              Math.min(1, Number(e.target.value) || 0)
                            ),
                          })
                        }
                      />
                    </div>
                  </>
                )}

                <div className="field-group">
                  <label>CARE Temperament</label>
                  {readOnly ? (
                    <div
                      className="editable-field-box read-only"
                      style={{ cursor: "default" }}
                    >
                      {activeArchetypeMeta.label}
                    </div>
                  ) : (
                    <select
                      className="field-select"
                      value={activeArchetypeMeta.archetype}
                      onChange={(e) => {
                        const nextMeta = getTemperamentPresetMeta(
                          e.target.value as TemperamentArchetype
                        );
                        updatePsyche({
                          temperament: { ...nextMeta.temperament },
                          initial_worldview: { ...nextMeta.worldview },
                        });
                      }}
                    >
                      {TEMPERAMENT_ARCHETYPE_OPTIONS.map((opt) => (
                        <option key={opt.archetype} value={opt.archetype}>
                          {opt.label}
                        </option>
                      ))}
                    </select>
                  )}
                </div>
              </div>

              {isCustomMood && !readOnly && (
                <ClickToEditField
                  label="Custom Mood Label"
                  value={psyche.mood_label}
                  onChange={(val) => updatePsyche({ mood_label: val })}
                />
              )}

              {!readOnly && (
                <button
                  type="button"
                  className="btn"
                  style={{
                    display: "flex",
                    alignItems: "center",
                    gap: 6,
                    padding: "3px 8px",
                    fontSize: "0.72rem",
                    width: "fit-content",
                  }}
                  onClick={() => setShowAdvancedCare((v) => !v)}
                >
                  {showAdvancedCare ? (
                    <ChevronDown size={12} />
                  ) : (
                    <ChevronRight size={12} />
                  )}
                  {showAdvancedCare
                    ? "Hide Worldview Coordinates"
                    : "Worldview Coordinates (Optional)"}
                </button>
              )}

              {(showAdvancedCare || readOnly) && (
                <div
                  style={{
                    display: "grid",
                    gridTemplateColumns: "1fr 1fr 1fr",
                    gap: 10,
                  }}
                >
                  {(["benevolence", "belonging", "agency"] as const).map(
                    (axis) => (
                      <div key={axis} className="field-group">
                        <label style={{ textTransform: "capitalize" }}>
                          {axis} (-1 to +1)
                        </label>
                        {readOnly ? (
                          <div
                            className="editable-field-box read-only"
                            style={{ cursor: "default" }}
                          >
                            {wv[axis]}
                          </div>
                        ) : (
                          <input
                            type="number"
                            step="0.1"
                            min="-1"
                            max="1"
                            className="field-input"
                            value={wv[axis]}
                            onChange={(e) =>
                              updatePsyche({
                                initial_worldview: {
                                  ...wv,
                                  [axis]: Math.max(
                                    -1,
                                    Math.min(1, Number(e.target.value) || 0)
                                  ),
                                },
                              })
                            }
                          />
                        )}
                      </div>
                    )
                  )}
                </div>
              )}

              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "1fr 1fr",
                  gap: 10,
                }}
              >
                <ClickToEditField
                  label="Core Drive"
                  value={psyche.core_drive}
                  readOnly={readOnly}
                  multiline
                  rows={2}
                  onChange={(val) => updatePsyche({ core_drive: val })}
                />
                <ClickToEditField
                  label="Core Fear"
                  value={psyche.core_fear}
                  readOnly={readOnly}
                  multiline
                  rows={2}
                  onChange={(val) => updatePsyche({ core_fear: val })}
                />
              </div>

              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "1fr 1fr",
                  gap: 10,
                }}
              >
                <ClickToEditField
                  label="Default Scene Want"
                  value={psyche.default_want}
                  readOnly={readOnly}
                  multiline
                  rows={2}
                  onChange={(val) => updatePsyche({ default_want: val })}
                />
                <ClickToEditField
                  label="Default Action Plan"
                  value={psyche.default_plan}
                  readOnly={readOnly}
                  multiline
                  rows={2}
                  onChange={(val) => updatePsyche({ default_plan: val })}
                />
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
};
