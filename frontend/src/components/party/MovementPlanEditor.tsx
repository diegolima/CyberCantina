import React, { useMemo, useState } from "react";
import { ArrowDown, ArrowUp, Plus, Route, X } from "lucide-react";
import type {
  LocationEdge,
  LocationNode,
  MovementLinkOverride,
  MovementPlan,
  MovementPlanUpdatePayload,
} from "../../types";
import { computeNonSecretReachableLocationIds } from "../../utils/movementHelpers";

export interface MovementPlanEditorProps {
  unitKind: "party" | "solo";
  unitId: string;
  unitLabel: string;
  currentLocationId: string;
  existingPlan?: MovementPlan | null;
  locations: LocationNode[];
  edges: LocationEdge[];
  revealedEdgeIds?: string[];
  visitedLocationIds?: string[];
  unlockLore?: boolean;
  isLocked?: boolean;
  onSave: (payload: MovementPlanUpdatePayload) => void | Promise<void>;
  onCancel?: () => void;
}

function linkOverrideKey(ov: MovementLinkOverride): string {
  return `${ov.from_location_id}->${ov.to_location_id}`;
}

export const MovementPlanEditor: React.FC<MovementPlanEditorProps> = ({
  unitKind,
  unitId,
  unitLabel,
  currentLocationId,
  existingPlan,
  locations,
  edges,
  revealedEdgeIds = [],
  visitedLocationIds = [],
  unlockLore = false,
  isLocked = false,
  onSave,
  onCancel,
}) => {
  const locNameById = useMemo(() => {
    const map: Record<string, string> = {};
    for (const loc of locations) map[loc.id] = loc.name;
    return map;
  }, [locations]);

  const reachableIds = useMemo(() => {
    if (unlockLore) return new Set(locations.map((l) => l.id));
    const startId =
      locations.find((l) => l.is_starting_location)?.id ?? locations[0]?.id ?? currentLocationId;
    return computeNonSecretReachableLocationIds(locations, edges, {
      startLocationId: startId,
      revealedEdgeIds,
      visitedLocationIds,
      currentLocationId,
    });
  }, [locations, edges, revealedEdgeIds, visitedLocationIds, currentLocationId, unlockLore]);

  const allowedDestinations = useMemo(
    () => locations.filter((l) => reachableIds.has(l.id)),
    [locations, reachableIds]
  );

  const initialTargets = useMemo(() => {
    const existing = (existingPlan?.target_location_ids ?? []).filter((id) =>
      reachableIds.has(id)
    );
    if (existing.length > 0) return existing;
    const fallback =
      allowedDestinations.find((l) => l.id !== currentLocationId)?.id ??
      allowedDestinations[0]?.id ??
      currentLocationId;
    return fallback ? [fallback] : [];
  }, [existingPlan, reachableIds, allowedDestinations, currentLocationId]);

  const [targetIds, setTargetIds] = useState<string[]>(initialTargets);
  const [nextAddStopId, setNextAddStopId] = useState<string>(
    () =>
      allowedDestinations.find((l) => l.id !== currentLocationId)?.id ??
      allowedDestinations[0]?.id ??
      ""
  );
  const [loop, setLoop] = useState<boolean>(existingPlan?.loop ?? false);
  const [dwellMinutes, setDwellMinutes] = useState<number>(
    existingPlan?.dwell_minutes ?? 0
  );
  const [unitSpeedModifier, setUnitSpeedModifier] = useState<number>(
    existingPlan?.unit_speed_modifier ?? 1.0
  );
  const [bypassKeys, setBypassKeys] = useState<Set<string>>(
    () => new Set((existingPlan?.bypass_blocked_links ?? []).map(linkOverrideKey))
  );
  const [secretKeys, setSecretKeys] = useState<Set<string>>(
    () => new Set((existingPlan?.known_secret_links ?? []).map(linkOverrideKey))
  );
  const [saving, setSaving] = useState(false);

  const uniqueTargetCount = new Set(targetIds).size;
  const blockedEdges = useMemo(
    () =>
      edges.filter(
        (e) =>
          e.is_blocked &&
          (unlockLore ||
            (reachableIds.has(e.from_location_id) && reachableIds.has(e.to_location_id)))
      ),
    [edges, unlockLore, reachableIds]
  );
  const secretEdges = useMemo(
    () => (unlockLore ? edges.filter((e) => e.is_secret) : []),
    [edges, unlockLore]
  );

  const buildOverrides = (sourceEdges: LocationEdge[], keys: Set<string>): MovementLinkOverride[] => {
    const out: MovementLinkOverride[] = [];
    const seen = new Set<string>();
    for (const e of sourceEdges) {
      const k = `${e.from_location_id}->${e.to_location_id}`;
      if (keys.has(k) && !seen.has(k)) {
        seen.add(k);
        out.push({
          from_location_id: e.from_location_id,
          to_location_id: e.to_location_id,
          bidirectional: false,
        });
      }
    }
    return out;
  };

  const handleAddStop = () => {
    if (!nextAddStopId) return;
    setTargetIds((prev) => {
      if (prev.length > 0 && prev[prev.length - 1] === nextAddStopId) return prev;
      return [...prev, nextAddStopId];
    });
  };

  const handleMoveStop = (idx: number, dir: -1 | 1) => {
    const swapIdx = idx + dir;
    setTargetIds((prev) => {
      if (swapIdx < 0 || swapIdx >= prev.length) return prev;
      const copy = [...prev];
      const tmp = copy[idx];
      copy[idx] = copy[swapIdx];
      copy[swapIdx] = tmp;
      return copy;
    });
  };

  const handleSubmit = async () => {
    if (targetIds.length === 0) return;
    setSaving(true);
    try {
      await onSave({
        clear: false,
        target_location_ids: targetIds,
        loop: loop && uniqueTargetCount >= 2,
        dwell_minutes: Math.max(0, Math.min(10080, Math.round(dwellMinutes) || 0)),
        unit_speed_modifier: Math.max(0.25, Math.min(10, Number(unitSpeedModifier) || 1.0)),
        bypass_blocked_links: buildOverrides(blockedEdges, bypassKeys),
        known_secret_links: unlockLore ? buildOverrides(secretEdges, secretKeys) : [],
      });
    } finally {
      setSaving(false);
    }
  };

  const handleClear = async () => {
    setSaving(true);
    try {
      await onSave({ clear: true });
    } finally {
      setSaving(false);
    }
  };

  const disabledAll = isLocked || saving;
  const headingLabel =
    unitKind === "solo"
      ? `${unitLabel} — Autonomous Solo Route`
      : `${unitLabel} — Group Route`;

  return (
    <div
      className="movement-plan-editor"
      data-unit-kind={unitKind}
      data-unit-id={unitId}
    >
      <div className="movement-plan-editor-header">
        <span style={{ display: "inline-flex", alignItems: "center", gap: 6, fontWeight: 600, fontSize: "0.78rem" }}>
          <Route size={13} />
          <span>{headingLabel}</span>
        </span>
        {onCancel && (
          <button
            type="button"
            className="btn"
            style={{ padding: "2px 4px" }}
            aria-label="Close route editor"
            onClick={onCancel}
          >
            <X size={13} />
          </button>
        )}
      </div>

      <div className="movement-stops-list">
        {targetIds.map((stopId, idx) => (
          <div key={`${stopId}-${idx}`} className="movement-stop-row">
            <span className="movement-stop-index">{idx + 1}.</span>
            <select
              aria-label={`Stop ${idx + 1} for ${unitLabel}`}
              className="field-select"
              value={stopId}
              disabled={disabledAll}
              onChange={(e) => {
                const val = e.target.value;
                setTargetIds((prev) => prev.map((x, i) => (i === idx ? val : x)));
              }}
              style={{ flex: 1, fontSize: "0.75rem", padding: "4px 6px" }}
            >
              {allowedDestinations.map((loc) => (
                <option key={loc.id} value={loc.id}>
                  {loc.name}
                </option>
              ))}
            </select>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={disabledAll || idx === 0}
              onClick={() => handleMoveStop(idx, -1)}
              aria-label="Move stop up"
              style={{ padding: "3px 5px" }}
            >
              <ArrowUp size={11} />
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={disabledAll || idx === targetIds.length - 1}
              onClick={() => handleMoveStop(idx, 1)}
              aria-label="Move stop down"
              style={{ padding: "3px 5px" }}
            >
              <ArrowDown size={11} />
            </button>
            {targetIds.length > 1 && (
              <button
                type="button"
                className="btn btn-secondary"
                disabled={disabledAll}
                onClick={() =>
                  setTargetIds((prev) => prev.filter((_, i) => i !== idx))
                }
                aria-label="Remove stop"
                style={{ padding: "3px 5px" }}
              >
                <X size={11} />
              </button>
            )}
          </div>
        ))}
      </div>

      <div className="movement-add-stop-row">
        <select
          aria-label={`Add destination for ${unitLabel}`}
          className="field-select"
          value={nextAddStopId}
          disabled={disabledAll || allowedDestinations.length === 0}
          onChange={(e) => setNextAddStopId(e.target.value)}
          style={{ flex: 1, fontSize: "0.75rem", padding: "4px 6px" }}
        >
          {allowedDestinations.map((loc) => (
            <option key={loc.id} value={loc.id}>
              {loc.name}
            </option>
          ))}
        </select>
        <button
          type="button"
          className="btn btn-secondary"
          disabled={disabledAll || !nextAddStopId}
          onClick={handleAddStop}
          style={{ fontSize: "0.73rem", padding: "4px 8px" }}
        >
          <Plus size={12} />
          <span>Add Stop</span>
        </button>
      </div>

      <div className="movement-controls-grid">
        <label className="movement-checkbox-label">
          <input
            type="checkbox"
            checked={loop && uniqueTargetCount >= 2}
            disabled={disabledAll || uniqueTargetCount < 2}
            onChange={(e) => setLoop(e.target.checked)}
          />
          <span>
            Loop patrol{uniqueTargetCount < 2 ? " (needs 2+ distinct stops)" : ""}
          </span>
        </label>

        <label className="movement-number-label">
          <span>Dwell (min):</span>
          <input
            type="number"
            min={0}
            max={10080}
            step={1}
            className="field-input"
            value={dwellMinutes}
            disabled={disabledAll}
            onChange={(e) => setDwellMinutes(Number(e.target.value) || 0)}
            style={{ width: 68, fontSize: "0.74rem", padding: "3px 6px" }}
          />
        </label>

        <label className="movement-number-label">
          <span>Speed (×):</span>
          <input
            type="number"
            min={0.25}
            max={10}
            step={0.25}
            className="field-input"
            value={unitSpeedModifier}
            disabled={disabledAll}
            onChange={(e) => setUnitSpeedModifier(Number(e.target.value) || 1)}
            style={{ width: 64, fontSize: "0.74rem", padding: "3px 6px" }}
          />
        </label>
      </div>

      {blockedEdges.length > 0 && (
        <div className="movement-overrides-box">
          <div style={{ fontSize: "0.71rem", color: "var(--text-secondary)", fontWeight: 600 }}>
            Bypass blocked passages:
          </div>
          <div className="movement-override-chips">
            {blockedEdges.map((e) => {
              const k = `${e.from_location_id}->${e.to_location_id}`;
              const fromName = locNameById[e.from_location_id] || e.from_location_id;
              const toName = locNameById[e.to_location_id] || e.to_location_id;
              return (
                <label key={`${e.id}-${k}`} className="party-checkbox-chip">
                  <input
                    type="checkbox"
                    checked={bypassKeys.has(k)}
                    disabled={disabledAll}
                    onChange={() =>
                      setBypassKeys((prev) => {
                        const nxt = new Set(prev);
                        if (nxt.has(k)) nxt.delete(k);
                        else nxt.add(k);
                        return nxt;
                      })
                    }
                  />
                  <span>
                    {fromName} → {toName}
                  </span>
                </label>
              );
            })}
          </div>
        </div>
      )}

      {unlockLore && secretEdges.length > 0 && (
        <div className="movement-overrides-box">
          <div style={{ fontSize: "0.71rem", color: "var(--accent-amber)", fontWeight: 600 }}>
            [GM] Known secret links:
          </div>
          <div className="movement-override-chips">
            {secretEdges.map((e) => {
              const k = `${e.from_location_id}->${e.to_location_id}`;
              const fromName = locNameById[e.from_location_id] || e.from_location_id;
              const toName = locNameById[e.to_location_id] || e.to_location_id;
              return (
                <label key={`${e.id}-${k}`} className="party-checkbox-chip">
                  <input
                    type="checkbox"
                    checked={secretKeys.has(k)}
                    disabled={disabledAll}
                    onChange={() =>
                      setSecretKeys((prev) => {
                        const nxt = new Set(prev);
                        if (nxt.has(k)) nxt.delete(k);
                        else nxt.add(k);
                        return nxt;
                      })
                    }
                  />
                  <span>
                    {fromName} → {toName}
                  </span>
                </label>
              );
            })}
          </div>
        </div>
      )}

      <div className="movement-editor-actions">
        {existingPlan && (
          <button
            type="button"
            className="btn party-btn-danger-outline"
            disabled={disabledAll}
            onClick={() => void handleClear()}
            style={{ fontSize: "0.73rem", padding: "4px 9px" }}
          >
            Clear Route
          </button>
        )}
        <button
          type="button"
          className="btn btn-primary"
          disabled={disabledAll || targetIds.length === 0}
          onClick={() => void handleSubmit()}
          style={{ fontSize: "0.73rem", padding: "4px 10px" }}
        >
          Save Route
        </button>
      </div>
    </div>
  );
};
