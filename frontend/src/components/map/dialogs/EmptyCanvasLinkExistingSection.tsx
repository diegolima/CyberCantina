import React from "react";
import { Compass, Search } from "lucide-react";
import type { CompassDirection, LocationNode } from "../../../types";
import { TargetEdgeSelector } from "../TargetEdgeSelector";
import { resolveMapIconComponent } from "../mapIcons";
import {
  COMPASS_ORDER,
  DEFAULT_EXTERIOR_DISTANCE_METERS,
  DEFAULT_INTERIOR_DISTANCE_METERS,
  formatWalkingDuration,
  sanitizeEdgeDistanceInput,
} from "../topologyProjection";
import {
  formatSuggestedDistanceLabel,
  type ExistingLinkSuggestion,
} from "../spatialConsistency";

export interface EmptyCanvasLinkState {
  sourceKind: "location" | "container";
  sourceId: string;
  sourceName: string;
  sourceSlot: CompassDirection;
  dropX: number;
  dropY: number;
  canCreateContainer: boolean;
  availableDepths: Array<1 | 2 | 3 | 4>;
  defaultDistanceMeters?: number;
}

export interface ExistingLinkTargetOption {
  location: LocationNode;
  breadcrumb: string;
  alreadyLinked: boolean;
  occupiedPorts: Map<CompassDirection, string>;
  isPortal: boolean;
}


export interface EmptyCanvasLinkExistingSectionProps {
  state: EmptyCanvasLinkState;
  sourceContainerId: string | null;
  sourceOccupiedPorts: Map<CompassDirection, string>;
  existingTargetsCount: number;
  filteredExistingTargets: ExistingLinkTargetOption[];
  selectedExisting: ExistingLinkTargetOption | null;
  existingSuggestion: ExistingLinkSuggestion | null;
  existingQuery: string;
  setExistingQuery: (q: string) => void;
  distanceDraft: string;
  setDistanceDraft: (val: string) => void;
  distanceDirty: boolean;
  setDistanceDirty: (dirty: boolean) => void;
  parsedDistanceMeters: number;
  activeSourceSlot: CompassDirection;
  setActiveSourceSlot: (slot: CompassDirection) => void;
  targetSlot: CompassDirection | undefined;
  setTargetSlot: (slot: CompassDirection | undefined) => void;
  onSelectExistingTarget: (locationId: string) => void;
  onSuggestExistingLink?: (targetLocationId: string) => ExistingLinkSuggestion | null;
}

export const EmptyCanvasLinkExistingSection: React.FC<
  EmptyCanvasLinkExistingSectionProps
