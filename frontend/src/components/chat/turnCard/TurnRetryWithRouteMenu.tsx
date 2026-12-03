import React, { useState } from "react";
import { ChevronDown, GitBranch } from "lucide-react";
import type { ModelRoutingConfig, TurnNodeRecord } from "../../../types";
import { getEnabledRetryRules } from "./turnCardHelpers";

export interface TurnRetryWithRouteMenuProps {
  turn: TurnNodeRecord;
  routingConfig: ModelRoutingConfig;
  disabled: boolean;
  onRetryWithRoute: (turn: TurnNodeRecord, ruleId: string) => void;
}

export const TurnRetryWithRouteMenu: React.FC<TurnRetryWithRouteMenuProps> = ({
  turn,
  routingConfig,
  disabled,
  onRetryWithRoute,
}) => {
  const [open, setOpen] = useState(false);
  const enabledRules = getEnabledRetryRules(routingConfig);
  if (enabledRules.length === 0) return null;

  return (
    <div className="turn-retry-route-anchor">
      <button
        type="button"
        className={`btn turn-action-btn${open ? " active" : ""}`}
        disabled={disabled}
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={(e) => {
          e.stopPropagation();
          setOpen((prev) => !prev);
        }}
        title="Retry this turn using a specific routing rule or primary model"
      >
        <GitBranch size={12} />
        <span>Retry with…</span>
        <ChevronDown size={11} />
      </button>
      {open && (
        <div
          className="turn-retry-route-menu"
          role="menu"
          onClick={(e) => e.stopPropagation()}
        >
          <button
            type="button"
            role="menuitem"
            className="turn-retry-route-item"
            onClick={() => {
              setOpen(false);
              onRetryWithRoute(turn, "primary");
            }}
          >
            <strong>Primary Model</strong>
            <span>Bypass routing rules for this swipe</span>
          </button>
          {enabledRules.map((rule) => (
            <button
              key={rule.id}
              type="button"
              role="menuitem"
              className="turn-retry-route-item"
              onClick={() => {
                setOpen(false);
                onRetryWithRoute(turn, rule.id);
              }}
            >
              <strong>{rule.name}</strong>
              <span>{rule.actor_profile.model}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
};
