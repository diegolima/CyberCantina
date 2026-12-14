import React, { useState } from "react";
import { CalendarClock, Loader2, Sparkles, Trash2 } from "lucide-react";
import type {
  LocationEdge,
  LocationNode,
  MovementLinkOverride,
  RoutineEntry,
} from "../../types";
import type { EligibleRoutineSource } from "../../utils/scheduleImportHelpers";
import type { AccessCapableItem } from "../../utils/spatialAccessHelpers";
import { RoutineStopsEditor } from "./RoutineStopsEditor";
import { ScheduleImportPopover } from "./ScheduleImportPopover";

export interface ScheduleRoutineSectionProps {
  unitKey?: string;
  unitLabel: string;
  entries: RoutineEntry[];
  speedInput: string;
  clockParseable: boolean;
  locations: LocationNode[];
  edges: LocationEdge[];
  currentLocationId: string;
  bypassBlockedLinks: MovementLinkOverride[];
  knownSecretLinks: MovementLinkOverride[];
  edgeBlockOverrides?: Readonly<Record<string, boolean>> | null;
  unitKeyItems?: readonly AccessCapableItem[];
  isLocked: boolean;
  suggesting: boolean;
  hasSecretRedactedStops: boolean;
  importSources?: readonly EligibleRoutineSource[];
  onChangeEntries: (next: RoutineEntry[]) => void;
  onChangeSpeed: (raw: string) => void;
  onBlurSpeed: () => void;
  onPickLocation: (initialLocId: string, onSelect: (locId: string) => void) => void;
  onSuggestRoutine?: () => void;
  onImportRoutine?: (source: EligibleRoutineSource) => void;
}

export const ScheduleRoutineSection: React.FC<ScheduleRoutineSectionProps> = ({
  unitKey,
  unitLabel,
  entries,
  speedInput,
  clockParseable,
  locations,
  edges,
  currentLocationId,
  bypassBlockedLinks,
  knownSecretLinks,
  edgeBlockOverrides,
  unitKeyItems,
  isLocked,
  suggesting,
  hasSecretRedactedStops,
  importSources = [],
  onChangeEntries,
  onChangeSpeed,
  onBlurSpeed,
  onPickLocation,
  onSuggestRoutine,
  onImportRoutine,
}) => {
  const [importOpen, setImportOpen] = useState(false);

  const canShowImport =
    clockParseable &&
    entries.length === 0 &&
    importSources.length > 0 &&
    Boolean(onImportRoutine);

  return (
    <section
      className={`schedule-section${importOpen ? " has-active-popover" : ""}`}
      aria-label={`Routine for ${unitLabel}`}
    >
      <div className="schedule-section-header">
        <div className="schedule-section-title-group">
          <CalendarClock size={14} />
          <h4>Routine</h4>
          <span className="schedule-section-subtitle">
            {clockParseable
              ? "Daily & weekday checkpoints · resumes automatically after any Route"
              : "Requires a YYYY-MM-DD HH:MM world clock"}
          </span>
        </div>
        <div className="schedule-section-actions">
          {canShowImport && (
            <ScheduleImportPopover
              category="routine"
              disabled={isLocked}
              routineSources={importSources}
              onOpenChange={setImportOpen}
              onSelectRoutine={onImportRoutine}
            />
          )}
          {onSuggestRoutine && clockParseable && (
            <button
              type="button"
              className="btn btn-ai-assist btn-sm"
              disabled={isLocked || suggesting || locations.length === 0}
              onClick={onSuggestRoutine}
              title="Suggest daily routine with AI"
            >
              {suggesting ? <Loader2 size={12} className="spin" /> : <Sparkles size={12} />}
              <span>Suggest</span>
            </button>
          )}
          {entries.length > 0 && (
            <button
              type="button"
              className="btn btn-secondary btn-sm btn-danger-subtle"
              disabled={isLocked}
              onClick={() => onChangeEntries([])}
              title="Clear all routine stops"
              aria-label={`Clear all routine stops for ${unitLabel}`}
            >
              <Trash2 size={11} />
              <span>Clear Routine</span>
            </button>
          )}
        </div>
      </div>

      {clockParseable ? (
        <RoutineStopsEditor
          unitKey={unitKey}
          unitLabel={unitLabel}
          entries={entries}
          speedInput={speedInput}
          onChangeEntries={onChangeEntries}
          onChangeSpeed={onChangeSpeed}
          onBlurSpeed={onBlurSpeed}
          locations={locations}
          edges={edges}
          startLocationId={currentLocationId}
          bypassBlockedLinks={bypassBlockedLinks}
          knownSecretLinks={knownSecretLinks}
          edgeBlockOverrides={edgeBlockOverrides}
          unitKeyItems={unitKeyItems}
          disabled={isLocked}
          allowEmpty={true}
          hideSpeedControl={true}
          hasSecretRedactedStops={hasSecretRedactedStops}
          onPickLocation={onPickLocation}
        />
      ) : (
        <p className="muted" style={{ margin: "4px 0 0", fontSize: "0.75rem" }}>
          Daily clock routines are disabled on custom non-timestamp calendars. Use ordered Route stops below.
        </p>
      )}
    </section>
  );
};
