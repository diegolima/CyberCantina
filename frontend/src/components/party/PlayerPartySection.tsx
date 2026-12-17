import React from "react";
import { Crown, LogOut, MapPin, Trash2, UserMinus, UserPlus } from "lucide-react";
import type {
  CharacterRecord,
  LocationContainer,
  LocationEdge,
  LocationNode,
  MovementLinkOverride,
  PartyActionSpec,
  PartyRecord,
} from "../../types";
import { PlayerAccessOverridesPanel } from "../PlayerAccessOverridesPanel";

export interface PlayerPartySectionProps {
  playerParty: PartyRecord | null;
  playerLabel: string;
  playerPartyNpcIds: string[];
  activeLocationId: string;
  locNameById: Record<string, string>;
  invitableCoLocatedNpcs: CharacterRecord[];
  actionMessage: string;
  setActionMessage: (next: string) => void;
  selectedInviteIds: string[];
  setSelectedInviteIds: React.Dispatch<React.SetStateAction<string[]>>;
  confirmDisbandId: string | null;
  setConfirmDisbandId: (next: string | null) => void;
  isLocked: boolean;
  getCharName: (id: string) => string;
  getCharCurrentLoc: (id: string) => string;
  onOpenRelocateCharacter: (charId: string, partyName: string | null) => void;
  onOpenMovePlayerParty?: () => void;
  submitInCharacterAction: (action: PartyActionSpec) => void;
  playerBypassBlockedLinks?: MovementLinkOverride[];
  edges?: LocationEdge[];
  locations?: LocationNode[];
  containers?: readonly LocationContainer[];
  revealedEdgeIds?: string[];
  visitedLocationIds?: readonly string[];
  allowedLocationIds?: Set<string>;
  edgeBlockOverrides?: Readonly<Record<string, boolean>> | null;
  unlockLore?: boolean;
  isUpdatingAccess?: boolean;
  accessActionError?: string | null;
  onUpdatePlayerAccess?: (next: MovementLinkOverride[]) => Promise<unknown> | void;
}

export const PlayerPartySection: React.FC<PlayerPartySectionProps> = ({
  playerParty,
  playerLabel,
  playerPartyNpcIds,
  activeLocationId,
  locNameById,
  invitableCoLocatedNpcs,
  actionMessage,
  setActionMessage,
  selectedInviteIds,
  setSelectedInviteIds,
  confirmDisbandId,
  setConfirmDisbandId,
  isLocked,
  getCharName,
  getCharCurrentLoc,
  onOpenRelocateCharacter,
  onOpenMovePlayerParty,
  submitInCharacterAction,
  playerBypassBlockedLinks,
  edges,
  locations,
  containers = [],
  revealedEdgeIds,
  visitedLocationIds = [],
  allowedLocationIds,
  edgeBlockOverrides,
  unlockLore = false,
  isUpdatingAccess = false,
  accessActionError = null,
  onUpdatePlayerAccess,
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
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
            <span className="party-pill">
              <Crown size={11} />
              <span>Leader: {playerLabel}</span>
            </span>
            {onOpenMovePlayerParty && (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={isLocked}
                onClick={onOpenMovePlayerParty}
                title="Move your entire party to another location on the map"
              >
                <MapPin size={12} />
                <span>Move Party</span>
              </button>
            )}
          </div>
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
            return (
              <div key={mid} className="party-member-row">
                <span className="party-member-name">
                  {getCharName(mid)}{" "}
                  <span style={{ fontSize: "0.72rem", color: "var(--text-muted)", fontWeight: 400 }}>
                    ({locNameById[curLoc] || curLoc})
                  </span>
                </span>
                <div className="party-member-actions">
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    disabled={isLocked}
                    onClick={() =>
                      onOpenRelocateCharacter(mid, playerParty.name || "Your Party")
                    }
                    title="Pick a new location on the map (removes character from party)"
                  >
                    <MapPin size={12} />
                    <span>Move…</span>
                  </button>
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    disabled={isLocked}
                    onClick={() =>
                      submitInCharacterAction({
                        kind: "kick",
                        target_character_ids: [mid],
                        message: actionMessage.trim() || null,
                        source: "party_modal",
                      })
                    }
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
    {onUpdatePlayerAccess && edges && locations && (
      <div style={{ marginTop: 10 }}>
        <PlayerAccessOverridesPanel
          value={playerBypassBlockedLinks ?? []}
          edges={edges}
          locations={locations}
          containers={containers}
          unlockLore={unlockLore}
          revealedEdgeIds={revealedEdgeIds}
          visitedLocationIds={visitedLocationIds}
          playerLocationId={activeLocationId}
          allowedLocationIds={allowedLocationIds}
          edgeBlockOverrides={edgeBlockOverrides}
          disabled={isLocked}
          saving={isUpdatingAccess}
          error={accessActionError}
          onSave={onUpdatePlayerAccess}
        />
      </div>
    )}
  </section>
);
