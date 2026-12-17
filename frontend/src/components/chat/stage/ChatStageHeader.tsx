import React from "react";
import {
  ArrowLeftRight,
  Clock,
  MapPin,
  Menu,
  PanelRightClose,
  PanelRightOpen,
} from "lucide-react";
import type { ProseVarietySummary, TurnNodeRecord } from "../../../types";
import { ContextHealthPill } from "../ContextHealthPill";
import { ProseVarietyPill } from "../ProseVarietyPill";
import type { SplitWorldClock } from "../worldClockDisplay";

export interface ChatStageHeaderProps {
  campaignName: string;
  activeLocationName: string;
  collapsedPresenceLabel: string;
  presentCharactersCount: number;
  activeTurnTelemetry: TurnNodeRecord["telemetry"] | null;
  onOpenTelemetry: () => void;
  proseVarietySummary?: ProseVarietySummary | null;
  onOpenProseVariety?: () => void;
  showSidebarToggle: boolean;
  isSidebarOpen: boolean;
  onToggleSidebar?: () => void;
  isInspectorOpen: boolean;
  onToggleInspector?: () => void;
  hasInspectorAttention: boolean;
  clockAdvanceFlash: boolean;
  worldTimestamp: string;
  clockParts: SplitWorldClock | null;
  isBusy: boolean;
  activeTurnDepth: number;
  onOpenStoryTimelines?: () => void;
  activePovName?: string | null;
  isPovDrawerOpen?: boolean;
  onTogglePovDrawer?: () => void;
  isPovSwitchDisabled?: boolean;
}

