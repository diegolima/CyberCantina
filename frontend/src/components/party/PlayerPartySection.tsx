import React from "react";
import { Crown, LogOut, MapPin, Trash2, UserMinus, UserPlus } from "lucide-react";
import type {
  CharacterRecord,
  LocationNode,
  PartyActionSpec,
  PartyRecord,
} from "../../types";

export interface PlayerPartySectionProps {
  playerParty: PartyRecord | null;
  playerLabel: string;
  playerPartyNpcIds: string[];
  activeLocationId: string;
  locations: LocationNode[];
  locNameById: Record<string, string>;
  invitableCoLocatedNpcs: CharacterRecord[];
  actionMessage: string;
  setActionMessage: (next: string) => void;
  selectedInviteIds: string[];
  setSelectedInviteIds: React.Dispatch<React.SetStateAction<string[]>>;
  confirmDisbandId: string | null;
  setConfirmDisbandId: (next: string | null) => void;
  setMoveTargets: React.Dispatch<React.SetStateAction<Record<string, string>>>;
  isLocked: boolean;
  getCharName: (id: string) => string;
  getCharCurrentLoc: (id: string) => string;
  getMoveTarget: (id: string) => string;
  handleRelocateChar: (charId: string) => Promise<void>;
  submitInCharacterAction: (action: PartyActionSpec) => void;
}

