import React from "react";
import { Check, Cpu, Loader2, Sparkles } from "lucide-react";
import {
  BASELINE_MOOD_PRESETS,
  TEMPERAMENT_ARCHETYPE_OPTIONS,
  getTemperamentPresetMeta,
  hasMinimumAutonomousProfile,
  type PersonaAutonomousProfile,
  type TemperamentArchetype,
} from "../../../types";
import { TagChipsInput } from "../../TagChipsInput";
import { createDefaultAutonomousProfile } from "../../persona/personaEditorHelpers";

export interface PovAutonomousQuickSetupCardProps {
  outgoingActorName: string;
  profile: PersonaAutonomousProfile | null;
  onChangeProfile: (next: PersonaAutonomousProfile) => void;
  directorNote: string;
  onChangeDirectorNote: (val: string) => void;
  saveToMaster: boolean;
  onChangeSaveToMaster: (checked: boolean) => void;
  isDrafting: boolean;
  isSaving: boolean;
  error: string | null;
  onDraftWithAi: (explicitNote?: string) => void;
  onSaveProfile: () => void;
}

export const PovAutonomousQuickSetupCard: React.FC<
  PovAutonomousQuickSetupCardProps
> = ({
  outgoingActorName,
  profile,
  onChangeProfile,
  directorNote,
  onChangeDirectorNote,
  saveToMaster,
  onChangeSaveToMaster,
  isDrafting,
  isSaving,
  error,
  onDraftWithAi,
  onSaveProfile,
}) => {
  const ready = hasMinimumAutonomousProfile(profile);
  const current = profile ?? createDefaultAutonomousProfile();
  const psyche = current.baseline_psyche;
  const activeMeta = getTemperamentPresetMeta(psyche.temperament?.archetype);

  return (
    <section
      className="pov-card pov-card--setup"
      aria-label="Persona Autonomous Profile Quick Setup"
    >
      <div className="pov-card-head">
        <div className="pov-card-title">
          <Cpu size={14} color="var(--accent-violet)" />
          <strong>
            Set Up Autonomous Profile for {outgoingActorName}
          </strong>
        </div>
        <span className="pov-pill pov-pill--amber">
          Required before handover
        </span>
      </div>

      <p className="pov-card-subtitle">
        {outgoingActorName} needs a Core Demeanor, at least one Communication
        Style cue, and a CARE Baseline Psyche so AI can roleplay them while you
        control someone else.
      </p>

      <div className="pov-refine-row">
        <input
          type="text"
          className="field-input pov-refine-input"
          placeholder="Optional director note (e.g. 'guarded courier, clipped dry wit')..."
          value={directorNote}
          disabled={isDrafting || isSaving}
          onChange={(e) => onChangeDirectorNote(e.target.value)}
        />
        <button
          type="button"
          className="btn btn-sm pov-ai-btn"
          disabled={isDrafting || isSaving}
          onClick={() => onDraftWithAi()}
        >
          {isDrafting ? (
            <>
              <Loader2 size={13} className="spin" />
              <span>Drafting…</span>
            </>
          ) : (
            <>
              <Sparkles size={13} />
              <span>{profile ? "Refine / Re-Draft" : "1-Click AI Draft"}</span>
            </>
          )}
        </button>
      </div>

      {!profile && (
        <div className="pov-inline-hint">
          Click <strong>1-Click AI Draft</strong> to synthesize from{" "}
          {outgoingActorName}&apos;s bio and witnessed turns, or{" "}
          <button
            type="button"
            className="pov-link-btn"
            onClick={() => onChangeProfile(createDefaultAutonomousProfile())}
          >
            fill manually
          </button>
          .
        </div>
      )}

      {profile && (
        <div className="pov-setup-fields">
          <div className="field-group">
            <label>Core Demeanor</label>
            <textarea
              className="field-textarea"
              rows={2}
              value={current.core_persona}
              disabled={isSaving}
              placeholder="How this persona acts, deflects, and carries themselves..."
              onChange={(e) =>
                onChangeProfile({ ...current, core_persona: e.target.value })
              }
            />
          </div>

          <div className="field-group">
            <label>Communication Style (Type &amp; Press Enter)</label>
            <TagChipsInput
              value={current.communication_style}
              onChange={(next) =>
                onChangeProfile({ ...current, communication_style: next })
              }
              placeholder="e.g. clipped phrases, dry understatement..."
              accentVariant="cyan"
            />
          </div>

          <div className="pov-two-col">
            <div className="field-group">
              <label>CARE Temperament</label>
              <select
                className="field-select"
                value={activeMeta.archetype}
                disabled={isSaving}
                onChange={(e) => {
                  const nextMeta = getTemperamentPresetMeta(
                    e.target.value as TemperamentArchetype
                  );
                  onChangeProfile({
                    ...current,
                    baseline_psyche: {
                      ...psyche,
                      temperament: { ...nextMeta.temperament },
                      initial_worldview: { ...nextMeta.worldview },
                    },
                  });
                }}
              >
                {TEMPERAMENT_ARCHETYPE_OPTIONS.map((opt) => (
                  <option key={opt.archetype} value={opt.archetype}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>

            <div className="field-group">
              <label>Baseline Mood</label>
              <select
                className="field-select"
                value={
                  BASELINE_MOOD_PRESETS.find(
                    (p) =>
                      p.label.toLowerCase() ===
                      (psyche.mood_label || "").toLowerCase()
                  )?.id ?? BASELINE_MOOD_PRESETS[0].id
                }
                disabled={isSaving}
                onChange={(e) => {
                  const preset =
                    BASELINE_MOOD_PRESETS.find((p) => p.id === e.target.value) ??
                    BASELINE_MOOD_PRESETS[0];
                  onChangeProfile({
                    ...current,
                    baseline_psyche: {
                      ...psyche,
                      mood_label: preset.label,
                      valence: preset.valence,
                      arousal: preset.arousal,
                    },
                  });
                }}
              >
                {BASELINE_MOOD_PRESETS.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.label}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <label className="pov-checkbox-row">
            <input
              type="checkbox"
              checked={saveToMaster}
              disabled={isSaving}
              onChange={(e) => onChangeSaveToMaster(e.target.checked)}
            />
            <span>Also save back to master Persona template</span>
          </label>
        </div>
      )}

      {error && (
        <div className="pov-error-banner" role="alert">
          {error}
        </div>
      )}

      {profile && (
        <div className="pov-card-actions">
          <button
            type="button"
            className="btn btn-emerald"
            disabled={!ready || isSaving || isDrafting}
            onClick={onSaveProfile}
          >
            {isSaving ? (
              <>
                <Loader2 size={13} className="spin" />
                <span>Saving Profile…</span>
              </>
            ) : (
              <>
                <Check size={13} />
                <span>Save Autonomous Profile &amp; Continue</span>
              </>
            )}
          </button>
        </div>
      )}
    </section>
  );
};