export const ChatStageHeader: React.FC<ChatStageHeaderProps> = ({
  campaignName,
  activeLocationName,
  collapsedPresenceLabel,
  presentCharactersCount,
  activeTurnTelemetry,
  onOpenTelemetry,
  proseVarietySummary,
  onOpenProseVariety,
  showSidebarToggle,
  isSidebarOpen,
  onToggleSidebar,
  isInspectorOpen,
  onToggleInspector,
  hasInspectorAttention,
  clockAdvanceFlash,
  worldTimestamp,
  clockParts,
  isBusy,
  activeTurnDepth,
  onOpenStoryTimelines,
  activePovName,
  isPovDrawerOpen = false,
  onTogglePovDrawer,
  isPovSwitchDisabled = false,
}) => {
  const showLocationSubline = !isInspectorOpen;
  const headerClassName = [
    "stage-header",
    !onToggleInspector ? "stage-header--no-inspector" : "",
    showLocationSubline ? "stage-header--with-subline" : "",
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <header className={headerClassName}>
      <div className="stage-header-brand">
        {showSidebarToggle && onToggleSidebar && (
          <button
            type="button"
            className={`btn stage-panel-toggle ${isSidebarOpen ? "active" : ""}`}
            onClick={onToggleSidebar}
            aria-expanded={isSidebarOpen}
            aria-controls="app-sidebar-aside"
            aria-label={
              isSidebarOpen
                ? "Close navigation sidebar"
                : "Open navigation sidebar"
            }
            title="Toggle navigation sidebar"
          >
            <Menu size={15} />
          </button>
        )}
        <h1 className="stage-campaign-title" title={campaignName}>
          {campaignName}
        </h1>
      </div>

      <div className="stage-header-controls">
        <ContextHealthPill
          telemetry={activeTurnTelemetry ?? null}
          onClick={onOpenTelemetry}
        />
        {onOpenProseVariety && (
          <ProseVarietyPill
            summary={proseVarietySummary}
            onClick={onOpenProseVariety}
          />
        )}
        <div className="stage-header-badges">
          <div
            className={`stage-clock-cluster${
              clockAdvanceFlash ? " stage-clock-cluster--flash" : ""
            }`}
          >
            <span
              className="stage-clock-time"
              title={`World Clock: ${worldTimestamp}`}
            >
              <Clock
                size={12}
                className="stage-clock-icon"
                aria-hidden="true"
              />
              {clockParts ? (
                <span>
                  {clockParts.datePrefix && (
                    <span className="stage-clock-date">
                      {clockParts.datePrefix}
                    </span>
                  )}
                  {clockParts.hourDigits}
                  <span
                    className={`stage-clock-colon${
                      isBusy ? " stage-clock-colon--blinking" : ""
                    }`}
                  >
                    {clockParts.colon}
                  </span>
                  {clockParts.suffix}
                </span>
              ) : (
                <span>{worldTimestamp}</span>
              )}
            </span>
            <span className="stage-clock-divider" aria-hidden="true" />
            {onOpenStoryTimelines ? (
              <button
                type="button"
                className="stage-turn-btn"
                onClick={onOpenStoryTimelines}
                title={`Open Story & Timelines (Turn #${activeTurnDepth})`}
                aria-label={`Open Story & Timelines (Turn #${activeTurnDepth})`}
              >
                <span className="stage-turn-word">Turn </span>#{activeTurnDepth}
              </button>
            ) : (
              <span className="stage-turn-btn stage-turn-btn--static">
                <span className="stage-turn-word">Turn </span>#{activeTurnDepth}
              </span>
            )}
          </div>
        </div>
        {onTogglePovDrawer && (
          <button
            type="button"
            className={`btn stage-pov-switch-btn ${
              isPovDrawerOpen ? "active" : ""
            }`}
            disabled={isPovSwitchDisabled}
            aria-expanded={isPovDrawerOpen}
            aria-label={
              activePovName
                ? `Switch Viewpoint (currently ${activePovName})`
                : "Switch Viewpoint"
            }
            title={
              activePovName
                ? `Switch Viewpoint · Currently ${activePovName}`
                : "Switch Viewpoint"
            }
            onClick={onTogglePovDrawer}
          >
            <ArrowLeftRight size={13} color="var(--accent-violet)" />
            <span className="stage-pov-switch-label">
              {activePovName || "Switch POV"}
            </span>
          </button>
        )}
      </div>

      {onToggleInspector && (
        <button
          type="button"
          className={`btn stage-panel-toggle stage-inspector-toggle ${
            isInspectorOpen ? "active" : ""
          }`}
          onClick={onToggleInspector}
          aria-expanded={isInspectorOpen}
          aria-controls="live-inspector-aside"
          aria-label={
            isInspectorOpen
              ? "Hide World & Mind Inspector"
              : "Show World & Mind Inspector"
          }
          title={
            isInspectorOpen
              ? "Hide World & Mind Inspector"
              : "Show World & Mind Inspector"
          }
        >
          {isInspectorOpen ? (
            <PanelRightClose size={15} />
          ) : (
            <PanelRightOpen size={15} />
          )}
          {hasInspectorAttention && !isInspectorOpen && (
            <span
              className="stage-attention-dot"
              title="Pending location override staged"
            />
          )}
        </button>
      )}

      {showLocationSubline &&
        (onToggleInspector ? (
          <button
            type="button"
            className="stage-context-subline stage-context-subline--interactive"
            onClick={onToggleInspector}
            aria-controls="live-inspector-aside"
            aria-label={`${activeLocationName}, ${collapsedPresenceLabel}. Open World & Mind Inspector`}
            title={`${activeLocationName} · ${collapsedPresenceLabel} — Open World & Mind Inspector`}
          >
            <span className="stage-context-subline-loc-cell">
              <MapPin
                size={12}
                className="stage-context-subline-icon"
                aria-hidden="true"
              />
              <span className="stage-context-subline-location">
                {activeLocationName}
              </span>
            </span>
            <span className="stage-context-subline-divider" aria-hidden="true" />
            <span
              className={`stage-context-subline-presence${
                presentCharactersCount === 0 ? " is-alone" : ""
              }`}
            >
              {collapsedPresenceLabel}
            </span>
          </button>
        ) : (
          <div
            className="stage-context-subline"
            title={`${activeLocationName} · ${collapsedPresenceLabel}`}
          >
            <span className="stage-context-subline-loc-cell">
              <MapPin
                size={12}
                className="stage-context-subline-icon"
                aria-hidden="true"
              />
              <span className="stage-context-subline-location">
                {activeLocationName}
              </span>
            </span>
            <span className="stage-context-subline-divider" aria-hidden="true" />
            <span
              className={`stage-context-subline-presence${
                presentCharactersCount === 0 ? " is-alone" : ""
              }`}
            >
              {collapsedPresenceLabel}
            </span>
          </div>
        ))}
    </header>
  );
};
