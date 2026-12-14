import React from "react";
import { BookOpen, Clock, MapPin, Trash2, User, Users } from "lucide-react";
import {
  CharacterRecord,
  CharacterStateSnapshot,
  getPhysicalStanceMeta,
} from "../../types";
import type { SchedulePillInfo } from "../../utils/movementHelpers";
import { getCharacterEmotionPortrait } from "../../utils/entityImages";
import { ChangeDot, MiniMoodBars } from "./InspectorPrimitives";

interface CharacterRowProps {
  character: CharacterRecord;
  state: CharacterStateSnapshot;
  /** False when the character is elsewhere in the world. */
  isPresent: boolean;
  /** Name of the character's current location when not present. */
  elsewhereLocationName?: string;
  /** Whether the mood shifted on the latest turn. */
  moodChanged?: boolean;
  /** Party role badge for this character on the active turn. */
  partyRole?: "player_party" | "npc_leader" | "npc_party" | null;
  partyName?: string | null;
  /** Transit / off-screen route status label when present. */
  transitStatusLabel?: string | null;
  /** Compact Mode 2 upcoming/overdue schedule pill when co-present and active. */
  schedulePill?: SchedulePillInfo | null;
  /** Whether to prefix line 2 with the `Present` indicator when co-present. */
  showPresenceLabel?: boolean;
  /** Open this character directly in the Codex on the Current tab. */
  onOpenInCodex?: (characterId: string) => void;
  /** True when the character was added on the active leaf turn and can be undo-removed. */
  canUndoRemove?: boolean;
  /** Undo adding this leaf-turn character. */
  onUndoRemove?: (characterId: string) => void;
  /** Lock mutating actions during turn streaming or phase 4 updates. */
  isMutatingLocked?: boolean;
  /** Desktop hover / keyboard focus callback for minimap highlighting. */
  onHoverCharacter?: (characterId: string | null) => void;
}

