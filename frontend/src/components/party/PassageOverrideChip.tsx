import React, { useEffect, useRef, useState } from "react";
import { ChevronDown, ChevronUp } from "lucide-react";
import type { MovementLinkOverride } from "../../types";
import {
  type PassageOverrideGroup,
  getPassagePairSelectionState,
  togglePassageDirectionOverride,
  togglePassagePairOverride,
} from "../../utils/scheduleHelpers";

export interface PassageOverrideChipProps {
  group: PassageOverrideGroup;
  overrides: readonly MovementLinkOverride[];
  locNameById: Readonly<Record<string, string>>;
  isLocked: boolean;
  tone?: "secret" | "blocked";
  onChangeOverrides: (next: MovementLinkOverride[]) => void;
}

export const PassageOverrideChip: React.FC<PassageOverrideChipProps> = ({
  group,
  overrides,
  locNameById,
  isLocked,
  tone = "blocked",
  onChangeOverrides,
}) => {
  const [popoverOpen, setPopoverOpen] = useState(false);
  const [alignRight, setAlignRight] = useState(false);
  const chipRef = useRef<HTMLDivElement | null>(null);
  const checkboxRef = useRef<HTMLInputElement | null>(null);

  const effectivePopoverOpen = popoverOpen && !isLocked;

  const { forward, reverse } = group;
  const fromName = locNameById[forward.from_location_id] || forward.from_location_id;
  const toName = locNameById[forward.to_location_id] || forward.to_location_id;

  const selectionState = getPassagePairSelectionState(overrides, forward, reverse);
  const isPartial =
    reverse !== null &&
    (selectionState === "forward_only" || selectionState === "reverse_only");
  const isChecked = selectionState === "both";

  useEffect(() => {
    if (checkboxRef.current) {
      checkboxRef.current.indeterminate = isPartial;
    }
  }, [isPartial]);

  useEffect(() => {
    if (!effectivePopoverOpen) return;
    const handlePointerDown = (e: PointerEvent) => {
      if (
        chipRef.current &&
        e.target instanceof Node &&
        !chipRef.current.contains(e.target)
      ) {
        setPopoverOpen(false);
      }
    };
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        setPopoverOpen(false);
      }
    };
    document.addEventListener("pointerdown", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown, true);
    return () => {
      document.removeEventListener("pointerdown", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown, true);
    };
  }, [effectivePopoverOpen]);

  const handleTogglePopover = () => {
    if (isLocked) return;
    setPopoverOpen((prev) => {
      const next = !prev;
      if (next && chipRef.current && typeof window !== "undefined") {
        const rect = chipRef.current.getBoundingClientRect();
        const modal = chipRef.current.closest(".modal-panel, .inspector-panel");
        const boundaryRight = modal
          ? modal.getBoundingClientRect().right
          : window.innerWidth;
        setAlignRight(rect.left + 220 > boundaryRight - 12);
      }
      return next;
    });
  };

  if (!reverse) {
    return (
      <label
        className={`schedule-override-chip schedule-override-chip--${tone}${
          isChecked ? " is-checked" : ""
        }${isLocked ? " is-disabled" : ""}`}
      >
        <input
          type="checkbox"
          className="schedule-override-checkbox"
          checked={isChecked}
          disabled={isLocked}
          onChange={() =>
            onChangeOverrides(togglePassagePairOverride(overrides, forward, null))
          }
        />
        <span>
          {fromName} → {toName}
        </span>
      </label>
    );
  }

  const forwardChecked =
    selectionState === "both" || selectionState === "forward_only";
  const reverseChecked =
    selectionState === "both" || selectionState === "reverse_only";

  const chipLabel =
    selectionState === "forward_only"
      ? `${fromName} → ${toName}`
      : selectionState === "reverse_only"
      ? `${toName} → ${fromName}`
      : `${fromName} ↔ ${toName}`;

  const pairAriaLabel =
    selectionState === "both"
      ? `${fromName} to ${toName} bidirectional override active. Uncheck to clear both directions.`
      : isPartial
      ? `Partial override active (${chipLabel}). Click to enable both directions.`
      : `Enable ${fromName} to ${toName} override in both directions.`;

  return (
    <div
      ref={chipRef}
      className={`schedule-override-split-chip schedule-override-split-chip--${tone}${
        isChecked ? " is-checked" : isPartial ? " is-partial" : ""
      }${isLocked ? " is-disabled" : ""}${
        effectivePopoverOpen ? " has-active-popover" : ""
      }`}
    >
      <label className="schedule-override-split-main">
        <input
          ref={checkboxRef}
          type="checkbox"
          className="schedule-override-checkbox"
          checked={isChecked}
          aria-checked={isPartial ? "mixed" : isChecked}
          aria-label={pairAriaLabel}
          disabled={isLocked}
          onChange={() =>
            onChangeOverrides(togglePassagePairOverride(overrides, forward, reverse))
          }
        />
        <span className="schedule-override-split-label">{chipLabel}</span>
      </label>
      <button
        type="button"
        className="schedule-override-split-expand"
        disabled={isLocked}
        aria-expanded={effectivePopoverOpen}
        aria-haspopup="dialog"
        aria-label={`Choose directions for ${fromName} and ${toName}`}
        title="Choose individual directions"
        onClick={handleTogglePopover}
      >
        {effectivePopoverOpen ? <ChevronUp size={12} /> : <ChevronDown size={12} />}
      </button>

      {effectivePopoverOpen && (
        <div
          role="dialog"
          aria-label={`Directions for ${fromName} and ${toName}`}
          className={`ui-popover schedule-override-popover${
            alignRight ? " schedule-override-popover--align-right" : ""
          }`}
        >
          <div className="schedule-override-popover-header">
            Passage Directions
          </div>
          <label className="schedule-override-popover-row">
            <input
              type="checkbox"
              className="schedule-override-checkbox"
              checked={forwardChecked}
              disabled={isLocked}
              onChange={() =>
                onChangeOverrides(
                  togglePassageDirectionOverride(
                    overrides,
                    forward.from_location_id,
                    forward.to_location_id,
                    true,
                    forward.from_location_id,
                    forward.to_location_id
                  )
                )
              }
            />
            <span>
              {fromName} → {toName}
            </span>
          </label>
          <label className="schedule-override-popover-row">
            <input
              type="checkbox"
              className="schedule-override-checkbox"
              checked={reverseChecked}
              disabled={isLocked}
              onChange={() =>
                onChangeOverrides(
                  togglePassageDirectionOverride(
                    overrides,
                    reverse.from_location_id,
                    reverse.to_location_id,
                    true,
                    forward.from_location_id,
                    forward.to_location_id
                  )
                )
              }
            />
            <span>
              {toName} → {fromName}
            </span>
          </label>
        </div>
      )}
    </div>
  );
};
