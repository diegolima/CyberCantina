import React from "react";
import {
  AlertTriangle,
  AtSign,
  ChevronDown,
  Clock,
  Compass,
  Eye,
  KeyRound,
  ListChecks,
  Lock,
  Search,
  Send,
  Signpost,
  Sparkles,
  Square,
  Unlock,
  Zap,
} from "lucide-react";
import {
  ActiveSlashCommand,
  CampaignRoutingMode,
  CharacterRecord,
  ComposerPopoverId,
  ComposerTrayId,
  DiceMode,
  FastMoveComposerProps,
  MechanicsTopicId,
  ModelRoutingConfig,
  NarrativeMode,
  NeighborLocationView,
  TurnNodeRecord,
} from "../../../types";
import { GM_NAME } from "../../../utils/gmMentions";
import {
  formatDistanceCompact,
  formatExitTravelPhrase,
} from "../../../utils/spatialDistance";
import {
  extractActivePlayerPartyAccessContext,
  resolvePlayerMapEdgeAccess,
} from "../../../utils/spatialAccessHelpers";
import type { ChatComposerGmProps } from "./composerHelpers";
import { ComposerRoutingAndSubmitControls } from "./ComposerRoutingAndSubmitControls";

export interface ComposerFooterControlsProps {
  isGmActive: boolean;
  gmMode?: ChatComposerGmProps;
  narratorBtnRef: React.RefObject<HTMLButtonElement>;
  exitsBtnRef: React.RefObject<HTMLButtonElement>;
  activePopover: ComposerPopoverId;
  setActivePopover: React.Dispatch<React.SetStateAction<ComposerPopoverId>>;
  activeTray: ComposerTrayId;
  setActiveTray: React.Dispatch<React.SetStateAction<ComposerTrayId>>;
  onOpenGmTalk?: () => void;
  handleInvokeNarrator: (
    mode: NarrativeMode,
    customText?: string,
    elapsedMinutes?: number,
    proseGuidance?: string | null,
    targetWorldTimestamp?: string | null
  ) => void;
  handleInvokeSearch?: (focus?: string) => void;
  searchCooldownRemaining: number;
  isGmMode: boolean;
  isBusy: boolean;
  editingTurn: TurnNodeRecord | null;
  neighborLocations: NeighborLocationView[];
  handleQuickExit: (nb: NeighborLocationView) => void;
  onOpenTravelPicker?: () => void;
  fastMove?: FastMoveComposerProps;
  presentCharacters: CharacterRecord[];
  totalStagedOptionsCount: number;
  showRouteControls: boolean;
  routeMenuOpen: boolean;
  setRouteMenuOpen: React.Dispatch<React.SetStateAction<boolean>>;
  campaignRoutingMode: CampaignRoutingMode;
  pinnedRoutingRuleId?: string | null;
  nextTurnRouteOverride?: string | null;
  enabledRoutingRules: ModelRoutingConfig["rules"];
  onChangeCampaignRoutingMode?: (
    mode: CampaignRoutingMode,
    pinnedRuleId?: string | null
  ) => Promise<void> | void;
  onNextTurnRouteOverrideChange?: (ruleId: string | null) => void;
  diceMode: DiceMode;
  setDiceMode: React.Dispatch<React.SetStateAction<DiceMode>>;
  diceOverride: string;
  setDiceOverride: React.Dispatch<React.SetStateAction<string>>;
  hasActiveGates: boolean;
  onOpenMechanicsHelp?: (topicId: MechanicsTopicId) => void;
  handleCancelEdit: () => void;
  isStreaming: boolean;
  isPhase4Running: boolean;
  onStopTurn?: () => void;
  slashHardError: string | null;
  partySlashWarning: string | null;
  inputText: string;
  activeSlash: ActiveSlashCommand | null;
  onOpenProseGuidance?: () => void;
}

