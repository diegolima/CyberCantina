import React from "react";
import {
  ArrowRight,
  Loader2,
  RefreshCw,
  ShieldAlert,
  Sparkles,
} from "lucide-react";
import type {
  AutonomyStance,
  PovHandoverBondDraft,
  PovHandoverDraft,
  PovReplayMode,
} from "../../../types";

export interface PovHandoverCardProps {
  outgoingActorName: string;
  targetActorName: string;
  targetInTransit: boolean;
  draft: PovHandoverDraft | null;
  cachedHit: boolean;
  isSynthesizing: boolean;
  synthesisError: string | null;
  onRefreshSynthesis: () => void;
  onChangeDraft: (next: PovHandoverDraft) => void;
  directorNote: string;
  onChangeDirectorNote: (val: string) => void;
  isRefining: boolean;
  refineError: string | null;
  onRefineWithNote: () => void;
  onToggleAutonomyStance: (stance: AutonomyStance) => void;
  replayMode: PovReplayMode;
  onChangeReplayMode: (mode: PovReplayMode) => void;
  isSwitching: boolean;
  switchError: string | null;
  hasTargetSelected: boolean;
  onSkipAndSwitch: () => void;
  onConfirmSwitch: () => void;
}

export const PovHandoverCard: React.FC<PovHandoverCardProps> = ({
  outgoingActorName,
  targetActorName,
  targetInTransit,
  draft,
  cachedHit,
  isSynthesizing,
  synthesisError,
  onRefreshSynthesis,
  onChangeDraft,
  directorNote,
  onChangeDirectorNote,
  isRefining,
  refineError,
  onRefineWithNote,
  onToggleAutonomyStance,
  replayMode,
  onChangeReplayMode,
  isSwitching,
  switchError,
  hasTargetSelected,
  onSkipAndSwitch,
  onConfirmSwitch,
}) => {
  const stance: AutonomyStance = draft?.autonomy_stance ?? "autonomous";
  const isCautious = stance === "cautious";

  const updateBond = (
    targetActorId: string,
    patch: Partial<PovHandoverBondDraft>
  ) => {
    if (!draft) return;
    onChangeDraft({
      ...draft,
      bonds: draft.bonds.map((b) =>
        b.target_actor_id === targetActorId ? { ...b, ...patch } : b
      ),
    });
  };

  return (
    <section className="pov-card" aria-label="Handover Preview and Switch">
      <div className="pov-card-head">
        <div className="pov-card-title">
          <strong>Handover: {outgoingActorName}</strong>
          {cachedHit && <span className="pov-pill pov-pill--muted">Cached</span>}
        </div>
        <button
          type="button"
          className="btn btn-sm"
          disabled={isSynthesizing || isSwitching}
          onClick={onRefreshSynthesis}
          title="Re-synthesize outgoing state from witnessed turns"
        >
          <RefreshCw size={12} className={isSynthesizing ? "spin" : ""} />
          <span>{isSynthesizing ? "Synthesizing…" : "Re-synthesize"}</span>
        </button>
      </div>

      {synthesisError && (
        <div className="pov-error-banner" role="alert">
          {synthesisError}
        </div>
      )}

      {isSynthesizing && !draft ? (
        <div className="pov-loading-state">
          <Loader2 size={15} className="spin" />
          <span>Synthesizing {outgoingActorName}&apos;s handover mood, bonds, and goals…</span>
        </div>
      ) : draft ? (
        <div className="pov-handover-fields">
          <div className="pov-two-col">
            <div className="field-group">
              <label>Handover Mood</label>
              <input
                type="text"
                className="field-input"
                value={draft.mood_label}
                disabled={isSwitching || isRefining}
                onChange={(e) =>
                  onChangeDraft({ ...draft, mood_label: e.target.value })
                }
              />
            </div>
            <div className="pov-two-col">
              <div className="field-group">
                <label>Valence</label>
                <input
                  type="number"
                  step="0.1"
                  min="-1"
                  max="1"
                  className="field-input"
                  value={draft.valence}
                  disabled={isSwitching || isRefining}
                  onChange={(e) =>
                    onChangeDraft({
                      ...draft,
                      valence: Math.max(
                        -1,
                        Math.min(1, Number(e.target.value) || 0)
                      ),
                    })
                  }
                />
              </div>
              <div className="field-group">
                <label>Arousal</label>
                <input
                  type="number"
                  step="0.1"
                  min="0"
                  max="1"
                  className="field-input"
                  value={draft.arousal}
                  disabled={isSwitching || isRefining}
                  onChange={(e) =>
                    onChangeDraft({
                      ...draft,
                      arousal: Math.max(
                        0,
                        Math.min(1, Number(e.target.value) || 0)
                      ),
                    })
                  }
                />
              </div>
            </div>
          </div>

          <div className="pov-two-col">
            <div className="field-group">
              <label>Current Want</label>
              <textarea
                className="field-textarea"
                rows={2}
                value={draft.active_want}
                disabled={isSwitching || isRefining}
                onChange={(e) =>
                  onChangeDraft({ ...draft, active_want: e.target.value })
                }
              />
            </div>
            <div className="field-group">
              <label>Current Plan</label>
              <textarea
                className="field-textarea"
                rows={2}
                value={draft.active_plan}
                disabled={isSwitching || isRefining}
                onChange={(e) =>
                  onChangeDraft({ ...draft, active_plan: e.target.value })
                }
              />
            </div>
          </div>

          {draft.bonds.length > 0 && (
            <div className="pov-bonds-list">
              <div className="pov-section-label">
                Relational Bonds ({draft.bonds.length})
              </div>
              {draft.bonds.map((bond) => (
                <div key={bond.target_actor_id} className="pov-bond-row">
                  <div className="pov-bond-head">
                    <strong>{bond.target_name || bond.target_actor_id}</strong>
                    <span className="pov-bond-metrics">
                      Trust {bond.trust.toFixed(1)} · Warmth{" "}
                      {bond.warmth.toFixed(1)} · Respect{" "}
                      {bond.respect.toFixed(1)}
                    </span>
                  </div>
                  <input
                    type="text"
                    className="field-input"
                    value={bond.relationship_note}
                    placeholder="Relationship note..."
                    disabled={isSwitching || isRefining}
                    onChange={(e) =>
                      updateBond(bond.target_actor_id, {
                        relationship_note: e.target.value,
                      })
                    }
                  />
                </div>
              ))}
            </div>
          )}

          <div className="pov-refine-row">
            <input
              type="text"
              className="field-input pov-refine-input"
              placeholder="Refine with a director note… (stateless, no GM chat)"
              value={directorNote}
              disabled={isRefining || isSwitching}
              onChange={(e) => onChangeDirectorNote(e.target.value)}
            />
            <button
              type="button"
              className="btn btn-sm pov-ai-btn"
              disabled={!directorNote.trim() || isRefining || isSwitching}
              onClick={onRefineWithNote}
            >
              {isRefining ? (
                <>
                  <Loader2 size={12} className="spin" />
                  <span>Refining…</span>
                </>
              ) : (
                <>
                  <Sparkles size={12} />
                  <span>Refine</span>
                </>
              )}
            </button>
          </div>
          {refineError && (
            <div className="pov-error-banner" role="alert">
              {refineError}
            </div>
          )}
        </div>
      ) : null}

      <div className="pov-toggles-row">
        <label
          className={`pov-toggle-card ${isCautious ? "is-active" : ""}`}
        >
          <input
            type="checkbox"
            checked={isCautious}
            disabled={isSwitching}
            onChange={(e) =>
              onToggleAutonomyStance(e.target.checked ? "cautious" : "autonomous")
            }
          />
          <div>
            <div className="pov-toggle-title">
              <ShieldAlert size={13} color="var(--accent-amber)" />
              <span>Hold Position / Cautious</span>
            </div>
            <div className="pov-toggle-desc">
              {outgoingActorName} stays put and avoids drastic unilateral moves
              under AI control.
            </div>
          </div>
        </label>

        <div className="pov-mode-card" role="radiogroup" aria-label="Feed transition mode">
          <div className="pov-toggle-title">Feed Transition Mode</div>
          <div className="pov-mode-pills">
            <button
              type="button"
              role="radio"
              aria-checked={replayMode === "cut"}
              className={`btn btn-sm ${replayMode === "cut" ? "btn-cyan" : ""}`}
              onClick={() => onChangeReplayMode("cut")}
            >
              POV Cut
            </button>
            <button
              type="button"
              role="radio"
              aria-checked={replayMode === "replay"}
              className={`btn btn-sm ${replayMode === "replay" ? "btn-cyan" : ""}`}
              onClick={() => onChangeReplayMode("replay")}
              title="Rewrites recent witnessed turns from the new protagonist's perspective with live progress"
            >
              Replay Turns
            </button>
          </div>
        </div>
      </div>

      {targetInTransit && (
        <div className="pov-inline-hint">
          <strong>In-Transit Pause:</strong> {targetActorName}&apos;s active
          journey will pause while you control them.
        </div>
      )}

      {switchError && (
        <div className="pov-error-banner" role="alert">
          {switchError}
        </div>
      )}

      <div className="pov-card-actions">
        <button
          type="button"
          className="btn"
          disabled={!hasTargetSelected || isSwitching}
          onClick={onSkipAndSwitch}
        >
          Skip / Keep Baseline
        </button>
        <button
          type="button"
          className="btn btn-emerald"
          disabled={!hasTargetSelected || isSwitching || isSynthesizing}
          onClick={onConfirmSwitch}
        >
          {isSwitching ? (
            <>
              <Loader2 size={13} className="spin" />
              <span>Switching…</span>
            </>
          ) : (
            <>
              <span>Confirm Switch to {targetActorName || "Target"}</span>
              <ArrowRight size={13} />
            </>
          )}
        </button>
      </div>
    </section>
  );
};
