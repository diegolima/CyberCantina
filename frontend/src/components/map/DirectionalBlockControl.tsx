import React from "react";
import { Lock, Unlock } from "lucide-react";
import type { LocationEdge } from "../../types";
import type { EdgePairPatch } from "./mutations/edgeSnapshotOps";

export type DirectionalBlockState =
  | "open"
  | "both"
  | "forward_only"
  | "reverse_only";

export function getDirectionalBlockState(
  primaryBlocked: boolean,
  reciprocalBlocked: boolean | undefined,
  hasReciprocal: boolean
): DirectionalBlockState {
  if (!hasReciprocal) {
    return primaryBlocked ? "both" : "open";
  }
  const rev = Boolean(reciprocalBlocked);
  if (primaryBlocked && rev) return "both";
  if (primaryBlocked && !rev) return "forward_only";
  if (!primaryBlocked && rev) return "reverse_only";
  return "open";
}

interface DirectionalBlockControlProps {
  primary: LocationEdge;
  reciprocal: LocationEdge | null;
  fromName: string;
  toName: string;
  isMutatingLocked: boolean;
  onPatchEdgePair?: (edgeId: string, patch: EdgePairPatch) => void;
}

export const DirectionalBlockControl: React.FC<DirectionalBlockControlProps> = ({
  primary,
  reciprocal,
  fromName,
  toName,
  isMutatingLocked,
  onPatchEdgePair,
}) => {
  const hasReciprocal = reciprocal !== null;
  const activeState = getDirectionalBlockState(
    Boolean(primary.is_blocked),
    reciprocal?.is_blocked,
    hasReciprocal
  );

  const options: ReadonlyArray<{
    id: DirectionalBlockState;
    label: string;
    title: string;
    is_blocked: boolean;
    reciprocal_is_blocked?: boolean;
    disabled?: boolean;
  }> = hasReciprocal
    ? [
        {
          id: "open",
          label: "Open",
          title: "Passable in both directions",
          is_blocked: false,
          reciprocal_is_blocked: false,
        },
        {
          id: "both",
          label: "Blocked Both Ways",
          title: `Blocked in both directions (${fromName} ↔ ${toName})`,
          is_blocked: true,
          reciprocal_is_blocked: true,
        },
        {
          id: "forward_only",
          label: "Blocked A→B Only",
          title: `Blocked entering ${toName} from ${fromName}; open to exit back`,
          is_blocked: true,
          reciprocal_is_blocked: false,
        },
        {
          id: "reverse_only",
          label: "Blocked B→A Only",
          title: `Blocked returning to ${fromName} from ${toName}; open forward`,
          is_blocked: false,
          reciprocal_is_blocked: true,
        },
      ]
    : [
        {
          id: "open",
          label: "Open",
          title: `Passable (${fromName} → ${toName})`,
          is_blocked: false,
        },
        {
          id: "both",
          label: "Blocked",
          title: `Blocked (${fromName} → ${toName})`,
          is_blocked: true,
        },
      ];

  const isAnyBlocked = activeState !== "open";

  return (
    <div className="link-inspector-field" style={{ marginBottom: 4 }}>
      <div className="link-inspector-label-row">
        <span
          className="link-inspector-label"
          style={{ color: isAnyBlocked ? "var(--rose-fg)" : "inherit" }}
        >
          {isAnyBlocked ? <Lock size={11} /> : <Unlock size={11} />}
          {isAnyBlocked ? "Blocked Access" : "Passage Access"}
        </span>
        <span style={{ fontSize: "0.64rem", color: "var(--text-muted)" }}>
          {activeState === "open"
            ? "Open"
            : activeState === "both"
            ? hasReciprocal
              ? "Sealed both ways"
              : "Blocked"
            : activeState === "forward_only"
            ? `${fromName} → ${toName}`
            : `${toName} → ${fromName}`}
        </span>
      </div>

      <div
        role="group"
        aria-label="Blocked link"
        style={{
          display: "grid",
          gridTemplateColumns: hasReciprocal ? "repeat(2, minmax(0, 1fr))" : "repeat(2, minmax(0, 1fr))",
          gap: 5,
        }}
      >
        {options.map((opt) => {
          const isActive = activeState === opt.id;
          const isBlockedOpt = opt.id !== "open";
          return (
            <button
              key={opt.id}
              type="button"
              aria-pressed={isActive}
              title={opt.title}
              disabled={isMutatingLocked || Boolean(opt.disabled)}
              className="btn link-distance-mode-btn"
              style={
                isActive
                  ? isBlockedOpt
                    ? {
                        borderColor: "var(--rose-border)",
                        background: "var(--rose-bg)",
                        color: "var(--rose-fg)",
                      }
                    : {
                        borderColor: "var(--cyan-border)",
                        background: "var(--cyan-bg)",
                        color: "var(--cyan-fg)",
                      }
                  : undefined
              }
              onClick={() => {
                if (isMutatingLocked || opt.disabled) return;
                onPatchEdgePair?.(primary.id, {
                  is_blocked: opt.is_blocked,
                  ...(opt.reciprocal_is_blocked !== undefined
                    ? { reciprocal_is_blocked: opt.reciprocal_is_blocked }
                    : {}),
                });
              }}
            >
              {isBlockedOpt ? <Lock size={10} /> : <Unlock size={10} />}
              <span>{opt.label}</span>
            </button>
          );
        })}
      </div>

      <div className="link-toggle-desc">
        Directional lock: use A→B Only for doors locked from outside, or Both Ways for sealed chambers.
      </div>
    </div>
  );
};
