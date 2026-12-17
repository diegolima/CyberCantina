import React, { useMemo, useState } from "react";
import { ChevronDown, ChevronRight, KeyRound, Lock, Unlock } from "lucide-react";
import type { LocationEdge, LocationNode, MovementLinkOverride } from "../../types";
import { buildRevealedEdgeSetAndPairs, isMovementEdgeRevealed } from "../../utils/movementHelpers";
import { groupPassageOverridePairs } from "../../utils/scheduleHelpers";
import {
  resolveEffectiveEdgeBlocked,
  type AccessCapableItem,
} from "../../utils/spatialAccessHelpers";
import { PassageOverrideChip } from "./PassageOverrideChip";

export interface TravelSettingsPanelProps {
  speedInput: string;
  onChangeSpeed: (val: string) => void;
  onBlurSpeed: () => void;
  edges: LocationEdge[];
  locations: LocationNode[];
  allowedLocationIds?: Set<string>;
  revealedEdgeIds?: string[];
  edgeBlockOverrides?: Readonly<Record<string, boolean>> | null;
  unitKeyItems?: readonly AccessCapableItem[];
  unlockLore: boolean;
  knownSecretLinks: MovementLinkOverride[];
  bypassBlockedLinks: MovementLinkOverride[];
  onChangeKnownSecretLinks: (next: MovementLinkOverride[]) => void;
  onChangeBypassBlockedLinks: (next: MovementLinkOverride[]) => void;
  isLocked: boolean;
  defaultExpanded?: boolean;
}

