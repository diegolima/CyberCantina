import React, { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import {
  Ban,
  Check,
  ChevronDown,
  CornerUpRight,
  EyeOff,
  Lock,
  MapPin,
  Navigation,
  Users,
  Zap,
} from "lucide-react";
import type { LocationOverrideOptions } from "../../types";
import type { ResolvedMapMoveAction } from "../../utils/mapMovementResolver";
import { getLocationOverridePrimaryLabel } from "../../utils/partyHelpers";

export interface LocationOverrideButtonProps {
  targetLocationId: string;
  targetLocationName?: string;
  coLocatedPartyNpcs: Array<{ id: string; name: string }>;
  disabled?: boolean;
  isPending?: boolean;
  compact?: boolean;
  inline?: boolean;
  className?: string;
  onOverride: (
    locationId: string,
    options?: LocationOverrideOptions
  ) => void | Promise<void>;
  moveAction?: ResolvedMapMoveAction | null;
  onExecuteMove?: () => void;
  isMoveBusy?: boolean;
  menuPlacement?: "down" | "up";
}

interface PortalMenuPosition {
  top?: number;
  bottom?: number;
  right: number;
}

const MENU_MIN_SPACE_PX = 210;

export function computePortalPosition(
  rect: Pick<DOMRect, "top" | "bottom" | "right">,
  placement: "down" | "up",
  viewport?: { width: number; height: number }
): PortalMenuPosition {
  const vw =
    viewport?.width ?? (typeof window !== "undefined" ? window.innerWidth : 1024);
  const vh =
    viewport?.height ?? (typeof window !== "undefined" ? window.innerHeight : 768);
  const clampedRight = Math.max(8, Math.min(vw - rect.right, vw - 236));
  const openUp =
    placement === "up" ||
    (vh - rect.bottom < MENU_MIN_SPACE_PX && rect.top > vh - rect.bottom);
  if (openUp) {
    return {
      bottom: Math.max(8, vh - rect.top + 4),
      right: clampedRight,
    };
  }
  return {
    top: Math.max(8, rect.bottom + 4),
    right: clampedRight,
  };
}

function renderMoveActionIcon(action: ResolvedMapMoveAction) {
  switch (action.icon) {
    case "zap":
      return <Zap size={12} />;
    case "route":
      return <CornerUpRight size={12} />;
    case "lock":
      return <Lock size={12} />;
    case "secret":
      return <EyeOff size={12} />;
    case "unavailable":
      return <Ban size={12} />;
    case "move":
    default:
      return <Navigation size={12} />;
  }
}

export const LocationOverrideButton: React.FC<LocationOverrideButtonProps> = ({
  targetLocationId,
  targetLocationName,
  coLocatedPartyNpcs,
  disabled = false,
  isPending = false,
  compact = false,
  inline = false,
  className = "",
  onOverride,
  moveAction = null,
  onExecuteMove,
  isMoveBusy = false,
  menuPlacement = "down",
}) => {
  const [menuOpen, setMenuOpen] = useState(false);
  const [showSubsetPicker, setShowSubsetPicker] = useState(false);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [portalPos, setPortalPos] = useState<PortalMenuPosition | null>(null);
  const containerRef = useRef<HTMLDivElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);

  const hasCoLocatedParty = coLocatedPartyNpcs.length > 0;
  const legacyPrimaryLabel = isPending
    ? "Relocating..."
    : getLocationOverridePrimaryLabel(hasCoLocatedParty);

  useEffect(() => {
    setMenuOpen(false);
    setShowSubsetPicker(false);
    setSelectedIds([]);
  }, [targetLocationId, coLocatedPartyNpcs.length]);

  useEffect(() => {
    if (!menuOpen) return;

    const updatePortalPosition = () => {
      if (!moveAction || !containerRef.current) return;
      setPortalPos(
        computePortalPosition(
          containerRef.current.getBoundingClientRect(),
          menuPlacement
        )
      );
    };
    updatePortalPosition();

    const handleOutside = (e: MouseEvent) => {
      const target = e.target as Node;
      if (
        containerRef.current?.contains(target) ||
        menuRef.current?.contains(target)
      ) {
        return;
      }
      setMenuOpen(false);
    };
    const handleKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setMenuOpen(false);
      }
    };
    const handleScroll = (e: Event) => {
      const target = e.target;
      if (
        menuRef.current &&
        target instanceof Node &&
        menuRef.current.contains(target)
      ) {
        return;
      }
      if (moveAction) {
        setMenuOpen(false);
      }
    };

    document.addEventListener("mousedown", handleOutside);
    document.addEventListener("keydown", handleKey);
    if (moveAction && typeof window !== "undefined") {
      window.addEventListener("resize", updatePortalPosition);
      window.addEventListener("scroll", handleScroll, true);
    }
    return () => {
      document.removeEventListener("mousedown", handleOutside);
      document.removeEventListener("keydown", handleKey);
      if (moveAction && typeof window !== "undefined") {
        window.removeEventListener("resize", updatePortalPosition);
        window.removeEventListener("scroll", handleScroll, true);
      }
    };
  }, [menuOpen, moveAction, menuPlacement]);

  const toggleNpc = (id: string) => {
    setSelectedIds((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id]
    );
  };

  const renderPartyOverrideMenuItems = () => (
    <>
      <button
        type="button"
        className="location-override-menu-item"
        role="menuitem"
        disabled={disabled}
        onClick={() => {
          setMenuOpen(false);
          setShowSubsetPicker(false);
          void onOverride(targetLocationId, { move_mode: "alone" });
        }}
      >
        <span style={{ fontWeight: 600 }}>Move Alone</span>
        <span className="location-override-menu-sub">
          Leave co-located party members behind
        </span>
      </button>

      <button
        type="button"
        className="location-override-menu-item"
        role="menuitem"
        disabled={disabled}
        onClick={() => setShowSubsetPicker((prev) => !prev)}
      >
        <span style={{ fontWeight: 600 }}>Move Selected...</span>
        <span className="location-override-menu-sub">
          Choose which companions come with you
        </span>
      </button>

      {showSubsetPicker && (
        <div className="location-override-subset">
          {coLocatedPartyNpcs.map((npc) => {
            const checked = selectedIds.includes(npc.id);
            return (
              <label key={npc.id} className="location-override-subset-row">
                <input
                  type="checkbox"
                  checked={checked}
                  onChange={() => toggleNpc(npc.id)}
                />
                <span>{npc.name}</span>
                {checked && <Check size={11} color="var(--accent-emerald)" />}
              </label>
            );
          })}
          <button
            type="button"
            className="btn btn-primary"
            disabled={disabled}
            style={{
              width: "100%",
              fontSize: "0.72rem",
              padding: "5px 8px",
              marginTop: 4,
            }}
            onClick={() => {
              const chosen = [...selectedIds];
              setMenuOpen(false);
              setShowSubsetPicker(false);
              void onOverride(
                targetLocationId,
                chosen.length === 0
                  ? { move_mode: "alone" }
                  : {
                      move_mode: "subset",
                      accompanying_character_ids: chosen,
                    }
              );
            }}
          >
            {selectedIds.length === 0
              ? "Move Alone (0 selected)"
              : `Move Selected (${selectedIds.length})`}
          </button>
        </div>
      )}
    </>
  );

  // Split Move + Override Mode (Campaign Map Surfaces)
  if (moveAction) {
    const primaryDisabled = Boolean(
      isMoveBusy || isPending || !moveAction.canExecute
    );
    const primaryLabel = isPending
      ? "Relocating..."
      : compact
        ? moveAction.compactLabel
        : moveAction.label;
    const isInline = inline || compact;
    const primaryVariantClass = !moveAction.canExecute
      ? ""
      : moveAction.icon === "zap"
        ? "location-override-primary--fast"
        : moveAction.icon === "lock"
          ? "location-override-primary--blocked"
          : "";

    const portalMenu = menuOpen ? (
      <div
        ref={menuRef}
        className="location-override-menu location-override-menu--portal"
        role="menu"
        style={
          portalPos
            ? {
                ...(portalPos.top !== undefined ? { top: portalPos.top } : {}),
                ...(portalPos.bottom !== undefined
                  ? { bottom: portalPos.bottom }
                  : {}),
                right: portalPos.right,
              }
            : undefined
        }
      >
        <div className="location-override-menu-header">Override (Teleport)</div>
        {hasCoLocatedParty ? (
          <>
            <button
              type="button"
              className="location-override-menu-item"
              role="menuitem"
              disabled={disabled}
              onClick={() => {
                setMenuOpen(false);
                setShowSubsetPicker(false);
                void onOverride(targetLocationId, { move_mode: "party" });
              }}
            >
              <span style={{ fontWeight: 600 }}>
                {getLocationOverridePrimaryLabel(true)}
              </span>
              <span className="location-override-menu-sub">
                Teleport you and co-located party members
              </span>
            </button>
            {renderPartyOverrideMenuItems()}
          </>
        ) : (
          <button
            type="button"
            className="location-override-menu-item"
            role="menuitem"
            disabled={disabled}
            onClick={() => {
              setMenuOpen(false);
              void onOverride(targetLocationId, { move_mode: "party" });
            }}
          >
            <span style={{ fontWeight: 600 }}>
              {getLocationOverridePrimaryLabel(false)}
            </span>
            <span className="location-override-menu-sub">
              Teleport scene without advancing time or narration
            </span>
          </button>
        )}
      </div>
    ) : null;

    return (
      <div
        ref={containerRef}
        className={`location-override-split ${isInline ? "location-override-split--inline" : ""} ${className}`.trim()}
      >
        <div className="location-override-split-group">
          <button
            type="button"
            className={`btn btn-secondary location-override-primary ${primaryVariantClass}`.trim()}
            disabled={primaryDisabled}
            onClick={() => {
              setMenuOpen(false);
              onExecuteMove?.();
            }}
            title={moveAction.tooltip}
            style={
              compact
                ? { fontSize: "0.72rem", padding: "4px 8px" }
                : undefined
            }
          >
            {renderMoveActionIcon(moveAction)}
            <span>{primaryLabel}</span>
            {!compact && moveAction.etaLabel && (
              <span className="location-override-eta">
                {moveAction.etaLabel}
              </span>
            )}
          </button>
          <button
            type="button"
            className="btn btn-secondary location-override-caret"
            disabled={disabled}
            aria-label="Override (Teleport) options"
            aria-expanded={menuOpen}
            title="Override (Teleport) options"
            onClick={() =>
              setMenuOpen((prev) => {
                const next = !prev;
                if (next && containerRef.current) {
                  setPortalPos(
                    computePortalPosition(
                      containerRef.current.getBoundingClientRect(),
                      menuPlacement
                    )
                  );
                }
                return next;
              })
            }
            style={
              compact
                ? { fontSize: "0.72rem", padding: "4px 6px" }
                : undefined
            }
          >
            <ChevronDown size={12} />
          </button>
        </div>

        {portalMenu &&
          (typeof document !== "undefined"
            ? createPortal(portalMenu, document.body)
            : portalMenu)}
      </div>
    );
  }

  // Legacy Override-Only Mode (when moveAction is omitted)
  if (!hasCoLocatedParty) {
    return (
      <button
        type="button"
        className={`btn btn-secondary location-override-single ${className}`.trim()}
        disabled={disabled}
        onClick={() => onOverride(targetLocationId, { move_mode: "party" })}
        title={
          targetLocationName
            ? `Override current scene location to ${targetLocationName}`
            : "Override current scene location"
        }
        style={
          compact
            ? { fontSize: "0.74rem", padding: "5px 9px", width: "100%" }
            : undefined
        }
      >
        <MapPin size={12} />
        <span>{legacyPrimaryLabel}</span>
      </button>
    );
  }

  return (
    <div
      ref={containerRef}
      className={`location-override-split ${className}`.trim()}
    >
      <div className="location-override-split-group">
        <button
          type="button"
          className="btn btn-secondary location-override-primary"
          disabled={disabled}
          onClick={() => {
            setMenuOpen(false);
            void onOverride(targetLocationId, { move_mode: "party" });
          }}
          title={
            targetLocationName
              ? `Move you and co-located party members to ${targetLocationName}`
              : "Move you and co-located party members"
          }
          style={
            compact ? { fontSize: "0.74rem", padding: "5px 9px" } : undefined
          }
        >
          <Users size={12} />
          <span>{legacyPrimaryLabel}</span>
        </button>
        <button
          type="button"
          className="btn btn-secondary location-override-caret"
          disabled={disabled}
          aria-label="Override movement options"
          aria-expanded={menuOpen}
          onClick={() => setMenuOpen((prev) => !prev)}
          style={
            compact ? { fontSize: "0.74rem", padding: "5px 7px" } : undefined
          }
        >
          <ChevronDown size={12} />
        </button>
      </div>

      {menuOpen && (
        <div className="location-override-menu" role="menu">
          {renderPartyOverrideMenuItems()}
        </div>
      )}
    </div>
  );
};