export const ComposerFooterControls: React.FC<ComposerFooterControlsProps> = ({
  isGmActive,
  gmMode,
  narratorBtnRef,
  exitsBtnRef,
  activePopover,
  setActivePopover,
  activeTray,
  setActiveTray,
  onOpenGmTalk,
  handleInvokeNarrator,
  handleInvokeSearch,
  searchCooldownRemaining,
  isGmMode,
  isBusy,
  editingTurn,
  neighborLocations,
  handleQuickExit,
  onOpenTravelPicker,
  fastMove,
  presentCharacters,
  totalStagedOptionsCount,
  showRouteControls,
  routeMenuOpen,
  setRouteMenuOpen,
  campaignRoutingMode,
  pinnedRoutingRuleId,
  nextTurnRouteOverride,
  enabledRoutingRules,
  onChangeCampaignRoutingMode,
  onNextTurnRouteOverrideChange,
  diceMode,
  setDiceMode,
  diceOverride,
  setDiceOverride,
  hasActiveGates,
  onOpenMechanicsHelp,
  handleCancelEdit,
  isStreaming,
  isPhase4Running,
  onStopTurn,
  slashHardError,
  partySlashWarning,
  inputText,
  activeSlash,
  onOpenProseGuidance,
}) => {
  if (isGmActive && gmMode) {
    return (
      <div className="composer-footer composer-footer--gm">
        <div className="composer-footer-left">
          <button
            type="button"
            className="btn composer-action-btn gm-talk-trigger-btn gm-talk-trigger-btn--active"
            aria-pressed="true"
            aria-label="Minimize GM Talk"
            onClick={gmMode.onToggleOpen}
            title="Minimize GM Talk and return to story composer (Esc)"
          >
            <Compass size={12} color="var(--accent-violet)" />
            <span className="composer-action-label">GM Talk</span>
          </button>

          <button
            type="button"
            className="btn composer-action-btn gm-browse-btn"
            aria-label="Browse mentions with @"
            onMouseDown={(e) => e.preventDefault()}
            onClick={gmMode.onInsertAtTrigger}
            title="Browse Characters, Lore, Locations, Containers, or Turns [@]"
          >
            <AtSign size={12} color="var(--accent-violet)" />
            <span>Browse @</span>
          </button>
        </div>

        <div className="composer-footer-right">
          <button
            type="button"
            className="btn composer-action-btn gm-minimize-btn"
            aria-label="Minimize GM Talk"
            onClick={gmMode.onMinimize}
            title="Minimize GM Talk (Esc)"
          >
            <ChevronDown size={13} />
            <span className="composer-action-label">Minimize</span>
          </button>

          {gmMode.isStreaming ? (
            <button
              key="gm-stop"
              type="button"
              className="btn gm-stop-btn"
              onClick={(e) => {
                e.preventDefault();
                e.stopPropagation();
                gmMode.onStop();
              }}
              title="Stop Neuromancer reply"
            >
              <Square size={12} />
              <span>Stop</span>
            </button>
          ) : (
            <button
              key="gm-send"
              type="submit"
              className="btn gm-send-btn"
              disabled={!gmMode.draftText.trim() || gmMode.isCampaignStreaming}
              title={`Send OOC question to ${GM_NAME} (Enter)`}
            >
              <Send size={13} />
              <span>Ask GM</span>
            </button>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="composer-footer">
      <div className="composer-footer-left">
        {/* GM Talk Button (immediately left of Narrator) */}
        <button
          type="button"
          className="btn composer-action-btn gm-talk-trigger-btn"
          aria-pressed="false"
          aria-label="GM Talk"
          onClick={() => {
            setActivePopover("none");
            if (gmMode) {
              gmMode.onToggleOpen();
            } else {
              onOpenGmTalk?.();
            }
          }}
          title={
            gmMode?.isStreaming
              ? `${GM_NAME} is replying… click to reopen GM Talk [/gm]`
              : `Talk to ${GM_NAME} (GM) — Discuss world lore, state, and past turns out of character [/gm]`
          }
        >
          <Compass size={12} color="var(--accent-violet)" />
          <span className="composer-action-label">GM Talk</span>
          {gmMode?.isStreaming && (
            <span
              className="gm-talk-streaming-dot"
              aria-label="GM reply streaming"
            />
          )}
        </button>

        {/* Narrator Dropdown Trigger & Popover */}
        <div className="composer-popover-anchor">
          <button
            ref={narratorBtnRef}
            type="button"
            aria-haspopup="menu"
            aria-expanded={activePopover === "narrator"}
            aria-label="Narrator actions"
            className={`btn composer-action-btn ${
              activePopover === "narrator" ? "active" : ""
            }`}
            onClick={() =>
              setActivePopover((prev) =>
                prev === "narrator" ? "none" : "narrator"
              )
            }
            title="Narrator actions (Look Around, Pass Time, Complication, Custom Directive)"
          >
            <Eye size={12} color="var(--accent-cyan)" />
            <span className="composer-action-label">Narrator</span>
            <ChevronDown
              size={11}
              className="composer-action-caret"
              style={{ opacity: 0.7 }}
            />
          </button>

          {activePopover === "narrator" && (
            <div className="composer-flyout-menu" role="menu">
              <button
                type="button"
                role="menuitem"
                className="composer-flyout-item"
                onClick={() => handleInvokeNarrator("describe")}
              >
                <Eye size={13} color="var(--accent-cyan)" />
                <div className="composer-flyout-item-text">
                  <strong>Look Around</strong>
                  <span>Sensory description of current scene [/look]</span>
                </div>
              </button>
              <button
                type="button"
                role="menuitem"
                className="composer-flyout-item"
                onClick={() => {
                  setActivePopover("none");
                  setActiveTray("pass_time");
                }}
              >
                <Clock size={13} color="var(--accent-amber)" />
                <div className="composer-flyout-item-text">
                  <strong>Pass Time...</strong>
                  <span>Advance in-game clock without action [/wait]</span>
                </div>
              </button>
              <button
                type="button"
                role="menuitem"
                className="composer-flyout-item"
                onClick={() => handleInvokeNarrator("complication")}
              >
                <AlertTriangle size={13} color="var(--accent-rose)" />
                <div className="composer-flyout-item-text">
                  <strong>Complication</strong>
                  <span>Introduce unexpected external event [/event]</span>
                </div>
              </button>
              <button
                type="button"
                role="menuitem"
                className="composer-flyout-item"
                onClick={() => {
                  setActivePopover("none");
                  setActiveTray("custom_directive");
                }}
              >
                <Sparkles size={13} color="var(--accent-amber)" />
                <div className="composer-flyout-item-text">
                  <strong>Custom Directive...</strong>
                  <span>Direct narrator with custom guidance [/narrate]</span>
                </div>
              </button>
              <div className="composer-flyout-divider" role="separator" />
              <button
                type="button"
                role="menuitem"
                className="composer-flyout-item"
                onClick={() => {
                  setActivePopover("none");
                  onOpenProseGuidance?.();
                }}
              >
                <Sparkles size={13} color="var(--amber-fg)" />
                <div className="composer-flyout-item-text">
                  <strong>Prose Guidance (Next Turn)…</strong>
                  <span>Steer prose style or variety [@narrator]</span>
                </div>
              </button>
            </div>
          )}
        </div>

        {/* Dedicated Room Search Button */}
        {handleInvokeSearch && (
          <button
            type="button"
            aria-label="Search Room"
            className="btn composer-action-btn"
            disabled={
              isBusy || Boolean(editingTurn) || searchCooldownRemaining > 0
            }
            onClick={() => handleInvokeSearch()}
            title={
              searchCooldownRemaining > 0
                ? `Search on cooldown in this room (${searchCooldownRemaining} turn${
                    searchCooldownRemaining === 1 ? "" : "s"
                  } remaining)`
                : isGmMode
                ? "Search the current room for hidden props & secrets [/search] (GM Mode bypasses cooldown)"
                : "Search the current room for hidden props & secrets (DC 12) [/search]"
            }
          >
            <Search size={12} color="var(--accent-amber)" />
            <span className="composer-action-label">Search</span>
            {searchCooldownRemaining > 0 && (
              <span className="composer-count-badge composer-count-badge--muted">
                {searchCooldownRemaining}t
              </span>
            )}
          </button>
        )}

        {/* Quick Exits Dropdown Trigger & Popover */}
        <div className="composer-popover-anchor">
          <button
            ref={exitsBtnRef}
            type="button"
            aria-haspopup="menu"
            aria-expanded={activePopover === "exits"}
            aria-label={`Exits (${neighborLocations.length})`}
            className={`btn composer-action-btn ${
              activePopover === "exits" ? "active" : ""
            }`}
            disabled={neighborLocations.length === 0}
            onClick={() =>
              setActivePopover((prev) => (prev === "exits" ? "none" : "exits"))
            }
            title="Immediate exits from this location"
          >
            <Signpost size={12} color="var(--accent-cyan)" />
            <span className="composer-action-label">
              Exits
              <span className="composer-exits-count">
                {" "}
                ({neighborLocations.length})
              </span>
            </span>
            <ChevronDown
              size={11}
              className="composer-action-caret"
              style={{ opacity: 0.7 }}
            />
          </button>

          {activePopover === "exits" && neighborLocations.length > 0 && (
            <div className="composer-flyout-menu exits-menu" role="menu">
              <div className="composer-flyout-header exits-flyout-header">
                <span className="exits-flyout-title">
                  <Signpost size={11} />
                  <span>Connected Paths (Click to Travel)</span>
                </span>
                {fastMove && (
                  <button
                    type="button"
                    role="switch"
                    aria-checked={fastMove.enabled}
                    className={`exits-fast-move-toggle ${
                      fastMove.enabled ? "exits-fast-move-toggle--on" : ""
                    }`}
                    onClick={fastMove.onToggle}
                    title="Skip narration when clicking visited, accessible, empty exits"
                  >
                    <Zap size={10} />
                    <span>Fast Move</span>
                  </button>
                )}
              </div>
              {onOpenTravelPicker && (
                <button
                  type="button"
                  role="menuitem"
                  className="composer-flyout-item exits-travel-to-item"
                  disabled={isBusy || Boolean(fastMove?.travelToDisabled)}
                  title={
                    fastMove?.travelToDisabled
                      ? (fastMove.travelToDisabledReason ?? "Fast travel unavailable")
                      : "Pick any visited location on the map to fast travel"
                  }
                  onClick={() => onOpenTravelPicker()}
                >
                  <Signpost size={13} className="exits-travel-to-icon" />
                  <div className="composer-flyout-item-text">
                    <strong>Travel to…</strong>
                    <span>
                      {fastMove?.travelToDisabled
                        ? (fastMove.travelToDisabledReason ?? "Unavailable from here")
                        : "Pick any visited destination on map"}
                    </span>
                  </div>
                </button>
              )}
              {(() => {
                const travelBundle = fastMove?.travelBundle;
                const exitAccessContext = travelBundle
                  ? extractActivePlayerPartyAccessContext({
                      edgeBlockOverrides:
                        travelBundle.current_world_snapshot?.edge_block_overrides,
                      parties: travelBundle.current_world_snapshot?.parties,
                      characterStates: travelBundle.character_states,
                      personaTurnState: travelBundle.current_persona_turn_state,
                      personaSnapshot: travelBundle.campaign.persona_snapshot,
                      activeLocationId: travelBundle.active_location.id,
                      campaign: travelBundle.campaign,
                    })
                  : null;
                return neighborLocations.map((nb) => {
                  const isFastEligible = Boolean(
                    fastMove?.enabled && fastMove.eligibleEdgeIds.has(nb.edge_id)
                  );
                  const access =
                    travelBundle && exitAccessContext
                      ? resolvePlayerMapEdgeAccess({
                          fromLocationId: travelBundle.active_location.id,
                          toLocationId: nb.destination.id,
                          baseIsBlocked: Boolean(nb.is_blocked),
                          edgeBlockOverrides: exitAccessContext.edgeBlockOverrides,
                          playerItems: exitAccessContext.playerItems,
                          playerBypassLinks:
                            exitAccessContext.playerBypassBlockedLinks,
                          activePartyEscortItems:
                            exitAccessContext.activePartyEscortItems,
                          activePartyEscortBypassLinks:
                            exitAccessContext.activePartyEscortBypassLinks,
                        })
                      : null;
                  const accessStatus =
                    access?.status ?? (nb.is_blocked ? "blocked" : "open");
                  const isAccessibleViaGrant =
                    accessStatus === "accessible_item" ||
                    accessStatus === "accessible_clearance" ||
                    accessStatus === "accessible_escort";
                  const isBranchUnlocked = accessStatus === "branch_unlocked";
                  const showAccessBadge =
                    accessStatus === "blocked" ||
                    isAccessibleViaGrant ||
                    isBranchUnlocked;
                  return (
                  <button
                    key={nb.edge_id}
                    type="button"
                    role="menuitem"
                    className="composer-flyout-item exit-item"
                    disabled={isBusy}
                    onClick={() => handleQuickExit(nb)}
                  >
                    <span className="exit-compass-tag">
                      {nb.compass_direction || "PATH"}
                    </span>
                    <div className="composer-flyout-item-text">
                      <strong>{nb.destination.name}</strong>
                      <span>
                        via {nb.direction_label} •{" "}
                        {formatDistanceCompact(nb.distance_meters)} (
                        {formatExitTravelPhrase(
                          nb.distance_meters,
                          nb.speed_modifier,
                          nb.travel_mode
                        )}
                        )
                        {(nb.obstacles?.length ?? 0) > 0 &&
                          ` • ${nb.obstacles.slice(0, 2).join(", ")}${
                            nb.obstacles.length > 2 ? "…" : ""
                          }`}
                      </span>
                    </div>
                    {(isFastEligible || showAccessBadge) && (
                      <span className="exits-item-badges">
                        {isFastEligible && (
                          <span
                            className="badge exits-fast-move-badge"
                            title="Eligible for instant Fast Move (falls back to narration if occupied)"
                          >
                            <Zap size={10} />
                          </span>
                        )}
                        {accessStatus === "blocked" && (
                          <span
                            className="badge badge-locked"
                            title={
                              (nb.obstacles?.length ?? 0) > 0
                                ? `Blocked (${nb.obstacles.join(", ")})`
                                : "Blocked passage"
                            }
                          >
                            <Lock size={10} />
                          </span>
                        )}
                        {isAccessibleViaGrant && (
                          <span
                            className="badge badge-accessible"
                            title={access?.tooltipLabel ?? "Accessible"}
                          >
                            <KeyRound size={10} />
                          </span>
                        )}
                        {isBranchUnlocked && (
                          <span
                            className="badge badge-branch-unlocked"
                            title={access?.tooltipLabel ?? "Branch-Unlocked"}
                          >
                            <Unlock size={10} />
                          </span>
                        )}
                      </span>
                    )}
                  </button>
                  );
                });
              })()}
            </div>
          )}
        </div>

        {/* Director Choices Button */}
        <button
          type="button"
          aria-label="Director Choices"
          className={`btn composer-action-btn ${
            activeTray === "choices" ? "active" : ""
          } ${
            totalStagedOptionsCount > 0 ? "composer-choices-btn--staged" : ""
          }`}
          disabled={presentCharacters.length === 0}
          onClick={() => {
            setActivePopover("none");
            setActiveTray((prev) => (prev === "choices" ? "none" : "choices"));
          }}
          title={
            presentCharacters.length === 0
              ? "No characters present in this location to guide"
              : "Present character choices to guide cognition [/choice]"
          }
        >
          <ListChecks
            size={12}
            color={
              totalStagedOptionsCount > 0
                ? "var(--emerald-fg)"
                : "var(--accent-emerald)"
            }
          />
          <span className="composer-action-label">Choices</span>
          {totalStagedOptionsCount > 0 && (
            <span className="composer-count-badge">
              {totalStagedOptionsCount}
            </span>
          )}
        </button>
      </div>

      <ComposerRoutingAndSubmitControls
        showRouteControls={showRouteControls}
        routeMenuOpen={routeMenuOpen}
        setRouteMenuOpen={setRouteMenuOpen}
        isBusy={isBusy}
        campaignRoutingMode={campaignRoutingMode}
        pinnedRoutingRuleId={pinnedRoutingRuleId}
        nextTurnRouteOverride={nextTurnRouteOverride}
        enabledRoutingRules={enabledRoutingRules}
        onChangeCampaignRoutingMode={onChangeCampaignRoutingMode}
        onNextTurnRouteOverrideChange={onNextTurnRouteOverrideChange}
        diceMode={diceMode}
        setDiceMode={setDiceMode}
        diceOverride={diceOverride}
        setDiceOverride={setDiceOverride}
        hasActiveGates={hasActiveGates}
        onOpenMechanicsHelp={onOpenMechanicsHelp}
        editingTurn={editingTurn}
        handleCancelEdit={handleCancelEdit}
        isStreaming={isStreaming}
        isPhase4Running={isPhase4Running}
        onStopTurn={onStopTurn}
        slashHardError={slashHardError}
        partySlashWarning={partySlashWarning}
        inputText={inputText}
        activeSlash={activeSlash}
        totalStagedOptionsCount={totalStagedOptionsCount}
      />
    </div>
  );
};