export const TravelSettingsPanel: React.FC<TravelSettingsPanelProps> = ({
  speedInput,
  onChangeSpeed,
  onBlurSpeed,
  edges,
  locations,
  allowedLocationIds,
  revealedEdgeIds = [],
  edgeBlockOverrides,
  unitKeyItems = [],
  unlockLore,
  knownSecretLinks,
  bypassBlockedLinks,
  onChangeKnownSecretLinks,
  onChangeBypassBlockedLinks,
  isLocked,
  defaultExpanded = false,
}) => {
  const [expanded, setExpanded] = useState(defaultExpanded);

  const locNameById = useMemo(() => {
    const map: Record<string, string> = {};
    for (const l of locations) map[l.id] = l.name;
    return map;
  }, [locations]);

  const secretGroups = useMemo(() => {
    const secretEdges = unlockLore ? edges.filter((e) => e.is_secret) : [];
    return groupPassageOverridePairs(secretEdges);
  }, [edges, unlockLore]);

  const blockedGroups = useMemo(() => {
    const rawBlocked = edges.filter((e) =>
      resolveEffectiveEdgeBlocked(
        e.from_location_id,
        e.to_location_id,
        Boolean(e.is_blocked),
        edgeBlockOverrides
      )
    );
    const eligibleBlocked = unlockLore
      ? rawBlocked
      : (() => {
          const { revealedIds, revealedPairs } = buildRevealedEdgeSetAndPairs(
            edges,
            revealedEdgeIds
          );
          return rawBlocked.filter(
            (e) =>
              isMovementEdgeRevealed(e, revealedIds, revealedPairs) &&
              (!allowedLocationIds ||
                (allowedLocationIds.has(e.from_location_id) &&
                  allowedLocationIds.has(e.to_location_id)))
          );
        })();
    return groupPassageOverridePairs(eligibleBlocked);
  }, [edges, unlockLore, revealedEdgeIds, allowedLocationIds, edgeBlockOverrides]);

  const visibleKeyGrants = useMemo(() => {
    if (!unitKeyItems || unitKeyItems.length === 0) return [];
    const { revealedIds, revealedPairs } = buildRevealedEdgeSetAndPairs(edges, revealedEdgeIds);
    const out: Array<{ itemName: string; label: string }> = [];
    for (const item of unitKeyItems) {
      for (const ov of item.unlocks_links ?? []) {
        if (!unlockLore) {
          const matching = edges.filter(
            (e) =>
              (e.from_location_id === ov.from_location_id &&
                e.to_location_id === ov.to_location_id) ||
              (ov.bidirectional !== false &&
                e.from_location_id === ov.to_location_id &&
                e.to_location_id === ov.from_location_id)
          );
          if (
            matching.length === 0 ||
            !matching.every(
              (e) =>
                isMovementEdgeRevealed(e, revealedIds, revealedPairs) &&
                (!allowedLocationIds ||
                  (allowedLocationIds.has(e.from_location_id) &&
                    allowedLocationIds.has(e.to_location_id)))
            )
          ) {
            continue;
          }
        }
        const fromName = locNameById[ov.from_location_id] || ov.from_location_id;
        const toName = locNameById[ov.to_location_id] || ov.to_location_id;
        out.push({
          itemName: item.name,
          label: `${fromName} ${ov.bidirectional !== false ? "↔" : "→"} ${toName}`,
        });
      }
    }
    return out;
  }, [unitKeyItems, edges, revealedEdgeIds, unlockLore, allowedLocationIds, locNameById]);

  const activeOverrideCount = knownSecretLinks.length + bypassBlockedLinks.length;

  return (
    <div className="schedule-settings-accordion">
      <button
        type="button"
        className="schedule-settings-toggle"
        aria-expanded={expanded}
        onClick={() => setExpanded((prev) => !prev)}
      >
        {expanded ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
        <span>Travel &amp; Passage Settings</span>
        <span className="schedule-settings-summary">
          Pace {speedInput || "1"}×
          {activeOverrideCount > 0 ? ` · ${activeOverrideCount} overrides` : ""}
        </span>
      </button>

      {expanded && (
        <div className="schedule-settings-body">
          <div className="schedule-pace-row">
            <label className="movement-number-label">
              <span>Unit Pace Multiplier (0.25× – 10×):</span>
              <input
                type="number"
                min={0.25}
                max={10}
                step={0.25}
                className="field-input schedule-pace-input"
                value={speedInput}
                disabled={isLocked}
                onChange={(e) => onChangeSpeed(e.target.value)}
                onBlur={onBlurSpeed}
              />
            </label>
          </div>

          {secretGroups.length > 0 && (
            <div className="schedule-overrides-group">
              <div className="schedule-overrides-heading">
                <Lock size={11} /> Known Secret Passages (GM Override)
              </div>
              <div className="schedule-overrides-chips">
                {secretGroups.map((group) => (
                  <PassageOverrideChip
                    key={group.key}
                    group={group}
                    overrides={knownSecretLinks}
                    locNameById={locNameById}
                    isLocked={isLocked}
                    tone="secret"
                    onChangeOverrides={onChangeKnownSecretLinks}
                  />
                ))}
              </div>
            </div>
          )}

          {blockedGroups.length > 0 && (
            <div className="schedule-overrides-group">
              <div className="schedule-overrides-heading">
                <Unlock size={11} /> Bypass Blocked Passages
              </div>
              <div className="schedule-overrides-chips">
                {blockedGroups.map((group) => (
                  <PassageOverrideChip
                    key={group.key}
                    group={group}
                    overrides={bypassBlockedLinks}
                    locNameById={locNameById}
                    isLocked={isLocked}
                    tone="blocked"
                    onChangeOverrides={onChangeBypassBlockedLinks}
                  />
                ))}
              </div>
            </div>
          )}

          {visibleKeyGrants.length > 0 && (
            <div className="schedule-overrides-group">
              <div className="schedule-overrides-heading">
                <KeyRound size={11} /> Key / Pass Access (Held Items)
              </div>
              <div className="schedule-overrides-chips">
                {visibleKeyGrants.map((grant, idx) => (
                  <span
                    key={`${grant.itemName}-${grant.label}-${idx}`}
                    className="schedule-override-chip schedule-override-chip--key"
                  >
                    <KeyRound size={10} />
                    <span>
                      <strong>{grant.itemName}</strong>: {grant.label}
                    </span>
                  </span>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
