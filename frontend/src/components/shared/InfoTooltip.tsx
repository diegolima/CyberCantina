import React, { useState } from "react";
import { Info } from "lucide-react";

export interface InfoTooltipProps {
  text: string;
  label?: string;
  placement?: "top" | "bottom";
  align?: "center" | "left" | "right";
  className?: string;
}

/**
 * Compact inline info icon that reveals explanatory text on hover, focus, or click/tap.
 * Uses type="button" and stops propagation so it can sit inside <label> rows safely.
 */
export const InfoTooltip: React.FC<InfoTooltipProps> = ({
  text,
  label,
  placement = "top",
  align = "center",
  className,
}) => {
  const [open, setOpen] = useState(false);

  return (
    <span
      className={`ui-info-tooltip${className ? ` ${className}` : ""}`}
      data-open={open ? "true" : undefined}
      onBlur={() => setOpen(false)}
    >
      <button
        type="button"
        className="ui-info-tooltip__trigger"
        aria-label={label ?? text}
        aria-expanded={open}
        onClick={(e) => {
          e.preventDefault();
          e.stopPropagation();
          setOpen((prev) => !prev);
        }}
        onKeyDown={(e) => {
          if (e.key === "Escape" && open) {
            e.preventDefault();
            e.stopPropagation();
            setOpen(false);
          }
        }}
      >
        <Info size={13} aria-hidden="true" />
      </button>
      <span
        role="tooltip"
        className={`ui-info-tooltip__bubble ui-info-tooltip__bubble--${placement} ui-info-tooltip__bubble--align-${align}`}
      >
        {text}
      </span>
    </span>
  );
};
