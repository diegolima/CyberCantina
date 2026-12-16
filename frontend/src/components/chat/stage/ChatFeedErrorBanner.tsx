import React from "react";
import { RefreshCw, X } from "lucide-react";
import type { CampaignStreamError, CampaignTurnSendOptions } from "../../../types";
import { getTurnErrorHeading } from "./chatStageHelpers";

export interface ChatFeedErrorBannerProps {
  normalizedError: CampaignStreamError;
  isPersistedPending: boolean;
  isBusy: boolean;
  onSendTurn: (opts: CampaignTurnSendOptions) => Promise<unknown> | void;
  onOpenSettings?: () => void;
  onRetryPhase5?: (turnId: string) => Promise<void> | void;
  onDismissStreamError?: () => void;
}

export const ChatFeedErrorBanner: React.FC<ChatFeedErrorBannerProps> = ({
  normalizedError,
  isPersistedPending,
  isBusy,
  onSendTurn,
  onOpenSettings,
  onRetryPhase5,
  onDismissStreamError,
}) => (
  <div
    className="turn-card turn-error-card"
    role="alert"
    style={{
      borderColor: "var(--accent-rose)",
      background: "rgba(244, 63, 94, 0.1)",
      flexDirection: "row",
      alignItems: "center",
      justifyContent: "space-between",
      gap: 12,
      flexWrap: "wrap",
    }}
  >
    <div style={{ fontSize: "0.82rem", color: "#fda4af", flex: "1 1 220px" }}>
      <strong>{getTurnErrorHeading(normalizedError.kind)}</strong>{" "}
      {normalizedError.message}
    </div>
    <div style={{ display: "flex", alignItems: "center", gap: 8, flexShrink: 0 }}>
      {normalizedError.kind === "turn_pre_save" &&
        normalizedError.retryable &&
        normalizedError.failedTurnOpts && (
          <button
            type="button"
            className="btn btn-amber"
            disabled={isBusy}
            onClick={() => {
              void onSendTurn(normalizedError.failedTurnOpts!);
            }}
          >
            <RefreshCw size={13} />
            <span>Retry</span>
          </button>
        )}
      {normalizedError.kind === "turn_pre_save" && onOpenSettings && (
        <button type="button" className="btn" onClick={onOpenSettings}>
          Model Settings
        </button>
      )}
      {normalizedError.kind === "turn_post_save" &&
        normalizedError.retryable &&
        normalizedError.failedTurnId &&
        onRetryPhase5 && (
          <button
            type="button"
            className="btn btn-amber"
            disabled={isBusy}
            onClick={() => {
              void onRetryPhase5(normalizedError.failedTurnId!);
            }}
          >
            <RefreshCw size={13} />
            <span>Retry State Sync</span>
          </button>
        )}
      {!isPersistedPending && onDismissStreamError && (
        <button
          type="button"
          className="btn btn-ghost"
          onClick={onDismissStreamError}
          aria-label="Dismiss error"
          title="Dismiss error"
        >
          <X size={14} />
        </button>
      )}
    </div>
  </div>
);
