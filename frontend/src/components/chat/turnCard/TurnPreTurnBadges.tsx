import React from "react";
import { Compass, Dices, Eye, ListChecks, Sparkles, Users } from "lucide-react";
import type {
  CampaignStateBundle,
  CharacterRecord,
  RecalledMemoryItem,
  TurnNodeRecord,
} from "../../../types";
import { formatPartyActionBadgeLabel } from "../../../utils/partyCommand";
import { getTierBadgeClass } from "../chatHelpers";
import { getOrderedTurnRolls, resolveTurnRollCharacterName } from "./turnCardHelpers";

export interface TurnPreTurnBadgesProps {
  turn: TurnNodeRecord;
  bundle: CampaignStateBundle;
  character: CharacterRecord | null;
  isRoot: boolean;
  isNarratorTurn: boolean;
  isSoloTurn: boolean;
  memOpen: boolean;
  recalledItemsOverride?: RecalledMemoryItem[] | null;
  isLoadingMemories?: boolean;
  memoriesLoadError?: string | null;
  onRetryMemories?: (turnId: string) => Promise<unknown> | void;
  onToggleMemories: (turnId: string) => void;
}

export const TurnPreTurnBadges: React.FC<TurnPreTurnBadgesProps> = ({
  turn,
  bundle,
  character,
  isRoot,
  isNarratorTurn,
  isSoloTurn,
  memOpen,
  recalledItemsOverride,
  isLoadingMemories = false,
  memoriesLoadError = null,
  onRetryMemories,
  onToggleMemories,
}) => {
  if (isRoot) return null;
  const rollsToRender = getOrderedTurnRolls(turn);
  const effectiveRecalledItems = recalledItemsOverride ?? turn.recalled_items;
  const recalledCount =
    effectiveRecalledItems.length || turn.recalled_items_count || 0;

  return (
    <>
      {turn.pre_turn?.character_choices &&
        Object.keys(turn.pre_turn.character_choices).length > 0 && (
          <div
            style={{
              display: "flex",
              gap: 6,
              flexWrap: "wrap",
              margin: "4px 0 2px",
            }}
          >
            {Object.entries(turn.pre_turn.character_choices).map(([cid, cSet]) => {
              const cName =
                turn.cognition_character_names?.[cid] ||
                bundle.character_records?.[cid]?.name ||
                (character && cid === character.id ? character.name : "Character");
              return (
                <span
                  key={cid}
                  className="badge"
                  style={{
                    background: "var(--emerald-bg-subtle)",
                    borderColor: "var(--emerald-border)",
                    color: "var(--emerald-fg)",
                    fontSize: "0.71rem",
                    display: "inline-flex",
                    alignItems: "center",
                    gap: 4,
                  }}
                  title={cSet.options
                    .map(
                      (o) => `${o.label}${o.gate && o.gate !== "any" ? ` (${o.gate})` : ""}`
                    )
                    .join(" | ")}
                >
                  <ListChecks size={11} />
                  Director Choices ({cName}): {cSet.options.length} option
                  {cSet.options.length === 1 ? "" : "s"}
                </span>
              );
            })}
          </div>
        )}

      <div className="meta-strip">
        {isNarratorTurn && (
          <span className="badge badge-narrator">
            <Eye size={12} color="var(--accent-cyan)" />
            {turn.user_message.toLowerCase().includes("advance") ||
            turn.user_message.toLowerCase().includes("wait")
              ? "Narrator (Time Advance)"
              : turn.user_message.toLowerCase().includes("complication")
              ? "Narrator (Complication)"
              : "Narrator (Objective Lens)"}
          </span>
        )}
        {!isNarratorTurn && isSoloTurn && (
          <span className="badge badge-narrator">
            <Compass size={12} color="var(--accent-cyan)" />
            Solo Scene
          </span>
        )}
        <span className="badge" title={turn.pre_turn.subtext_interpretation}>
          <Sparkles size={12} color="var(--accent-cyan)" />
          Tone: {turn.pre_turn.user_sentiment}
        </span>

        {turn.pre_turn.spatial_intent !== "stay" && (
          <span className="badge">
            <Compass size={12} color="var(--accent-amber)" />
            Intent: {turn.pre_turn.spatial_intent}
            {turn.pre_turn.target_location_hint
              ? ` (${turn.pre_turn.target_location_hint})`
              : ""}
          </span>
        )}

        {turn.pre_turn.party_action && (
          <span className="badge badge-party">
            <Users size={12} color="var(--accent-cyan)" />
            {formatPartyActionBadgeLabel(
              turn.pre_turn.party_action,
              turn.cognition_character_names
            )}
          </span>
        )}

        {rollsToRender.map(({ id, roll: r }) => {
          const charName = resolveTurnRollCharacterName(turn, bundle, character, id, r);
          const label = charName && charName !== "Narrator" ? `${charName}: ` : "";
          const isRemoteRoll = Boolean(
            turn.pre_turn.remote_comms_character_ids?.includes(id)
          );
          const isThresholdRoll = Boolean(
            turn.pre_turn.threshold_target_character_ids?.includes(id)
          );
          return (
            <span
              key={id}
              className={`badge badge-dice ${getTierBadgeClass(r.outcome_tier)}`}
              title={r.narrative_directive}
            >
              <Dices size={13} />
              {label}
              {r.skill_or_approach}: d20({r.d20_raw})
              {r.modifier >= 0 ? `+${r.modifier}` : r.modifier} = {r.total} vs DC{" "}
              {r.difficulty_class} [{r.outcome_tier}]
              {isRemoteRoll && (
                <span className="mention-badge-remote" style={{ marginLeft: 4 }}>
                  Remote
                </span>
              )}
              {isThresholdRoll && (
                <span className="mention-badge-threshold" style={{ marginLeft: 4 }}>
                  Threshold
                </span>
              )}
            </span>
          );
        })}

        {(turn.pre_turn.remote_comms_overflow_names?.length ?? 0) > 0 && (
          <span
            className="badge"
            title="Only up to 3 remote comms targets can be reached per turn."
            style={{
              borderColor: "rgba(245, 158, 11, 0.4)",
              color: "var(--accent-amber)",
            }}
          >
            Remote cap (3): skipped{" "}
            {turn.pre_turn.remote_comms_overflow_names?.join(", ")}
          </span>
        )}

        {recalledCount > 0 && (
          <button
            type="button"
            className="badge badge-rag"
            style={{ cursor: "pointer" }}
            onClick={() => onToggleMemories(turn.id)}
          >
            RAG Injected: {recalledCount} shards
          </button>
        )}
      </div>

      {memOpen && recalledCount > 0 && (
        <div
          style={{
            background: "rgba(16, 185, 129, 0.07)",
            border: "1px solid rgba(16, 185, 129, 0.3)",
            borderRadius: 8,
            padding: "8px 12px",
            fontSize: "0.78rem",
            display: "flex",
            flexDirection: "column",
            gap: 6,
          }}
        >
          {isLoadingMemories ? (
            <div style={{ color: "var(--text-muted)" }}>Loading recalled shards...</div>
          ) : memoriesLoadError ? (
            <div style={{ display: "flex", alignItems: "center", gap: 8, color: "var(--rose-fg)" }}>
              <span>{memoriesLoadError}</span>
              {onRetryMemories && (
                <button type="button" className="btn btn-sm" onClick={() => onRetryMemories(turn.id)}>
                  Retry
                </button>
              )}
            </div>
          ) : (
            effectiveRecalledItems.map((item) => (
              <div key={item.id}>
                <strong style={{ color: "#6ee7b7" }}>
                  [{item.source_type.toUpperCase()}] {item.title}
                </strong>{" "}
                <span style={{ color: "var(--text-muted)" }}>
                  (score {item.score.toFixed(2)})
                </span>
                : {item.content}
              </div>
            ))
          )}
        </div>
      )}
    </>
  );
};
