import React from "react";
import { Award, Brain, Compass, Package, Sparkles, User } from "lucide-react";
import type {
  ArbitrationRulingRecord,
  CampaignStateBundle,
  ExtractedCharacterMemory,
  LocationNode,
  RelationalEventSpec,
} from "../../../types";

export interface CharacterStanceEntry {
  targetKey: string;
  targetLabel: string;
  note: string;
}

export interface CharacterInventoryAndMemoryCardsProps {
  charId: string;
  charName: string;
  bundle: CampaignStateBundle;
  stanceEntries: CharacterStanceEntry[];
  relationalEvents: RelationalEventSpec[];
  eqItems: string[];
  unequippedItems: string[];
  obtainedItems: string[];
  removedItems: string[];
  hasInventoryChanges: boolean;
  locTransition: string;
  targetLocId: string | null | undefined;
  targetLoc: LocationNode | null | undefined;
  newMemories: ExtractedCharacterMemory[];
  isCompacted: boolean;
  characterArbitrations: ArbitrationRulingRecord[];
}

export const CharacterInventoryAndMemoryCards: React.FC<
  CharacterInventoryAndMemoryCardsProps
> = ({
  charId,
  charName,
  bundle,
  stanceEntries,
  relationalEvents,
  eqItems,
  unequippedItems,
  obtainedItems,
  removedItems,
  hasInventoryChanges,
  locTransition,
  targetLocId,
  targetLoc,
  newMemories,
  isCompacted,
  characterArbitrations,
}) => (
  <>
    {/* Relationship Stance & CARE Relational Events */}
    <div className="agent-modal-card">
      <div className="agent-modal-card-header">
        <User size={13} color="var(--accent-cyan)" />
        <span>Interpersonal Relational Events &amp; Stances</span>
      </div>
      <div className="agent-modal-card-body">
        {stanceEntries.length === 0 && relationalEvents.length === 0 ? (
          <span style={{ color: "var(--text-muted)", fontSize: "0.8rem" }}>
            No interpersonal stances shifted this turn.
          </span>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {relationalEvents.map((ev, idx) => {
              const tLow = (ev.target || "").toLowerCase();
              const evLabel =
                tLow === "user" || tLow === "player"
                  ? "Player (You)"
                  : bundle.character_records?.[ev.target]?.name || ev.target;
              const shiftBadges: string[] = [];
              if (ev.warmth_shift && ev.warmth_shift !== "none")
                shiftBadges.push(`Warmth: ${ev.warmth_shift}`);
              if (ev.trust_shift && ev.trust_shift !== "none")
                shiftBadges.push(`Trust: ${ev.trust_shift}`);
              if (ev.respect_shift && ev.respect_shift !== "none")
                shiftBadges.push(`Respect: ${ev.respect_shift}`);
              if (ev.power_shift && ev.power_shift !== "none")
                shiftBadges.push(`Power: ${ev.power_shift}`);
              if (ev.grievance_shift && ev.grievance_shift !== "none")
                shiftBadges.push(`Grievance: ${ev.grievance_shift}`);
              if (ev.obligation_shift && ev.obligation_shift !== "none")
                shiftBadges.push(`Obligation: ${ev.obligation_shift}`);
              return (
                <div
                  key={`rel-ev-${idx}`}
                  style={{
                    padding: "7px 9px",
                    borderRadius: 6,
                    background: "var(--bg-card)",
                    border: "1px solid var(--border-subtle)",
                    fontSize: "0.79rem",
                    display: "flex",
                    flexDirection: "column",
                    gap: 4,
                  }}
                >
                  <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                    <strong style={{ color: "var(--accent-cyan)" }}>{evLabel}</strong>
                    {ev.visibility && ev.visibility !== "public_room" && (
                      <span
                        className="badge"
                        style={{ fontSize: "0.66rem", padding: "0px 5px" }}
                      >
                        {ev.visibility}
                      </span>
                    )}
                    {shiftBadges.map((b, bIdx) => (
                      <span
                        key={bIdx}
                        className="badge"
                        style={{ fontSize: "0.68rem", padding: "1px 6px" }}
                      >
                        {b}
                      </span>
                    ))}
                  </div>
                  {ev.note && (
                    <div style={{ color: "var(--text-secondary)" }}>{ev.note}</div>
                  )}
                </div>
              );
            })}
            {stanceEntries.map(({ targetKey, targetLabel, note }) => (
              <div
                key={targetKey}
                style={{
                  padding: "6px 9px",
                  borderRadius: 6,
                  background: "var(--bg-card)",
                  border: "1px solid var(--border-subtle)",
                  fontSize: "0.8rem",
                }}
              >
                <strong style={{ color: "var(--accent-cyan)" }}>{targetLabel}:</strong>{" "}
                <span style={{ color: "var(--text-secondary)" }}>{note}</span>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>

    {/* 4-Bucket Inventory Transitions */}
    <div className="agent-modal-card">
      <div className="agent-modal-card-header">
        <Package size={13} color="#fcd34d" />
        <span>Gear & Inventory Transitions</span>
      </div>
      <div className="agent-modal-card-body">
        {!hasInventoryChanges ? (
          <span style={{ color: "var(--text-muted)", fontSize: "0.8rem" }}>
            No inventory or equipment changed this turn.
          </span>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            {eqItems.length > 0 && (
              <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                <span style={{ fontSize: "0.74rem", color: "var(--accent-amber)", fontWeight: 600 }}>
                  EQUIPPED:
                </span>
                {eqItems.map((item, idx) => (
                  <span key={idx} className="item-badge item-badge-equipped">
                    {item}
                  </span>
                ))}
              </div>
            )}
            {unequippedItems.length > 0 && (
              <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                <span style={{ fontSize: "0.74rem", color: "var(--text-secondary)", fontWeight: 600 }}>
                  STOWED / UNEQUIPPED:
                </span>
                {unequippedItems.map((item, idx) => (
                  <span key={idx} className="item-badge item-badge-inventory">
                    {item}
                  </span>
                ))}
              </div>
            )}
            {obtainedItems.length > 0 && (
              <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                <span style={{ fontSize: "0.74rem", color: "#6ee7b7", fontWeight: 600 }}>
                  ACQUIRED:
                </span>
                {obtainedItems.map((item, idx) => (
                  <span
                    key={idx}
                    className="badge"
                    style={{
                      fontSize: "0.72rem",
                      padding: "2px 7px",
                      borderColor: "rgba(16, 185, 129, 0.4)",
                      color: "#6ee7b7",
                    }}
                  >
                    + {item}
                  </span>
                ))}
              </div>
            )}
            {removedItems.length > 0 && (
              <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                <span style={{ fontSize: "0.74rem", color: "#f87171", fontWeight: 600 }}>
                  DISCARDED / REMOVED:
                </span>
                {removedItems.map((item, idx) => (
                  <span
                    key={idx}
                    className="badge"
                    style={{
                      fontSize: "0.72rem",
                      padding: "2px 7px",
                      borderColor: "rgba(239, 68, 68, 0.4)",
                      color: "#f87171",
                    }}
                  >
                    - {item}
                  </span>
                ))}
              </div>
            )}
          </div>
        )}
      </div>
    </div>

    {/* Spatial Movement */}
    <div className="agent-modal-card">
      <div className="agent-modal-card-header">
        <Compass size={13} color="var(--accent-cyan)" />
        <span>Spatial Movement</span>
      </div>
      <div className="agent-modal-card-body" style={{ fontSize: "0.82rem" }}>
        {locTransition === "stay_here" ? (
          <span style={{ color: "var(--text-secondary)" }}>
            Remained in current scene with the player.
          </span>
        ) : locTransition === "follow_player" ? (
          <span style={{ color: "var(--accent-cyan)" }}>
            Accompanied the player to the active location.
          </span>
        ) : (
          <span style={{ color: "var(--accent-amber)" }}>
            Departed independently to adjacent exit:{" "}
            <strong>{targetLoc?.name || targetLocId}</strong>
          </span>
        )}
      </div>
    </div>

    {/* Memories Extracted / Compacted */}
    {(newMemories.length > 0 || isCompacted) && (
      <div className="agent-modal-card">
        <div className="agent-modal-card-header">
          <Brain size={13} color="#a78bfa" />
          <span>Personal Memories Formed</span>
        </div>
        <div className="agent-modal-card-body" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          {newMemories.map((mem, idx) => (
            <div
              key={idx}
              style={{
                padding: "8px 10px",
                borderRadius: 6,
                background: "var(--bg-card)",
                border: "1px solid rgba(167, 139, 250, 0.35)",
                fontSize: "0.8rem",
              }}
            >
              <div style={{ display: "flex", alignItems: "center", gap: 6, marginBottom: 3 }}>
                <span
                  className="badge"
                  style={{
                    fontSize: "0.68rem",
                    padding: "1px 6px",
                    borderColor: "rgba(167, 139, 250, 0.4)",
                    color: "#c084fc",
                  }}
                >
                  {mem.significance?.toUpperCase() || "SIGNIFICANT"}
                </span>
                <strong style={{ color: "var(--text-primary)" }}>{mem.title}</strong>
              </div>
              <div style={{ color: "var(--text-secondary)", fontSize: "0.78rem" }}>
                {mem.content}
              </div>
            </div>
          ))}
          {isCompacted && (
            <div
              style={{
                fontSize: "0.76rem",
                color: "var(--accent-cyan)",
                display: "flex",
                alignItems: "center",
                gap: 6,
              }}
            >
              <Sparkles size={11} />
              <span>Aged ephemeral memories consolidated into permanent memory shard this turn.</span>
            </div>
          )}
        </div>
      </div>
    )}

    {/* Arbitration Rulings */}
    {characterArbitrations.length > 0 && (
      <div className="agent-modal-card">
        <div className="agent-modal-card-header">
          <Award size={13} color="var(--accent-amber)" />
          <span>Inventory Dispute Rulings Involving {charName}</span>
        </div>
        <div className="agent-modal-card-body" style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          {characterArbitrations.map((ruling, idx) => {
            const isWinner = ruling.winner_id === charId;
            return (
              <div
                key={idx}
                style={{
                  padding: "8px 10px",
                  borderRadius: 6,
                  background: "var(--bg-card)",
                  border: `1px solid ${
                    isWinner ? "rgba(16, 185, 129, 0.4)" : "rgba(245, 158, 11, 0.3)"
                  }`,
                  fontSize: "0.8rem",
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 3 }}>
                  <strong style={{ color: "var(--text-primary)" }}>
                    {ruling.item_name}
                  </strong>
                  <span
                    style={{
                      fontWeight: 600,
                      color: isWinner ? "#6ee7b7" : "var(--accent-amber)",
                    }}
                  >
                    {isWinner ? "Awarded Custody" : `Custody -> ${ruling.winner_label}`}
                  </span>
                </div>
                <div style={{ color: "var(--text-secondary)", fontSize: "0.76rem" }}>
                  {ruling.rationale}
                </div>
              </div>
            );
          })}
        </div>
      </div>
    )}
  </>
);
