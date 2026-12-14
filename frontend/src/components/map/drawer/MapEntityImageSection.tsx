import React, { useMemo, useState } from "react";
import { Film, Image as ImageIcon, Maximize2 } from "lucide-react";
import type { WorldMediaItem } from "../../../types";

export const MapEntityImageSection: React.FC<{
  mode: "editor" | "campaign";
  entityName: string;
  imageMediaId?: string | null;
  imageUrl?: string | null;
  imageLabel?: string | null;
  videoUrl?: string | null;
  videoMimeType?: string | null;
  isVisited: boolean;
  isDisabled: boolean;
  worldMedia: WorldMediaItem[];
  onSelectMedia: (item: WorldMediaItem | null) => void;
  onEnlarge: (
    url: string,
    label: string,
    videoUrl?: string | null,
    videoMimeType?: string | null
  ) => void;
}> = ({
  mode,
  entityName,
  imageMediaId,
  imageUrl,
  imageLabel,
  videoUrl,
  videoMimeType,
  isVisited,
  isDisabled,
  worldMedia,
  onSelectMedia,
  onEnlarge,
}) => {
  const [pickerOpen, setPickerOpen] = useState(false);
  const [brokenUrls, setBrokenUrls] = useState<Record<string, boolean>>({});
  const imageChoices = useMemo(
    () => worldMedia.filter((m) => m.media_type === "image"),
    [worldMedia]
  );

  const selectedItem =
    imageChoices.find((m) => m.id === imageMediaId) ?? null;
  const resolvedUrl = selectedItem?.url ?? imageUrl ?? null;
  const resolvedLabel =
    (selectedItem?.label || imageLabel || "").trim() || entityName;
  const resolvedVideoUrl = selectedItem?.video_url ?? videoUrl ?? null;
  const resolvedVideoMimeType =
    selectedItem?.video_mime_type ?? videoMimeType ?? null;

  if (mode === "campaign") {
    if (!isVisited || !resolvedUrl || brokenUrls[resolvedUrl]) {
      return null;
    }
    return (
      <div className="field-group" style={{ gap: 6 }}>
        <label style={{ fontSize: "0.71rem" }}>Location Visual</label>
        <div
          style={{
            position: "relative",
            borderRadius: 6,
            overflow: "hidden",
            border: "1px solid var(--border-subtle)",
            background: "var(--bg-panel)",
            cursor: "pointer",
          }}
          onClick={() =>
            onEnlarge(
              resolvedUrl,
              resolvedLabel,
              resolvedVideoUrl,
              resolvedVideoMimeType
            )
          }
          title={
            resolvedVideoUrl
              ? "Click to enlarge and play video"
              : "Click to enlarge"
          }
        >
          <img
            src={resolvedUrl}
            alt={resolvedLabel}
            loading="lazy"
            decoding="async"
            onError={() =>
              setBrokenUrls((prev) => ({ ...prev, [resolvedUrl]: true }))
            }
            style={{
              width: "100%",
              maxHeight: 150,
              objectFit: "cover",
              display: "block",
            }}
          />
          {resolvedVideoUrl && (
            <span
              style={{
                position: "absolute",
                top: 6,
                left: 6,
                background: "rgba(15, 23, 42, 0.82)",
                color: "#e2e8f0",
                borderRadius: 4,
                padding: "2px 6px",
                fontSize: "0.66rem",
                display: "inline-flex",
                alignItems: "center",
                gap: 4,
              }}
            >
              <Film size={10} /> Video
            </span>
          )}
          <span
            style={{
              position: "absolute",
              bottom: 6,
              right: 6,
              background: "rgba(15, 23, 42, 0.8)",
              color: "#e2e8f0",
              borderRadius: 4,
              padding: "2px 6px",
              fontSize: "0.66rem",
              display: "inline-flex",
              alignItems: "center",
              gap: 4,
            }}
          >
            <Maximize2 size={10} /> Enlarge
          </span>
        </div>
      </div>
    );
  }

  const visiblePreviewUrl =
    resolvedUrl && !brokenUrls[resolvedUrl] ? resolvedUrl : null;

  return (
    <div className="field-group" style={{ gap: 6 }}>
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 6,
        }}
      >
        <label style={{ fontSize: "0.71rem", margin: 0 }}>
          Scene Image (Optional)
        </label>
        {!isDisabled && imageChoices.length > 0 && (
          <button
            type="button"
            className="btn"
            style={{ padding: "2px 7px", fontSize: "0.67rem" }}
            onClick={() => setPickerOpen((prev) => !prev)}
          >
            <ImageIcon size={10} />
            {pickerOpen
              ? "Hide Picker"
              : visiblePreviewUrl
              ? "Change Image"
              : "Link Image"}
          </button>
        )}
      </div>

      {visiblePreviewUrl ? (
        <div
          style={{
            position: "relative",
            borderRadius: 6,
            overflow: "hidden",
            border: "1px solid var(--border-subtle)",
            background: "var(--bg-panel)",
          }}
        >
          <img
            src={visiblePreviewUrl}
            alt={resolvedLabel}
            loading="lazy"
            decoding="async"
            onError={() =>
              setBrokenUrls((prev) => ({ ...prev, [visiblePreviewUrl]: true }))
            }
            onClick={() =>
              onEnlarge(
                visiblePreviewUrl,
                resolvedLabel,
                resolvedVideoUrl,
                resolvedVideoMimeType
              )
            }
            style={{
              width: "100%",
              maxHeight: 130,
              objectFit: "cover",
              display: "block",
              cursor: "pointer",
            }}
          />
          {resolvedVideoUrl && (
            <span
              style={{
                position: "absolute",
                top: 6,
                left: 6,
                background: "rgba(15, 23, 42, 0.82)",
                color: "#e2e8f0",
                borderRadius: 4,
                padding: "2px 6px",
                fontSize: "0.66rem",
                display: "inline-flex",
                alignItems: "center",
                gap: 4,
              }}
            >
              <Film size={10} /> Video
            </span>
          )}
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              gap: 6,
              padding: "4px 8px",
              fontSize: "0.69rem",
              color: "var(--text-secondary)",
              borderTop: "1px solid var(--border-subtle)",
            }}
          >
            <span
              style={{
                overflow: "hidden",
                textOverflow: "ellipsis",
                whiteSpace: "nowrap",
              }}
            >
              {resolvedLabel}
            </span>
            <div style={{ display: "inline-flex", gap: 4, flexShrink: 0 }}>
              <button
                type="button"
                className="btn"
                style={{ padding: "1px 6px", fontSize: "0.65rem" }}
                onClick={() =>
                  onEnlarge(
                    visiblePreviewUrl,
                    resolvedLabel,
                    resolvedVideoUrl,
                    resolvedVideoMimeType
                  )
                }
              >
                <Maximize2 size={10} />
              </button>
              {!isDisabled && (
                <button
                  type="button"
                  className="btn"
                  style={{ padding: "1px 6px", fontSize: "0.65rem", color: "#fb7185" }}
                  onClick={() => onSelectMedia(null)}
                >
                  Unlink
                </button>
              )}
            </div>
          </div>
        </div>
      ) : (
        <div style={{ fontSize: "0.69rem", color: "var(--text-muted)" }}>
          {imageChoices.length === 0
            ? "Upload images in the World Sheet Media tab to link visuals here."
            : "No image linked."}
        </div>
      )}

      {pickerOpen && !isDisabled && imageChoices.length > 0 && (
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fill, minmax(78px, 1fr))",
            gap: 6,
            padding: 6,
            borderRadius: 6,
            background: "var(--bg-panel)",
            border: "1px solid var(--border-subtle)",
            maxHeight: 190,
            overflowY: "auto",
          }}
        >
          {imageChoices.map((item) => {
            const active = item.id === imageMediaId;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => {
                  onSelectMedia(item);
                  setPickerOpen(false);
                }}
                style={{
                  padding: 0,
                  borderRadius: 5,
                  overflow: "hidden",
                  border: active
                    ? "2px solid var(--accent-cyan)"
                    : "1px solid var(--border-subtle)",
                  background: "var(--bg-card)",
                  cursor: "pointer",
                  display: "flex",
                  flexDirection: "column",
                  textAlign: "left",
                }}
                title={item.label || "World Image"}
              >
                <img
                  src={item.url}
                  alt={item.label || "World Image"}
                  loading="lazy"
                  decoding="async"
                  style={{
                    width: "100%",
                    height: 52,
                    objectFit: "cover",
                    display: "block",
                  }}
                />
                <span
                  style={{
                    fontSize: "0.62rem",
                    padding: "2px 4px",
                    color: "var(--text-secondary)",
                    overflow: "hidden",
                    textOverflow: "ellipsis",
                    whiteSpace: "nowrap",
                    width: "100%",
                  }}
                >
                  {item.label || "Untitled"}
                </span>
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
};
