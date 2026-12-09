import React, { useId, useState } from "react";
import { Compass, Settings } from "lucide-react";
import type { WorkspaceGmAvailability } from "../../types";

export interface WorkspaceGmTriggerButtonProps {
  variant: "home" | "modal-header";
  availability: WorkspaceGmAvailability;
  isOpen?: boolean;
  isStreaming?: boolean;
  onClick: () => void;
  onOpenProviders?: () => void;
  onOpenGuidedSetup?: () => void;
  className?: string;
}

/**
 * Global Workspace Neuromancer launch button for HomeScreen and modal headers.
 * Remains visible-but-disabled with an actionable hint/link when unavailable.
 */
export const WorkspaceGmTriggerButton: React.FC<
  WorkspaceGmTriggerButtonProps
> = ({
  variant,
  availability,
  isOpen = false,
  isStreaming = false,
  onClick,
  onOpenProviders,
  onOpenGuidedSetup,
  className,
}) => {
  const [showUnavailableCard, setShowUnavailableCard] = useState(false);
  const popoverId = useId();
  const isAvailable = availability.available;
  const isBackgroundStreaming = isAvailable && isStreaming && !isOpen;

  const setupAction =
    availability.actionKind === "guided_setup" && onOpenGuidedSetup
      ? { label: "Guided Setup", handler: onOpenGuidedSetup }
      : availability.actionKind !== null && onOpenProviders
        ? { label: "Open Providers", handler: onOpenProviders }
        : null;

  const disabledHint = setupAction
    ? `${availability.reasonDetail} (${setupAction.label})`
    : `${availability.reasonDetail} Ask your administrator to configure a healthy model provider.`;

  const buttonClasses = [
    variant === "home" ? "home-nav-btn wgm-home-trigger" : "btn wgm-modal-trigger",
    isOpen && isAvailable ? "wgm-trigger--active" : "",
    isBackgroundStreaming ? "wgm-trigger--streaming" : "",
    !isAvailable ? "wgm-trigger--disabled" : "",
    className ?? "",
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <span className="wgm-trigger-wrap">
      <button
        type="button"
        className={buttonClasses}
        disabled={!isAvailable}
        aria-pressed={isAvailable ? isOpen : undefined}
        aria-describedby={!isAvailable ? popoverId : undefined}
        title={
          isAvailable
            ? isBackgroundStreaming
              ? "Neuromancer is responding… Click to reopen (Alt+Shift+N)"
              : "Ask Neuromancer (Workspace · Alt+Shift+N)"
            : disabledHint
        }
        aria-label={
          isAvailable
            ? isBackgroundStreaming
              ? "Neuromancer is responding in background — reopen Workspace"
              : "Ask Neuromancer (Workspace)"
            : `Neuromancer unavailable: ${availability.reasonDetail}`
        }
        onClick={() => {
          if (isAvailable) {
            onClick();
          }
        }}
      >
        <Compass
          size={variant === "home" ? 14 : 15}
          color={isAvailable ? "var(--accent-violet)" : "var(--text-muted)"}
        />
        {variant === "home" && (
          <span className="home-nav-btn-label">Neuromancer</span>
        )}
        {isBackgroundStreaming && (
          <span className="wgm-trigger-streaming-dot" aria-hidden="true" />
        )}
      </button>

      {!isAvailable && (
        <button
          type="button"
          className="wgm-unavailable-info-btn"
          aria-expanded={showUnavailableCard}
          aria-controls={popoverId}
          aria-label="Why Neuromancer is unavailable"
          title="Why Neuromancer is unavailable"
          onClick={(e) => {
            e.stopPropagation();
            setShowUnavailableCard((prev) => !prev);
          }}
        >
          ?
        </button>
      )}

      {!isAvailable && showUnavailableCard && (
        <div
          id={popoverId}
          role="status"
          className="wgm-unavailable-popover"
          onClick={(e) => e.stopPropagation()}
        >
          <p className="wgm-unavailable-text">{availability.reasonDetail}</p>
          {setupAction ? (
            <button
              type="button"
              className="btn wgm-unavailable-action-btn"
              onClick={() => {
                setShowUnavailableCard(false);
                setupAction.handler();
              }}
            >
              <Settings size={12} />
              <span>{setupAction.label}</span>
            </button>
          ) : (
            <p className="wgm-unavailable-admin-hint">
              Ask your administrator to configure a healthy model provider.
            </p>
          )}
        </div>
      )}
    </span>
  );
};
