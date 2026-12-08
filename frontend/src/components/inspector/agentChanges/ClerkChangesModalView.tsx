import React from "react";
import {
  Activity,
  ArrowRight,
  Award,
  Clock,
  Compass,
  Flag,
  Globe,
  Link2,
  MapPin,
  RefreshCw,
  Sparkles,
  Users,
  X,
} from "lucide-react";
import type {
  ImprovisedLinkSpec,
  ImprovisedLocationSpec,
  PhysicalStance,
  PhysicalStateResetReason,
} from "../../../types";
import { computeNonSecretReachableLocationIds } from "../../../utils/movementHelpers";
import { formatDistanceCompact } from "../../../utils/spatialDistance";
import {
  renderPhysicalTransitionContent,
  type AgentChangesViewCommonProps,
} from "./agentChangesShared";

export const ClerkChangesModalView: React.FC<AgentChangesViewCommonProps> = ({
  bundle,
  turn,
  parentTurn,
  isReconciled,
  progressAgent,
  dialogRef,
  titleId,
  onClose,
}) => {
  const postTurn = turn?.post_turn;
  const provisional = progressAgent?.provisionalWorldDelta;

  const elapsedMinutes =
    postTurn?.elapsed_minutes ?? provisional?.elapsed_minutes ?? 0;
  const resolvedTimestamp =
    postTurn?.new_world_timestamp ||
    turn?.world_snapshot.world_timestamp ||
    provisional?.new_world_timestamp ||
    "Not set";
  const previousTimestamp = parentTurn?.world_snapshot.world_timestamp;

  const transitionType =
    postTurn?.transition_type ?? provisional?.transition_type ?? "stay";
  const targetLocId =
    postTurn?.target_location_id ?? provisional?.target_location_id;
  const improvised: ImprovisedLocationSpec | null =
    postTurn?.improvised_location ?? provisional?.improvised_location ?? null;
  const improvisedLink: ImprovisedLinkSpec | null =
    postTurn?.improvised_link ?? provisional?.improvised_link ?? null;
  const traversedLocationIds: string[] =
    postTurn?.traversed_location_ids ?? [];

  const fromLocation =
    parentTurn?.world_snapshot.active_location_id
      ? bundle.visible_locations.find(
          (l) => l.id === parentTurn.world_snapshot.active_location_id
        )
      : null;
  const fromLocationName = fromLocation?.name;

  const toLocation = targetLocId
    ? bundle.visible_locations.find((l) => l.id === targetLocId)
    : improvised
    ? { name: improvised.name }
    : bundle.active_location;

  const flagsAdded =
    postTurn?.scene_flags_updated ?? provisional?.scene_flags_updated ?? [];
  const flagsRemoved =
    postTurn?.scene_flags_removed ?? provisional?.scene_flags_removed ?? [];
  const notableSummary =
    postTurn?.notable_event_summary ?? provisional?.notable_event_summary;

  const arbitrationRulings = postTurn?.arbitration_rulings ?? [];
  const arbitrationNotes = postTurn?.arbitration_notes ?? [];
  const partyDelta = postTurn?.party_event_delta ?? null;
  const hasPartyDelta = Boolean(
    partyDelta &&
      (partyDelta.notes.length > 0 ||
        partyDelta.invite_outcomes.length > 0 ||
        partyDelta.formed_party_ids.length > 0 ||
        partyDelta.updated_party_ids.length > 0 ||
        partyDelta.disbanded_party_ids.length > 0 ||
        partyDelta.stayed_behind_ids.length > 0 ||
        partyDelta.followed_player_ids.length > 0 ||
        (partyDelta.movement_events?.length ?? 0) > 0)
  );

  const prevPlayerStance: PhysicalStance =
    postTurn?.previous_player_physical_stance ?? "unspecified";
  const prevPlayerContext = postTurn?.previous_player_physical_context ?? "";
  const nextPlayerStance: PhysicalStance =
    postTurn?.player_physical_stance ??
    provisional?.player_physical_stance ??
    prevPlayerStance;
  const nextPlayerContext =
    postTurn?.player_physical_context ??
    provisional?.player_physical_context ??
    prevPlayerContext;
  const playerResetReason: PhysicalStateResetReason | null =
    postTurn?.physical_state_reset_reasons?.user ?? null;
  const hasPlayerPhysicalChange =
    prevPlayerStance !== nextPlayerStance ||
    prevPlayerContext.trim() !== nextPlayerContext.trim() ||
    Boolean(playerResetReason);

  const hasAnyChanges =
    elapsedMinutes > 0 ||
    transitionType !== "stay" ||
    flagsAdded.length > 0 ||
    flagsRemoved.length > 0 ||
    Boolean(notableSummary) ||
    arbitrationRulings.length > 0 ||
    hasPartyDelta ||
    hasPlayerPhysicalChange;

  return (
    <div className="modal-backdrop" onClick={onClose} style={{ zIndex: 85 }}>
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        className="modal-panel"
        style={{ width: "min(720px, 94vw)", maxHeight: "90vh" }}
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="modal-header">
          <span style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <div
              style={{
                width: 24,
                height: 24,
                borderRadius: "50%",
                background: "rgba(245, 158, 11, 0.15)",
                border: "1px solid rgba(245, 158, 11, 0.4)",
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                color: "var(--accent-amber)",
              }}
            >
              <Globe size={13} />
            </div>
            <span id={titleId} style={{ fontWeight: 700, fontSize: "1rem" }}>
              Global World Clerk
            </span>
            <span className="badge-clerk-pill">clerk</span>
            <span style={{ color: "var(--text-muted)", fontSize: "0.8rem" }}>
              · Turn #{turn?.depth_index ?? 0}
            </span>
          </span>
          <button
            type="button"
            className="btn"
            onClick={onClose}
            aria-label="Close dialog"
          >
            <X size={15} />
          </button>
        </div>

        {/* Body */}
        <div
          className="modal-body"
          style={{ overflowY: "auto", display: "flex", flexDirection: "column", gap: 14 }}
        >
          {/* Status Banner */}
          {!isReconciled && (
            <div
              style={{
                background: "rgba(6, 182, 212, 0.1)",
                border: "1px solid rgba(6, 182, 212, 0.35)",
                borderRadius: 8,
                padding: "8px 12px",
                display: "flex",
                alignItems: "center",
                gap: 8,
                fontSize: "0.78rem",
                color: "var(--accent-cyan)",
              }}
            >
              <RefreshCw size={13} className="spin-slow" />
              <span>
                Provisional Clerk Output — Awaiting final multi-agent reconciliation...
              </span>
            </div>
          )}

          {/* Time / Clock Advancement */}
          <div className="agent-modal-card">
            <div className="agent-modal-card-header">
              <Clock size={13} color="var(--accent-amber)" />
              <span>World Clock & Time Elapsed</span>
            </div>
            <div className="agent-modal-card-body">
              <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
                <div style={{ fontSize: "0.85rem" }}>
                  <span style={{ color: "var(--text-muted)" }}>Elapsed: </span>
                  <strong style={{ color: "var(--text-primary)" }}>
                    +{elapsedMinutes} min
                  </strong>
                </div>
                {previousTimestamp && (
                  <div style={{ display: "flex", alignItems: "center", gap: 6, fontSize: "0.82rem" }}>
                    <span style={{ color: "var(--text-muted)" }}>{previousTimestamp}</span>
                    <ArrowRight size={12} color="var(--text-muted)" />
                    <span style={{ color: "var(--accent-amber)", fontWeight: 600 }}>
                      {resolvedTimestamp}
                    </span>
                  </div>
                )}
                {!previousTimestamp && (
                  <span style={{ color: "var(--accent-amber)", fontSize: "0.82rem", fontWeight: 600 }}>
                    {resolvedTimestamp}
                  </span>
                )}
              </div>
            </div>
          </div>

          {/* Spatial Graph / Location Transition */}
          <div className="agent-modal-card">
            <div className="agent-modal-card-header">
              <Compass size={13} color="var(--accent-cyan)" />
              <span>Spatial Location & Navigation</span>
            </div>
            <div className="agent-modal-card-body">
              {transitionType === "stay" ? (
                <div style={{ display: "flex", alignItems: "center", gap: 8, fontSize: "0.82rem" }}>
                  <MapPin size={13} color="var(--text-muted)" />
                  <span>
                    Remained in current location:{" "}
                    <strong style={{ color: "var(--text-primary)" }}>
                      {toLocation?.name || "Current Scene"}
                    </strong>
                  </span>
                </div>
              ) : transitionType === "move_existing" ? (
                <div style={{ display: "flex", flexDirection: "column", gap: 6, fontSize: "0.82rem" }}>
                  <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                    <MapPin size={13} color="var(--accent-cyan)" />
                    <span>
                      Departed {fromLocationName ? `from ${fromLocationName} ` : ""}to connected exit:{" "}
                      <strong style={{ color: "var(--accent-cyan)" }}>
                        {toLocation?.name || targetLocId}
                      </strong>
                    </span>
                  </div>
                  {traversedLocationIds.length > 2 && (
                    <div
                      style={{
                        fontSize: "0.74rem",
                        color: "var(--text-secondary)",
                        display: "flex",
                        alignItems: "center",
                        gap: 6,
                        flexWrap: "wrap",
                      }}
                    >
                      <span>Path:</span>
                      <span>
                        {traversedLocationIds
                          .map(
                            (lid) =>
                              bundle.visible_locations.find((l) => l.id === lid)
                                ?.name || lid
                          )
                          .join(" → ")}
                      </span>
                    </div>
                  )}
                </div>
              ) : transitionType === "connect_existing" ? (
                <div style={{ display: "flex", flexDirection: "column", gap: 6, fontSize: "0.82rem" }}>
                  <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                    <Link2 size={13} color="var(--accent-cyan)" />
                    <span>
                      Linked direct route {fromLocationName ? `from ${fromLocationName} ` : ""}to{" "}
                      <strong style={{ color: "var(--accent-cyan)" }}>
                        {toLocation?.name || targetLocId}
                      </strong>
                    </span>
                    {improvisedLink && (
                      <span className="badge" style={{ fontSize: "0.68rem" }}>
                        {improvisedLink.compass_direction} ·{" "}
                        {formatDistanceCompact(improvisedLink.distance_meters)}
                      </span>
                    )}
                    {improvisedLink?.distance_mode === "non_euclidean" && (
                      <span className="badge" style={{ fontSize: "0.68rem", color: "#d8b4fe" }}>
                        Non-Euclidean
                      </span>
                    )}
                    {improvisedLink?.is_vertical && (
                      <span className="badge" style={{ fontSize: "0.68rem", color: "#6ee7b7" }}>
                        Vertical
                      </span>
                    )}
                    {improvisedLink?.clamped_from_meters != null && (
                      <span
                        className="badge"
                        style={{ fontSize: "0.68rem", color: "var(--accent-amber)" }}
                      >
                        Clamped to geometry (from{" "}
                        {formatDistanceCompact(improvisedLink.clamped_from_meters)})
                      </span>
                    )}
                  </div>
                </div>
              ) : (
                <div style={{ display: "flex", flexDirection: "column", gap: 6, fontSize: "0.82rem" }}>
                  <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                    <Sparkles size={13} color="var(--accent-amber)" />
                    <span>
                      Improvised new adjacent location:{" "}
                      <strong style={{ color: "var(--accent-amber)" }}>
                        {improvised?.name || "New Chamber"}
                      </strong>
                    </span>
                    {improvised && (
                      <span className="badge" style={{ fontSize: "0.68rem" }}>
                        {improvised.compass_direction} ·{" "}
                        {formatDistanceCompact(improvised.distance_meters)}
                      </span>
                    )}
                    {improvised?.is_vertical && (
                      <span className="badge" style={{ fontSize: "0.68rem", color: "#6ee7b7" }}>
                        Vertical
                      </span>
                    )}
                    {improvised?.distance_mode === "non_euclidean" && (
                      <span className="badge" style={{ fontSize: "0.68rem", color: "#d8b4fe" }}>
                        Non-Euclidean
                      </span>
                    )}
                  </div>
                  {improvised?.description && (
                    <div
                      style={{
                        fontSize: "0.78rem",
                        color: "var(--text-secondary)",
                        fontStyle: "italic",
                        background: "var(--bg-card)",
                        padding: "6px 10px",
                        borderRadius: 6,
                        border: "1px solid var(--border-subtle)",
                      }}
                    >
                      "{improvised.description}"
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>

          {/* Player Physical State Transition */}
          {hasPlayerPhysicalChange && (
            <div className="agent-modal-card">
              <div className="agent-modal-card-header">
                <Activity size={13} color="var(--accent-cyan)" />
                <span>Player Physical State</span>
              </div>
              <div className="agent-modal-card-body">
                {renderPhysicalTransitionContent(
                  prevPlayerStance,
                  prevPlayerContext,
                  nextPlayerStance,
                  nextPlayerContext,
                  playerResetReason
                )}
              </div>
            </div>
          )}

          {/* Notable World Event */}
          {notableSummary && (
            <div className="agent-modal-card">
              <div className="agent-modal-card-header">
                <Sparkles size={13} color="var(--accent-amber)" />
                <span>Macro Plot / World Event</span>
              </div>
              <div
                className="agent-modal-card-body"
                style={{ color: "var(--accent-amber)", fontSize: "0.84rem", fontWeight: 500 }}
              >
                ★ {notableSummary}
              </div>
            </div>
          )}

          {/* Scene Flags Added / Removed */}
          <div className="agent-modal-card">
            <div className="agent-modal-card-header">
              <Flag size={13} color="#a78bfa" />
              <span>Scene & Environmental Flags</span>
            </div>
            <div className="agent-modal-card-body">
              {flagsAdded.length === 0 && flagsRemoved.length === 0 ? (
                <span style={{ color: "var(--text-muted)", fontSize: "0.8rem" }}>
                  No scene flag mutations this turn.
                </span>
              ) : (
                <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                  {flagsAdded.length > 0 && (
                    <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                      <span style={{ fontSize: "0.74rem", color: "#6ee7b7", fontWeight: 600 }}>
                        ADDED:
                      </span>
                      {flagsAdded.map((flag, idx) => (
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
                          + {flag}
                        </span>
                      ))}
                    </div>
                  )}
                  {flagsRemoved.length > 0 && (
                    <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                      <span style={{ fontSize: "0.74rem", color: "#f87171", fontWeight: 600 }}>
                        REMOVED:
                      </span>
                      {flagsRemoved.map((flag, idx) => (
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
                          - {flag}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>

          {/* Clerk Arbitration Decisions */}
          {(arbitrationRulings.length > 0 || arbitrationNotes.length > 0) && (
            <div className="agent-modal-card">
              <div className="agent-modal-card-header">
                <Award size={13} color="var(--accent-amber)" />
                <span>Item Contention Arbitration Rulings</span>
              </div>
              <div className="agent-modal-card-body">
                {arbitrationRulings.length > 0 ? (
                  <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                    {arbitrationRulings.map((ruling, idx) => (
                      <div
                        key={idx}
                        style={{
                          padding: "8px 10px",
                          borderRadius: 6,
                          background: "var(--bg-card)",
                          border: "1px solid rgba(245, 158, 11, 0.3)",
                          fontSize: "0.8rem",
                        }}
                      >
                        <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 3 }}>
                          <strong style={{ color: "var(--accent-amber)" }}>
                            {ruling.item_name}
                          </strong>
                          <span style={{ color: "#6ee7b7", fontWeight: 600 }}>
                            Awarded to: {ruling.winner_label}
                          </span>
                        </div>
                        <div style={{ color: "var(--text-secondary)", fontSize: "0.76rem" }}>
                          {ruling.rationale || "Resolved by Clerk Arbiter referee."}
                        </div>
                      </div>
                    ))}
                  </div>
                ) : (
                  <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                    {arbitrationNotes.map((note, idx) => (
                      <div
                        key={idx}
                        style={{
                          fontSize: "0.8rem",
                          color: "var(--text-secondary)",
                        }}
                      >
                        • {note}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}

          {hasPartyDelta && partyDelta && (
            <div className="agent-modal-card">
              <div className="agent-modal-card-header">
                <Users size={13} color="var(--accent-teal)" />
                <span>Party &amp; Co-Location Resolution</span>
              </div>
              <div
                className="agent-modal-card-body"
                style={{ display: "flex", flexDirection: "column", gap: 6, fontSize: "0.78rem" }}
              >
                {partyDelta.invite_outcomes.map((o) => (
                  <div key={o.character_id}>
                    <strong>{o.character_name}</strong>:{" "}
                    <span
                      style={{
                        color:
                          o.decision === "accept" ? "#6ee7b7" : "var(--accent-rose)",
                        fontWeight: 600,
                      }}
                    >
                      {o.decision.toUpperCase()}
                    </span>
                    {o.reason ? ` — ${o.reason}` : ""}
                  </div>
                ))}
                {partyDelta.followed_player_ids.length > 0 && (
                  <div style={{ color: "var(--accent-cyan)" }}>
                    Traveled with you:{" "}
                    {partyDelta.followed_player_ids
                      .map((id) => bundle.character_records?.[id]?.name || id)
                      .join(", ")}
                  </div>
                )}
                {partyDelta.stayed_behind_ids.length > 0 && (
                  <div style={{ color: "var(--text-secondary)" }}>
                    Remained behind:{" "}
                    {partyDelta.stayed_behind_ids
                      .map((id) => bundle.character_records?.[id]?.name || id)
                      .join(", ")}
                  </div>
                )}
                {(() => {
                  const movementEvents = partyDelta.movement_events ?? [];
                  const movementEventNotes = new Set(
                    movementEvents.map((ev) => (ev.note || "").trim()).filter(Boolean)
                  );
                  const unlockLore = Boolean(bundle.campaign.world_settings?.unlock_lore);
                  const playerReachableIds = unlockLore
                    ? null
                    : computeNonSecretReachableLocationIds(
                        bundle.visible_locations ?? [],
                        bundle.visible_edges ?? [],
                        {
                          startLocationId:
                            (bundle.visible_locations ?? []).find((l) => l.is_starting_location)?.id ??
                            bundle.visible_locations?.[0]?.id ??
                            bundle.active_location?.id,
                          revealedEdgeIds:
                            turn?.world_snapshot?.revealed_edge_ids ??
                            bundle.current_world_snapshot?.revealed_edge_ids ??
                            [],
                          visitedLocationIds:
                            turn?.world_snapshot?.visited_location_ids ??
                            bundle.current_world_snapshot?.visited_location_ids ??
                            [],
                          currentLocationId:
                            turn?.world_snapshot?.active_location_id ??
                            bundle.active_location?.id,
                        }
                      );
                  const filteredNotes = partyDelta.notes.filter(
                    (n) => !movementEventNotes.has((n || "").trim())
                  );
                  return (
                    <>
                      {filteredNotes.map((n, idx) => (
                        <div key={idx} style={{ color: "var(--text-secondary)" }}>
                          • {n}
                        </div>
                      ))}
                      {movementEvents.length > 0 && (
                        <div style={{ marginTop: 4, display: "flex", flexDirection: "column", gap: 3 }}>
                          {movementEvents.map((ev, idx) => {
                            const destHidden = Boolean(
                              playerReachableIds &&
                                ev.kind !== "arrived_at_player_location" &&
                                ((ev.from_location_id &&
                                  !playerReachableIds.has(ev.from_location_id)) ||
                                  (ev.to_location_id &&
                                    !playerReachableIds.has(ev.to_location_id)) ||
                                  (ev.next_waypoint_id &&
                                    !playerReachableIds.has(ev.next_waypoint_id)))
                            );
                            const displayNote = destHidden
                              ? ev.kind === "in_transit"
                                ? `${ev.unit_name} is in transit.`
                                : ev.kind === "excused_departure"
                                  ? `${ev.unit_name} excused themselves and left.`
                                  : ev.kind === "route_departure"
                                    ? `${ev.unit_name} departed.`
                                    : ev.kind === "auto_extracted_routine"
                                      ? `${ev.unit_name} adopted a scheduled routine.`
                                      : `${ev.unit_name} is moving off-screen.`
                              : (ev.note || "").trim() || `${ev.unit_name}: ${ev.kind.replace(/_/g, " ")}`;
                            return (
                              <div key={`${ev.unit_id}-${idx}`} style={{ color: "var(--accent-cyan)", fontSize: "0.74rem" }}>
                                • {displayNote}
                              </div>
                            );
                          })}
                        </div>
                      )}
                    </>
                  );
                })()}
              </div>
            </div>
          )}

          {!hasAnyChanges && (
            <div
              style={{
                textAlign: "center",
                padding: "16px 12px",
                color: "var(--text-muted)",
                fontSize: "0.82rem",
              }}
            >
              World Clerk executed: environment composition and world clock maintained steady state.
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
