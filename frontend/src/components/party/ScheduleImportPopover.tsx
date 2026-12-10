import React, { useCallback, useEffect, useRef, useState } from "react";
import { Copy } from "lucide-react";
import type { ScheduleImportCategory } from "../../types";
import type {
  EligibleAppointmentSource,
  EligibleRouteSource,
  EligibleRoutineSource,
} from "../../utils/scheduleImportHelpers";

export interface ScheduleImportPopoverProps {
  category: ScheduleImportCategory;
  disabled?: boolean;
  defaultOpen?: boolean;
  onOpenChange?: (open: boolean) => void;
  routineSources?: readonly EligibleRoutineSource[];
  routeSources?: readonly EligibleRouteSource[];
  appointmentSources?: readonly EligibleAppointmentSource[];
  onSelectRoutine?: (source: EligibleRoutineSource) => void;
  onSelectRoute?: (source: EligibleRouteSource) => void;
  onSelectAppointment?: (
    source: EligibleAppointmentSource,
    appointmentId?: string
  ) => void;
}

const POPOVER_HEADER_BY_CATEGORY: Record<ScheduleImportCategory, string> = {
  appointments: "Copy appointments from…",
  routine: "Copy routine from…",
  route: "Copy route from…",
};

export const ScheduleImportPopover: React.FC<ScheduleImportPopoverProps> = ({
  category,
  disabled = false,
  defaultOpen = false,
  onOpenChange,
  routineSources = [],
  routeSources = [],
  appointmentSources = [],
  onSelectRoutine,
  onSelectRoute,
  onSelectAppointment,
}) => {
  const [open, setOpen] = useState<boolean>(defaultOpen);
  const anchorRef = useRef<HTMLDivElement | null>(null);
  const onOpenChangeRef = useRef(onOpenChange);
  onOpenChangeRef.current = onOpenChange;

  const setOpenWithNotify = useCallback((next: boolean) => {
    setOpen(next);
    onOpenChangeRef.current?.(next);
  }, []);

  const closePopover = useCallback(() => {
    setOpenWithNotify(false);
  }, [setOpenWithNotify]);

  useEffect(() => {
    if (!disabled) return;
    setOpen((prev) => {
      if (!prev) return prev;
      onOpenChangeRef.current?.(false);
      return false;
    });
  }, [disabled]);

  useEffect(() => {
    return () => {
      onOpenChangeRef.current?.(false);
    };
  }, []);

  useEffect(() => {
    if (!open) return;
    const handleMouseDown = (e: MouseEvent) => {
      if (anchorRef.current && !anchorRef.current.contains(e.target as Node)) {
        closePopover();
      }
    };
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        closePopover();
      }
    };
    document.addEventListener("mousedown", handleMouseDown);
    document.addEventListener("keydown", handleKeyDown, true);
    return () => {
      document.removeEventListener("mousedown", handleMouseDown);
      document.removeEventListener("keydown", handleKeyDown, true);
    };
  }, [open, closePopover]);

  const headerLabel = POPOVER_HEADER_BY_CATEGORY[category];

  return (
    <div className="schedule-import-anchor" ref={anchorRef}>
      <button
        type="button"
        className="btn btn-secondary btn-sm"
        disabled={disabled}
        aria-haspopup="menu"
        aria-expanded={open}
        title={headerLabel}
        onClick={() => setOpenWithNotify(!open)}
      >
        <Copy size={12} />
        <span>Import</span>
      </button>

      {open && (
        <div
          className="ui-popover schedule-import-popover"
          role="menu"
          aria-label={headerLabel}
        >
          <div className="schedule-import-header">{headerLabel}</div>
          <div className="schedule-import-list">
            {category === "routine" &&
              routineSources.map((src) => (
                <button
                  key={src.sourceKey}
                  type="button"
                  role="menuitem"
                  className="schedule-import-row"
                  onClick={() => {
                    onSelectRoutine?.(src);
                    closePopover();
                  }}
                >
                  <div className="schedule-import-row-title">
                    <span className="schedule-import-unit-name">{src.unitName}</span>
                    {src.unitKind === "party" && (
                      <span className="ui-pill ui-pill--xs ui-pill--cyan">Party</span>
                    )}
                    {src.isPausedInParty && (
                      <span className="ui-pill ui-pill--xs ui-pill--amber">Paused</span>
                    )}
                  </div>
                  <span className="schedule-import-summary">{src.summary}</span>
                </button>
              ))}

            {category === "route" &&
              routeSources.map((src) => (
                <button
                  key={src.sourceKey}
                  type="button"
                  role="menuitem"
                  className="schedule-import-row"
                  onClick={() => {
                    onSelectRoute?.(src);
                    closePopover();
                  }}
                >
                  <div className="schedule-import-row-title">
                    <span className="schedule-import-unit-name">{src.unitName}</span>
                    {src.unitKind === "party" && (
                      <span className="ui-pill ui-pill--xs ui-pill--cyan">Party</span>
                    )}
                    {src.isPausedInParty && (
                      <span className="ui-pill ui-pill--xs ui-pill--amber">Paused</span>
                    )}
                  </div>
                  <span className="schedule-import-summary">{src.summary}</span>
                </button>
              ))}

            {category === "appointments" &&
              appointmentSources.map((src) => (
                <div key={src.sourceKey} className="schedule-import-appt-group">
                  <div className="schedule-import-appt-header">
                    <div className="schedule-import-row-title">
                      <span className="schedule-import-unit-name">{src.unitName}</span>
                      {src.unitKind === "party" && (
                        <span className="ui-pill ui-pill--xs ui-pill--cyan">Party</span>
                      )}
                      {src.isPausedInParty && (
                        <span className="ui-pill ui-pill--xs ui-pill--amber">Paused</span>
                      )}
                    </div>
                    {src.importableCount >= 2 && (
                      <button
                        type="button"
                        role="menuitem"
                        className="btn btn-secondary btn-sm schedule-import-all-btn"
                        onClick={() => {
                          onSelectAppointment?.(src);
                          closePopover();
                        }}
                      >
                        All ({src.importableCount})
                      </button>
                    )}
                  </div>

                  {src.options.map((opt) => (
                    <button
                      key={opt.appointment.id}
                      type="button"
                      role="menuitem"
                      disabled={opt.alreadyScheduled}
                      className={`schedule-import-appt-item${
                        opt.alreadyScheduled ? " is-disabled" : ""
                      }`}
                      onClick={() => {
                        if (opt.alreadyScheduled) return;
                        onSelectAppointment?.(src, opt.appointment.id);
                        closePopover();
                      }}
                    >
                      <div className="schedule-import-appt-meta">
                        <span>{opt.appointment.scheduled_arrival_at}</span>
                        <span>·</span>
                        <span>{opt.locationName}</span>
                        {opt.alreadyScheduled && (
                          <span className="schedule-import-scheduled-tag">
                            Already scheduled
                          </span>
                        )}
                      </div>
                      {opt.appointment.label && (
                        <span className="schedule-import-summary">
                          {opt.appointment.label}
                        </span>
                      )}
                    </button>
                  ))}
                </div>
              ))}
          </div>
        </div>
      )}
    </div>
  );
};