> = ({
  state,
  sourceContainerId,
  sourceOccupiedPorts,
  existingTargetsCount,
  filteredExistingTargets,
  selectedExisting,
  existingSuggestion,
  existingQuery,
  setExistingQuery,
  distanceDraft,
  setDistanceDraft,
  distanceDirty,
  setDistanceDirty,
  parsedDistanceMeters,
  activeSourceSlot,
  setActiveSourceSlot,
  targetSlot,
  setTargetSlot,
  onSelectExistingTarget,
  onSuggestExistingLink,
}) => (
  <>
            <div
              style={{
                display: "grid",
                gridTemplateColumns: "1fr 88px",
                gap: 8,
                alignItems: "end",
              }}
            >
              <div className="field-group" style={{ gap: 4 }}>
                <label style={{ fontSize: "0.72rem" }}>
                  Search World Locations
                </label>
                <div style={{ position: "relative" }}>
                  <Search
                    size={12}
                    style={{
                      position: "absolute",
                      left: 9,
                      top: "50%",
                      transform: "translateY(-50%)",
                      color: "var(--text-muted)",
                      pointerEvents: "none",
                    }}
                  />
                  <input
                    className="field-input"
                    style={{ paddingLeft: 27 }}
                    placeholder="Filter by location or container..."
                    value={existingQuery}
                    onChange={(e) => setExistingQuery(e.target.value)}
                    autoFocus
                  />
                </div>
              </div>
              <div className="field-group" style={{ gap: 4 }}>
                <label style={{ fontSize: "0.72rem" }}>
                  Distance (m) · {formatWalkingDuration(parsedDistanceMeters)}
                </label>
                <input
                  type="text"
                  inputMode="decimal"
                  className="field-input"
                  placeholder="e.g. 50 or 1.5km"
                  value={distanceDraft}
                  onChange={(e) => {
                    setDistanceDirty(true);
                    setDistanceDraft(sanitizeEdgeDistanceInput(e.target.value));
                  }}
                />
              </div>
            </div>

            <div
              style={{
                maxHeight: 165,
                overflowY: "auto",
                border: "1px solid var(--border-subtle)",
                borderRadius: 6,
                background: "var(--bg-panel)",
                display: "flex",
                flexDirection: "column",
              }}
            >
              {filteredExistingTargets.length === 0 ? (
                <div
                  style={{
                    padding: "14px 10px",
                    textAlign: "center",
                    fontSize: "0.74rem",
                    color: "var(--text-muted)",
                  }}
                >
                  {existingTargetsCount === 0
                    ? "No other locations available to link."
                    : "No locations match that search."}
                </div>
              ) : (
                filteredExistingTargets.map((item) => {
                  const isSelected = selectedExisting?.location.id === item.location.id;
                  const LocIcon = resolveMapIconComponent(
                    item.location.icon,
                    item.location.is_hub ? "hub" : "location"
                  );
                  return (
                    <button
                      key={item.location.id}
                      type="button"
                      disabled={item.alreadyLinked}
                      onClick={() => {
                        onSelectExistingTarget(item.location.id);
                        setDistanceDirty(false);
                        setTargetSlot(undefined);
                        const sug = onSuggestExistingLink?.(item.location.id) ?? null;
                        if (sug) {
                          setDistanceDraft(String(sug.distanceMeters));
                          setActiveSourceSlot(sug.resolvedSourceSlot);
                        } else {
                          const fallback =
                            sourceContainerId &&
                            item.location.container_id === sourceContainerId
                              ? DEFAULT_INTERIOR_DISTANCE_METERS
                              : DEFAULT_EXTERIOR_DISTANCE_METERS;
                          setDistanceDraft(String(fallback));
                          setActiveSourceSlot(state.sourceSlot);
                        }
                      }}
                      style={{
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        gap: 8,
                        width: "100%",
                        textAlign: "left",
                        padding: "7px 9px",
                        border: "none",
                        borderBottom: "1px solid rgba(51, 65, 85, 0.45)",
                        background: isSelected
                          ? "rgba(16, 185, 129, 0.16)"
                          : "transparent",
                        color: item.alreadyLinked
                          ? "var(--text-muted)"
                          : "var(--text-primary)",
                        cursor: item.alreadyLinked ? "not-allowed" : "pointer",
                        opacity: item.alreadyLinked ? 0.58 : 1,
                      }}
                    >
                      <span
                        style={{
                          display: "inline-flex",
                          alignItems: "center",
                          gap: 7,
                          minWidth: 0,
                        }}
                      >
                        <LocIcon
                          size={13}
                          color={
                            isSelected
                              ? "#6ee7b7"
                              : item.location.is_hub
                              ? "#c084fc"
                              : "#38bdf8"
                          }
                        />
                        <span style={{ minWidth: 0 }}>
                          <div
                            style={{
                              fontSize: "0.75rem",
                              fontWeight: isSelected ? 700 : 600,
                              overflow: "hidden",
                              textOverflow: "ellipsis",
                              whiteSpace: "nowrap",
                            }}
                          >
                            {item.location.name}
                          </div>
                          <div
                            style={{
                              fontSize: "0.66rem",
                              color: "var(--text-muted)",
                              overflow: "hidden",
                              textOverflow: "ellipsis",
                              whiteSpace: "nowrap",
                            }}
                          >
                            {item.breadcrumb}
                          </div>
                        </span>
                      </span>
                      <span
                        style={{
                          fontSize: "0.65rem",
                          flexShrink: 0,
                          color: item.alreadyLinked
                            ? "#fbbf24"
                            : item.isPortal
                            ? "var(--accent-cyan)"
                            : "var(--text-muted)",
                        }}
                      >
                        {item.alreadyLinked
                          ? "Already linked"
                          : item.isPortal
                          ? "[Portal]"
                          : item.location.is_hub
                          ? "[Hub]"
                          : ""}
                      </span>
                    </button>
                  );
                })
              )}
            </div>

            {selectedExisting && (
              <>
                {existingSuggestion && (
                  <div
                    data-testid="existing-link-geometry-banner"
                    style={{
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      gap: 8,
                      flexWrap: "wrap",
                      padding: "6px 9px",
                      borderRadius: 6,
                      border: "1px solid rgba(6, 182, 212, 0.4)",
                      background: "rgba(6, 182, 212, 0.1)",
                      fontSize: "0.71rem",
                      color: "#cffafe",
                    }}
                  >
                    <span>
                      Map geometry implies{" "}
                      <strong>
                        ~{formatSuggestedDistanceLabel(existingSuggestion.distanceMeters)}
                      </strong>{" "}
                      · <strong>{existingSuggestion.sourceCompass}</strong> ↔{" "}
                      <strong>{existingSuggestion.targetCompass}</strong>
                      {existingSuggestion.sourceWasOccupied
                        ? ` (${existingSuggestion.sourceCompass} is occupied on ${state.sourceName}; using ${activeSourceSlot})`
                        : ""}
                    </span>
                    <div style={{ display: "inline-flex", gap: 6, flexWrap: "wrap" }}>
                      {activeSourceSlot !== state.sourceSlot && (
                        <button
                          type="button"
                          className="btn"
                          style={{ padding: "2px 7px", fontSize: "0.68rem" }}
                          onClick={() => {
                            setActiveSourceSlot(state.sourceSlot);
                            setTargetSlot(undefined);
                          }}
                        >
                          Keep {state.sourceSlot}
                        </button>
                      )}
                      {!existingSuggestion.sourceWasOccupied &&
                        activeSourceSlot !== existingSuggestion.resolvedSourceSlot && (
                          <button
                            type="button"
                            className="btn btn-cyan"
                            style={{ padding: "2px 7px", fontSize: "0.68rem" }}
                            onClick={() => {
                              setActiveSourceSlot(existingSuggestion.resolvedSourceSlot);
                              setTargetSlot(undefined);
                              if (!distanceDirty) {
                                setDistanceDraft(
                                  String(existingSuggestion.distanceMeters)
                                );
                              }
                            }}
                          >
                            Use {existingSuggestion.resolvedSourceSlot} ↔{" "}
                            {existingSuggestion.resolvedTargetSlot}
                          </button>
                        )}
                    </div>
                  </div>
                )}

                <div
                  className="field-group"
                  style={{
                    gap: 5,
                    background: "rgba(15, 23, 42, 0.55)",
                    border: "1px solid var(--border-subtle)",
                    borderRadius: 6,
                    padding: "8px 9px",
                  }}
                >
                  <div
                    style={{
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      gap: 6,
                    }}
                  >
                    <span
                      style={{
                        display: "inline-flex",
                        alignItems: "center",
                        gap: 5,
                        fontSize: "0.73rem",
                        fontWeight: 600,
                        color: "var(--text-primary)",
                      }}
                    >
                      <Compass size={12} color="#38bdf8" />
                      Source Edge on &ldquo;{state.sourceName}&rdquo;
                    </span>
                    {existingSuggestion && !existingSuggestion.sourceWasOccupied && (
                      <span style={{ fontSize: "0.68rem", color: "#67e8f9" }}>
                        Suggested: [{existingSuggestion.resolvedSourceSlot}]
                      </span>
                    )}
                  </div>
                  <div
                    style={{
                      display: "grid",
                      gridTemplateColumns: "repeat(8, minmax(0, 1fr))",
                      gap: 4,
                    }}
                  >
                    {COMPASS_ORDER.map((slot) => {
                      const occupiedBy = sourceOccupiedPorts.get(slot);
                      const isSelected = activeSourceSlot === slot;
                      return (
                        <button
                          key={slot}
                          type="button"
                          className="btn"
                          onClick={() => {
                            setActiveSourceSlot(slot);
                            setTargetSlot(undefined);
                          }}
                          aria-pressed={isSelected}
                          title={
                            occupiedBy
                              ? `${slot} — occupied by ${occupiedBy}`
                              : `${slot} — available`
                          }
                          style={{
                            justifyContent: "center",
                            padding: "4px 2px",
                            fontSize: "0.69rem",
                            fontWeight: isSelected ? 700 : 500,
                            borderColor: isSelected
                              ? occupiedBy
                                ? "#c084fc"
                                : "#22d3ee"
                              : occupiedBy
                              ? "rgba(245, 158, 11, 0.35)"
                              : "var(--border-subtle)",
                            background: isSelected
                              ? occupiedBy
                                ? "rgba(168, 85, 247, 0.2)"
                                : "rgba(6, 182, 212, 0.2)"
                              : occupiedBy
                              ? "rgba(245, 158, 11, 0.08)"
                              : "var(--bg-panel)",
                            color: isSelected
                              ? occupiedBy
                                ? "#e9d5ff"
                                : "#67e8f9"
                              : occupiedBy
                              ? "#fbbf24"
                              : "var(--text-secondary)",
                          }}
                        >
                          {slot}
                          {occupiedBy ? "•" : ""}
                        </button>
                      );
                    })}
                  </div>
                </div>

                <TargetEdgeSelector
                  sourceSlot={activeSourceSlot}
                  targetName={selectedExisting.location.name}
                  selectedSlot={targetSlot}
                  occupiedPorts={selectedExisting.occupiedPorts}
                  onChange={setTargetSlot}
                />
              </>
            )}
  </>
);
