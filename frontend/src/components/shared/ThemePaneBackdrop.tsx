import React, { useEffect, useState } from "react";
import { useTheme } from "../../providers/ThemeContext";
import type { ThemeBackgroundSlot } from "../../types";

export interface ThemePaneBackdropProps {
  slot: ThemeBackgroundSlot;
}

export const ThemePaneBackdrop: React.FC<ThemePaneBackdropProps> = ({ slot }) => {
  const { effectiveTheme } = useTheme();
  const slotCfg = effectiveTheme.config.backgrounds[slot];
  const [imageFailed, setImageFailed] = useState(false);

  useEffect(() => {
    setImageFailed(false);
  }, [slotCfg.image_url]);

  const showImage = Boolean(slotCfg.image_url) && !imageFailed;
  const blurPx = Math.max(0, Math.min(16, Math.round(slotCfg.blur_px || 0)));
  const dimOpacity = Math.max(0, Math.min(0.95, Number(slotCfg.dim_opacity ?? 0.7)));

  return (
    <div
      className="theme-pane-backdrop"
      aria-hidden="true"
      style={{ background: slotCfg.fallback_color }}
    >
      {showImage ? (
        <>
          <img
            src={slotCfg.image_url!}
            alt=""
            decoding="async"
            className="theme-pane-backdrop-image"
            onError={() => setImageFailed(true)}
            style={{
              filter: blurPx > 0 ? `blur(${blurPx}px)` : undefined,
              transform: blurPx > 0 ? "scale(1.06)" : undefined,
            }}
          />
          <div
            className="theme-pane-backdrop-scrim"
            style={{
              background: slotCfg.fallback_color,
              opacity: dimOpacity,
            }}
          />
        </>
      ) : (
        <div className="theme-pane-backdrop-gradient" />
      )}
    </div>
  );
};