/** Compact clickable character card in the right pane that opens the unified Codex dossier. */
export const CharacterRow: React.FC<CharacterRowProps> = ({
  character,
  state,
  isPresent,
  elsewhereLocationName,
  moodChanged,
  partyRole = null,
  partyName = null,
  transitStatusLabel = null,
  schedulePill = null,
  showPresenceLabel = true,
  onOpenInCodex,
  canUndoRemove = false,
  onUndoRemove,
  isMutatingLocked = false,
  onHoverCharacter,
}) => {
  const care = state.care_state ?? null;
  const composureValue = care ? care.composure : 0.82;
  const composurePct = Math.round(composureValue * 100);
  const activeEmotion = care?.active_emotion ?? "default";
  const portraitUrl = getCharacterEmotionPortrait(character, activeEmotion);
  const stanceValue = state.physical_stance ?? "unspecified";
  const showStancePill = isPresent && stanceValue !== "unspecified";
  const stanceMeta = showStancePill ? getPhysicalStanceMeta(stanceValue) : null;
  const stanceTitle = state.physical_context?.trim()
    ? `${stanceMeta?.label}: ${state.physical_context.trim()}`
    : stanceMeta?.shortHint || stanceMeta?.label;

  return (
    <div className={`char-row ${isPresent ? "" : "char-row-absent"}`}>
      <button
        type="button"
        className="char-row-header char-row-card"
        onClick={() => onOpenInCodex?.(character.id)}
        onMouseEnter={() => onHoverCharacter?.(character.id)}
        onMouseLeave={() => onHoverCharacter?.(null)}
        onFocus={() => onHoverCharacter?.(character.id)}
        onBlur={() => onHoverCharacter?.(null)}
        aria-label={`Open ${character.name} in Codex`}
        title={`Open ${character.name} in Codex`}
      >
        <span className="char-row-identity">
          {portraitUrl ? (
            <img
              src={portraitUrl}
              alt={`${character.name} (${activeEmotion})`}
              title={`Expression: ${activeEmotion}`}
              loading="lazy"
              decoding="async"
              className="char-row-portrait"
            />
          ) : (
            <span className="char-row-portrait char-row-portrait--fallback">
              <User size={15} color="var(--accent-cyan)" />
            </span>
          )}
          <span className="char-row-text">
            <span className="char-row-name-line">
              <span className="char-row-name">{character.name}</span>
              {character.character_scope === "world_bundled" && (
                <span
                  className="badge badge-amber"
                  style={{ fontSize: "0.62rem", padding: "1px 5px" }}
                  title="World-bundled supporting local"
                >
                  Local
                </span>
              )}
              {partyRole === "player_party" && (
                <span
                  className="party-pill party-pill--player"
                  title={partyName || "In your party"}
                >
                  <Users size={10} />
                  <span>In Party</span>
                </span>
              )}
              {(partyRole === "npc_party" || partyRole === "npc_leader") && (
                <span
                  className="party-pill party-pill--npc"
                  title={partyName || "NPC Party"}
                >
                  <Users size={10} />
                  <span>
                    {partyRole === "npc_leader"
                      ? "NPC Party · Leader"
                      : "NPC Party"}
                  </span>
                </span>
              )}
              {activeEmotion !== "default" && (
                <span
                  className="badge"
                  style={{
                    fontSize: "0.62rem",
                    padding: "0px 5px",
                    textTransform: "capitalize",
                    opacity: 0.9,
                  }}
                >
                  {activeEmotion}
                </span>
              )}
              {showStancePill && stanceMeta && (
                <span
                  className={`physical-stance-pill physical-stance-pill--${stanceMeta.tone} char-row-stance-pill`}
                  title={stanceTitle}
                >
                  {stanceMeta.label}
                </span>
              )}
              {isPresent && schedulePill && (
                <span
                  className={`schedule-pill schedule-pill--${schedulePill.tone}`}
                  title={schedulePill.title || schedulePill.label}
                >
                  <Clock size={9} />
                  <span>{schedulePill.label}</span>
                </span>
              )}
              {moodChanged && <ChangeDot title="Mood shifted this turn" />}
            </span>
            <span className="char-row-status-line">
              {isPresent ? (
                showPresenceLabel && (
                  <>
                    <span className="char-row-present">
                      <MapPin size={10} />
                      Present
                    </span>
                    <span aria-hidden="true">·</span>
                  </>
                )
              ) : (
                <>
                  <span className="char-row-elsewhere">
                    <MapPin size={10} />
                    {transitStatusLabel &&
                    (state.movement_plan?.in_transit ||
                      transitStatusLabel.startsWith("In transit"))
                      ? transitStatusLabel
                      : `Elsewhere${elsewhereLocationName ? ` · ${elsewhereLocationName}` : ""}${
                          transitStatusLabel ? ` · ${transitStatusLabel}` : ""
                        }`}
                  </span>
                  <span aria-hidden="true">·</span>
                </>
              )}
              <span
                className="char-row-mood"
                title={care?.outward_demeanor || state.mood_label}
              >
                {state.mood_label}
              </span>
            </span>
            <span className="char-row-composure" title={`Composure Mask: ${composurePct}%`}>
              <span className="char-row-composure-label">
                Composure {composurePct}%
              </span>
              <span className="char-row-composure-track">
                <span
                  className="char-row-composure-fill"
                  style={{
                    width: `${composurePct}%`,
                    background:
                      composureValue >= 0.45 ? "#a78bfa" : "var(--accent-rose)",
                  }}
                />
              </span>
            </span>
          </span>
        </span>
        <span className="char-row-right">
          <MiniMoodBars valence={state.valence} arousal={state.arousal} />
          <BookOpen size={13} className="char-row-open-icon" aria-hidden="true" />
        </span>
      </button>
      {canUndoRemove && onUndoRemove && (
        <div className="char-row-undo-bar">
          <span className="char-row-undo-badge">Added this turn</span>
          <button
            type="button"
            className="char-row-undo-btn"
            disabled={isMutatingLocked}
            onClick={() => onUndoRemove(character.id)}
            aria-label={`Remove ${character.name} (added this turn)`}
            title="Undo adding this character (available until next turn)"
          >
            <Trash2 size={11} /> Remove
          </button>
        </div>
      )}
    </div>
  );
};