export const PlayerPartySection: React.FC<PlayerPartySectionProps> = ({
  playerParty,
  playerLabel,
  playerPartyNpcIds,
  activeLocationId,
  locations,
  locNameById,
  invitableCoLocatedNpcs,
  actionMessage,
  setActionMessage,
  selectedInviteIds,
  setSelectedInviteIds,
  confirmDisbandId,
  setConfirmDisbandId,
  setMoveTargets,
  isLocked,
  getCharName,
  getCharCurrentLoc,
  getMoveTarget,
  handleRelocateChar,
  submitInCharacterAction,
}) => (
  <section className="party-modal-section" aria-label="Your Party">
    <div className="party-modal-section-header">
      <h3 style={{ margin: 0, fontSize: "0.92rem" }}>Your Party</h3>
      {playerParty && (
        <span className="party-pill party-pill--player">
          {playerParty.member_ids.length} members ·{" "}
          {locNameById[playerParty.location_id] || playerParty.location_id}
        </span>
      )}
    </div>

    <div style={{ marginBottom: 10 }}>
      <input
        type="text"
        className="field-input"
        value={actionMessage}
        onChange={(e) => setActionMessage(e.target.value)}
        disabled={isLocked}
        placeholder="Optional in-character note (pitch, farewell, dismissal reason)..."
        style={{ fontSize: "0.8rem", padding: "7px 10px" }}
      />
    </div>

    {playerParty ? (
      <div className="party-card">
        <div className="party-card-top">
          <div style={{ fontWeight: 600, fontSize: "0.88rem" }}>
            {playerParty.name || "Your Party"}
          </div>
          <span className="party-pill">
            <Crown size={11} />
            <span>Leader: {playerLabel}</span>
          </span>
        </div>

        <div className="party-member-list">
          <div className="party-member-row">
            <span className="party-member-name">
              {playerLabel} <span style={{ color: "var(--text-muted)" }}>(You)</span>
            </span>
            <span className="party-pill party-pill--subtle">
              <MapPin size={11} />
              {locNameById[activeLocationId] || activeLocationId}
            </span>
          </div>

          {playerPartyNpcIds.map((mid) => {
            const curLoc = getCharCurrentLoc(mid);
            const targetLoc = getMoveTarget(mid);
            return (
              <div key={mid} className="party-member-row">
                <span className="party-member-name">{getCharName(mid)}</span>
                <div className="party-member-actions">
                  <select
                    aria-label={`Relocate ${getCharName(mid)}`}
                    className="field-select party-relocate-select"
                    value={targetLoc}
                    disabled={isLocked}
                    onChange={(e) =>
                      setMoveTargets((prev) => ({
                        ...prev,
                        [mid]: e.target.value,
                      }))
                    }
                  >
                    {locations.map((loc) => (
                      <option key={loc.id} value={loc.id}>
                        {loc.name}
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    disabled={isLocked || targetLoc === curLoc}
                    onClick={() => void handleRelocateChar(mid)}
                    style={{ fontSize: "0.72rem", padding: "3px 8px" }}
                    title="Override this character's location immediately (leaves party if moved away)"
                  >
                    Move
                  </button>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    disabled={isLocked}
                    onClick={() =>
                      submitInCharacterAction({
                        kind: "kick",
                        target_character_ids: [mid],
                        message: actionMessage.trim() || null,
                        source: "party_modal",
                      })
                    }
                    style={{ fontSize: "0.72rem", padding: "3px 8px" }}
                    title={`Kick ${getCharName(mid)} from party (triggers in-character turn)`}
                  >
                    <UserMinus size={12} />
                    <span>Kick</span>
                  </button>
                </div>
              </div>
            );
          })}
        </div>

        {invitableCoLocatedNpcs.length > 0 && (
          <div className="party-inline-invite">
            <div
              style={{
                fontSize: "0.76rem",
                color: "var(--text-secondary)",
                marginBottom: 6,
              }}
            >
              Invite co-located characters in {locNameById[activeLocationId] || "this room"}:
            </div>
            <div className="party-checkbox-row">
              {invitableCoLocatedNpcs.map((ch) => {
                const checked = selectedInviteIds.includes(ch.id);
                return (
                  <label key={ch.id} className="party-checkbox-chip">
                    <input
                      type="checkbox"
                      checked={checked}
                      disabled={isLocked}
                      onChange={() =>
                        setSelectedInviteIds((prev) =>
                          prev.includes(ch.id)
                            ? prev.filter((id) => id !== ch.id)
                            : [...prev, ch.id]
                        )
                      }
                    />
                    <span>{ch.name}</span>
                  </label>
                );
              })}
            </div>
            <div style={{ display: "flex", gap: 8, marginTop: 6 }}>
              <button
                type="button"
                className="btn btn-secondary"
                disabled={isLocked || selectedInviteIds.length === 0}
                onClick={() =>
                  submitInCharacterAction({
                    kind: "invite",
                    target_character_ids: selectedInviteIds,
                    message: actionMessage.trim() || null,
                    source: "party_modal",
                  })
                }
                style={{ fontSize: "0.75rem" }}
              >
                <UserPlus size={13} />
                <span>Invite Selected ({selectedInviteIds.length})</span>
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={isLocked}
                onClick={() =>
                  submitInCharacterAction({
                    kind: "invite",
                    target_character_ids: invitableCoLocatedNpcs.map((c) => c.id),
                    message: actionMessage.trim() || null,
                    source: "party_modal",
                  })
                }
                style={{ fontSize: "0.75rem" }}
              >
                <UserPlus size={13} />
                <span>Invite All Here</span>
              </button>
            </div>
          </div>
        )}

        <div className="party-card-footer">
          <div>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={isLocked}
              onClick={() =>
                submitInCharacterAction({
                  kind: "leave",
                  target_character_ids: [],
                  message: actionMessage.trim() || null,
                  source: "party_modal",
                })
              }
              style={{ fontSize: "0.76rem" }}
            >
              <LogOut size={13} />
              <span>Leave Party</span>
            </button>
            {playerPartyNpcIds.length >= 2 && (
              <span
                style={{
                  display: "block",
                  fontSize: "0.7rem",
                  color: "var(--text-muted)",
                  marginTop: 4,
                }}
              >
                Remaining {playerPartyNpcIds.length} companions will stay together as an NPC party.
              </span>
            )}
          </div>

          {confirmDisbandId === playerParty.id ? (
            <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
              <button
                type="button"
                className="btn party-btn-danger"
                disabled={isLocked}
                onClick={() =>
                  submitInCharacterAction({
                    kind: "disband",
                    target_character_ids: [],
                    message: actionMessage.trim() || null,
                    source: "party_modal",
                  })
                }
                style={{ fontSize: "0.76rem" }}
              >
                Confirm Disband
              </button>
              <button
                type="button"
                className="btn btn-secondary"
                disabled={isLocked}
                onClick={() => setConfirmDisbandId(null)}
                style={{ fontSize: "0.76rem" }}
              >
                Cancel
              </button>
            </div>
          ) : (
            <button
              type="button"
              className="btn party-btn-danger-outline"
              disabled={isLocked}
              onClick={() => setConfirmDisbandId(playerParty.id)}
              style={{ fontSize: "0.76rem" }}
            >
              <Trash2 size={13} />
              <span>Disband Party</span>
            </button>
          )}
        </div>
      </div>
    ) : (
      <div className="party-card">
        <div
          style={{
            fontSize: "0.82rem",
            color: "var(--text-secondary)",
            marginBottom: invitableCoLocatedNpcs.length > 0 ? 8 : 0,
          }}
        >
          {invitableCoLocatedNpcs.length > 0
            ? `You are traveling alone in ${locNameById[activeLocationId] || "this room"}. Invite co-located characters below (triggers an in-character turn):`
            : `You are not currently in a party, and nobody else is in ${locNameById[activeLocationId] || "this room"} to invite right now.`}
        </div>
        {invitableCoLocatedNpcs.length > 0 && (
          <>
            <div className="party-checkbox-row">
              {invitableCoLocatedNpcs.map((ch) => {
                const checked = selectedInviteIds.includes(ch.id);
                return (
                  <label key={ch.id} className="party-checkbox-chip">
                    <input
                      type="checkbox"
                      checked={checked}
                      disabled={isLocked}
                      onChange={() =>
                        setSelectedInviteIds((prev) =>
                          prev.includes(ch.id)
                            ? prev.filter((id) => id !== ch.id)
                            : [...prev, ch.id]
                        )
                      }
                    />
                    <span>{ch.name}</span>
                  </label>
                );
              })}
            </div>
            <div style={{ display: "flex", gap: 8, marginTop: 8 }}>
              <button
                type="button"
                className="btn btn-secondary"
                disabled={isLocked || selectedInviteIds.length === 0}
                onClick={() =>
                  submitInCharacterAction({
                    kind: "invite",
                    target_character_ids: selectedInviteIds,
                    message: actionMessage.trim() || null,
                    source: "party_modal",
                  })
                }
                style={{ fontSize: "0.76rem" }}
              >
                <UserPlus size={13} />
                <span>Invite Selected ({selectedInviteIds.length})</span>
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={isLocked}
                onClick={() =>
                  submitInCharacterAction({
                    kind: "invite",
                    target_character_ids: invitableCoLocatedNpcs.map((c) => c.id),
                    message: actionMessage.trim() || null,
                    source: "party_modal",
                  })
                }
                style={{ fontSize: "0.76rem" }}
              >
                <UserPlus size={13} />
                <span>Invite All Here</span>
              </button>
            </div>
          </>
        )}
      </div>
    )}
  </section>
);
