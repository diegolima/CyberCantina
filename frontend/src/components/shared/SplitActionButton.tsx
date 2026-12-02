import React, { useEffect, useId, useRef, useState } from "react";
import { ChevronDown } from "lucide-react";

export interface SplitActionMenuItem {
  id: string;
  label: React.ReactNode;
  icon?: React.ReactNode;
  onClick: () => Promise<unknown> | unknown;
  disabled?: boolean;
  testId?: string;
}

export interface SplitActionButtonProps {
  primaryLabel: React.ReactNode;
  primaryIcon?: React.ReactNode;
  onPrimaryClick: () => Promise<unknown> | unknown;
  menuItems: SplitActionMenuItem[];
  variantClass?: string;
  buttonClassName?: string;
  disabled?: boolean;
  title?: string;
  ariaLabel?: string;
  toggleAriaLabel?: string;
  menuAlign?: "left" | "right";
  menuDirection?: "down" | "up";
  testId?: string;
  defaultOpen?: boolean;
}

/** Split action button reusing `.ui-split-btn*` primitives for a primary CTA with secondary menu items. */
export const SplitActionButton: React.FC<SplitActionButtonProps> = ({
  primaryLabel,
  primaryIcon,
  onPrimaryClick,
  menuItems,
  variantClass = "btn-purple",
  buttonClassName = "",
  disabled = false,
  title,
  ariaLabel,
  toggleAriaLabel = "More options",
  menuAlign = "left",
  menuDirection = "down",
  testId,
  defaultOpen = false,
}) => {
  const [menuOpen, setMenuOpen] = useState(defaultOpen);
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const toggleRef = useRef<HTMLButtonElement | null>(null);
  const menuId = useId();
  const isMenuVisible = menuOpen && !disabled;

  useEffect(() => {
    if (disabled && menuOpen) {
      setMenuOpen(false);
    }
  }, [disabled, menuOpen]);

  useEffect(() => {
    if (!isMenuVisible || typeof window === "undefined" || typeof document === "undefined") {
      return;
    }

    const handlePointerDown = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) {
        setMenuOpen(false);
      }
    };

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        setMenuOpen(false);
        toggleRef.current?.focus();
      }
    };

    document.addEventListener("mousedown", handlePointerDown);
    window.addEventListener("keydown", handleKeyDown, true);
    return () => {
      document.removeEventListener("mousedown", handlePointerDown);
      window.removeEventListener("keydown", handleKeyDown, true);
    };
  }, [isMenuVisible]);

  if (menuItems.length === 0) {
    return (
      <button
        type="button"
        className={`btn ${variantClass} ${buttonClassName}`.trim()}
        disabled={disabled}
        title={title}
        aria-label={ariaLabel}
        data-testid={testId}
        onClick={() => {
          void onPrimaryClick();
        }}
      >
        {primaryIcon}
        <span>{primaryLabel}</span>
      </button>
    );
  }

  return (
    <div ref={wrapRef} className="ui-split-btn">
      <button
        type="button"
        className={`btn ui-split-btn__main ${variantClass} ${buttonClassName}`.trim()}
        disabled={disabled}
        title={title}
        aria-label={ariaLabel}
        data-testid={testId}
        onClick={() => {
          setMenuOpen(false);
          void onPrimaryClick();
        }}
      >
        {primaryIcon}
        <span>{primaryLabel}</span>
      </button>
      <button
        ref={toggleRef}
        type="button"
        className={`btn ui-split-btn__toggle ${variantClass} ${buttonClassName}`.trim()}
        disabled={disabled}
        aria-haspopup="menu"
        aria-expanded={isMenuVisible}
        aria-controls={isMenuVisible ? menuId : undefined}
        aria-label={toggleAriaLabel}
        title={toggleAriaLabel}
        data-testid={testId ? `${testId}-toggle` : undefined}
        onClick={() => setMenuOpen((v) => !v)}
      >
        <ChevronDown size={13} />
      </button>

      {isMenuVisible && (
        <div
          id={menuId}
          role="menu"
          className={`ui-split-btn__menu ui-split-btn__menu--${menuDirection} ui-split-btn__menu--${menuAlign}`}
        >
          {menuItems.map((item) => (
            <button
              key={item.id}
              type="button"
              role="menuitem"
              className="ui-split-btn__item"
              disabled={Boolean(item.disabled)}
              data-testid={item.testId}
              onClick={() => {
                if (item.disabled) return;
                setMenuOpen(false);
                void item.onClick();
              }}
            >
              {item.icon}
              <span>{item.label}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
};
