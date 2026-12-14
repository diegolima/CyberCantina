import type React from "react";
import {
  AlertTriangle,
  Check,
  Crosshair,
  DoorOpen,
  HelpCircle,
  Layers,
  LayoutGrid,
  MapPin,
  Plus,
  RotateCcw,
  Sparkles,
  X,
} from "lucide-react";
import type { CompassDirection } from "../../../types";
import type { PaletteItemKind } from "../MapPaletteBar";
import type { ReconciliationAdjustment } from "../spatialConsistency";
import { isImeComposing } from "../../../utils/keyboard";
import {
  MAX_MAP_ZOOM,
  MIN_MAP_ZOOM,
  clampZoom,
} from "../mapGeometry";
import {
  formatTravelDuration,
  sanitizeEdgeDistanceInput,
  type NodeDragState,
  type PortConnectionPreview,
} from "../topologyProjection";
import type { ArmedTouchPortState } from "./canvasTypes";

export interface CanvasHtmlOverlaysProps {
  activeInlineEdge: {
    edgeId: string;
    midX: number;
    midY: number;
    value: string;
    fallbackMeters: number;
    speedModifier: number;
    pairKey: string | null;
  } | null;
  activePortPreview: PortConnectionPreview | null;
  clampedOverlayPos: { left: number; top: number } | null;
  inlineInputRef: React.MutableRefObject<HTMLInputElement | null>;
  setInlineEdgeEdit: React.Dispatch<
    React.SetStateAction<{ edgeId: string; midX: number; midY: number; value: string } | null>
  >;
  commitInlineEdgeEdit: () => void;
  stepInlineEdgeEdit: (direction: 1 | -1, fine?: boolean) => void;
  inlineDecStep: number;
  inlineIncStep: number;
  activeInlinePreviewMeters: number;
  armedTouchPort: ArmedTouchPortState | null;
  setArmedTouchPort: React.Dispatch<React.SetStateAction<ArmedTouchPortState | null>>;
  onStartTouchPortLink?: (locationId: string, slot: CompassDirection) => void;
  isMutatingLocked: boolean;
  nodeDrag: NodeDragState | null;
  statusNotice: string | null;
  setStatusNotice: React.Dispatch<React.SetStateAction<string | null>>;
  isAutoLayoutPreviewing: boolean;
  onResetAutoLayout?: () => void;
  onApplyAutoLayout?: () => void;
  reconcilePreview: {
    containerId: string | null;
    adjustments: ReconciliationAdjustment[];
    byEdgeId: Record<string, ReconciliationAdjustment>;
  } | null;
  onCancelReconcilePreview?: () => void;
  onApplyReconcilePreview?: () => void;
  undoCount: number;
  onUndo?: () => void;
  validationMessage: string | null;
  unreachableCount: number;
  onFocusInvalid?: () => void;
  mode: "campaign" | "editor";
  showMobileLegend: boolean;
  setShowMobileLegend: React.Dispatch<React.SetStateAction<boolean>>;
  showMobileAddMenu: boolean;
  setShowMobileAddMenu: React.Dispatch<React.SetStateAction<boolean>>;
  canAddContainerHere: boolean;
  onQuickAdd?: (kind: PaletteItemKind) => void;
  handleCenter?: () => void;
  zoom: number;
  setZoom: React.Dispatch<React.SetStateAction<number>>;
}

export const CanvasHtmlOverlays: React.FC<CanvasHtmlOverlaysProps> = ({
  activeInlineEdge,
  activePortPreview,
  clampedOverlayPos,
  inlineInputRef,
  setInlineEdgeEdit,
  commitInlineEdgeEdit,
  stepInlineEdgeEdit,
  inlineDecStep,
  inlineIncStep,
  activeInlinePreviewMeters,
  armedTouchPort,
  setArmedTouchPort,
  onStartTouchPortLink,
  isMutatingLocked,
  nodeDrag,
  statusNotice,
  setStatusNotice,
  isAutoLayoutPreviewing,
  onResetAutoLayout,
  onApplyAutoLayout,
  reconcilePreview,
  onCancelReconcilePreview,
  onApplyReconcilePreview,
  undoCount,
  onUndo,
  validationMessage,
  unreachableCount,
  onFocusInvalid,
  mode,
  showMobileLegend,
  setShowMobileLegend,
  showMobileAddMenu,
  setShowMobileAddMenu,
  canAddContainerHere,
  onQuickAdd,
  handleCenter,
  zoom,
  setZoom,
}) => (
  <>
          {/* HTML Overlay Inline Link Distance Editor */}
          {activeInlineEdge && (
            <div
              data-layer="inline-edge-editor"
              role="group"
              aria-label="Edit link distance"
              onMouseDown={(ev) => ev.stopPropagation()}
              onPointerDown={(ev) => ev.stopPropagation()}
              onClick={(ev) => ev.stopPropagation()}
              onDoubleClick={(ev) => ev.stopPropagation()}
              onBlur={(ev) => {
                if (ev.currentTarget.contains(ev.relatedTarget as Node | null)) {
                  return;
                }
                commitInlineEdgeEdit();
              }}
              style={{
                position: "absolute",
                left: clampedOverlayPos ? `${clampedOverlayPos.left}px` : "50%",
                top: clampedOverlayPos ? `${clampedOverlayPos.top}px` : "50%",
                transform: "translate(-50%, -50%)",
                display: "inline-flex",
                alignItems: "center",
                gap: 2,
                padding: "2px 4px",
                background: "#0b0e14",
                border: "1px solid #22d3ee",
                borderRadius: 6,
                boxShadow: "0 4px 14px rgba(0, 0, 0, 0.65)",
                zIndex: 25,
              }}
            >
              <button
                type="button"
                className="map-inline-edge-stepper"
                aria-label="Decrease distance"
                title={`Decrease (-${inlineDecStep}m, Shift -1m)`}
                onMouseDown={(ev) => {
                  ev.preventDefault();
                  ev.stopPropagation();
                }}
                onPointerDown={(ev) => ev.stopPropagation()}
                onClick={(ev) => {
                  ev.stopPropagation();
                  stepInlineEdgeEdit(-1, ev.shiftKey);
                }}
              >
                −
              </button>
              <input
                ref={inlineInputRef}
                type="text"
                inputMode="decimal"
                className="map-inline-edge-input"
                aria-label="Distance in meters"
                title="Enter meters (e.g. 350) or km (e.g. 1.5km)"
                value={activeInlineEdge.value}
                onChange={(ev) => {
                  const sanitized = sanitizeEdgeDistanceInput(ev.target.value);
                  setInlineEdgeEdit((prev) =>
                    prev ? { ...prev, value: sanitized } : null
                  );
                }}
                onKeyDown={(ev) => {
                  if (isImeComposing(ev)) return;
                  if (ev.key === "Enter") {
                    ev.preventDefault();
                    ev.stopPropagation();
                    commitInlineEdgeEdit();
                  } else if (ev.key === "Escape") {
                    ev.preventDefault();
                    ev.stopPropagation();
                    setInlineEdgeEdit(null);
                  } else if (ev.key === "ArrowUp") {
                    ev.preventDefault();
                    stepInlineEdgeEdit(1, ev.shiftKey);
                  } else if (ev.key === "ArrowDown") {
                    ev.preventDefault();
                    stepInlineEdgeEdit(-1, ev.shiftKey);
                  }
                }}
              />
              <span
                style={{
                  fontSize: "10px",
                  color: "#94a3b8",
                  paddingRight: 2,
                  userSelect: "none",
                }}
              >
                m
              </span>
              <span className="map-inline-edge-walk-hint">
                {formatTravelDuration(
                  activeInlinePreviewMeters,
                  activeInlineEdge.speedModifier
                )}
              </span>
              <button
                type="button"
                className="map-inline-edge-stepper"
                aria-label="Increase distance"
                title={`Increase (+${inlineIncStep}m, Shift +1m)`}
                onMouseDown={(ev) => {
                  ev.preventDefault();
                  ev.stopPropagation();
                }}
                onPointerDown={(ev) => ev.stopPropagation()}
                onClick={(ev) => {
                  ev.stopPropagation();
                  stepInlineEdgeEdit(1, ev.shiftKey);
                }}
              >
                +
              </button>
            </div>
          )}

          {/* Mobile two-tap port reassignment banner */}
          {armedTouchPort && activePortPreview && (
            <div
              role="status"
              data-testid="map-touch-port-reassign-bar"
              onPointerDown={(e) => e.stopPropagation()}
              style={{
                position: "absolute",
                top: 10,
                left: "50%",
                transform: "translateX(-50%)",
                maxWidth: "calc(100% - 24px)",
                display: "inline-flex",
                alignItems: "center",
                gap: 8,
                background: "rgba(15, 23, 42, 0.95)",
                border: "1px solid #fbbf24",
                color: "#fef3c7",
                padding: "5px 10px",
                borderRadius: 8,
                fontSize: "0.72rem",
                fontWeight: 600,
                boxShadow: "0 4px 14px rgba(0, 0, 0, 0.55)",
                zIndex: 22,
              }}
            >
              <span>
                {activePortPreview.tooltipText} ·{" "}
                {(armedTouchPort.edgeCount ?? 1) >= 2
                  ? `Tap ${armedTouchPort.slot} again to cycle links`
                  : `Tap another port to move, or tap ${armedTouchPort.slot} again to inspect`}
              </span>
              {onStartTouchPortLink && (
                <button
                  type="button"
                  className="btn btn-cyan"
                  style={{ padding: "2px 7px", fontSize: "0.68rem" }}
                  onClick={() => {
                    const { locationId, slot } = armedTouchPort;
                    setArmedTouchPort(null);
                    onStartTouchPortLink(locationId, slot);
                  }}
                >
                  + Link
                </button>
              )}
              <button
                type="button"
                className="btn"
                style={{ padding: "2px 7px", fontSize: "0.68rem" }}
                onClick={() => setArmedTouchPort(null)}
              >
                Cancel
              </button>
            </div>
          )}

          {/* Drop target validation banner */}
          {nodeDrag?.hasMoved && nodeDrag.hoverTarget && (
            <div
              style={{
                position: "absolute",
                top: 10,
                left: "50%",
                transform: "translateX(-50%)",
                background: nodeDrag.hoverTarget.valid
                  ? "rgba(6, 78, 59, 0.92)"
                  : "rgba(136, 19, 55, 0.94)",
                border: `1px solid ${
                  nodeDrag.hoverTarget.valid ? "#10b981" : "#f43f5e"
                }`,
                color: nodeDrag.hoverTarget.valid ? "#a7f3d0" : "#fecdd3",
                padding: "5px 12px",
                borderRadius: 6,
                fontSize: "0.73rem",
                fontWeight: 600,
                pointerEvents: "none",
                zIndex: 20,
              }}
            >
              {nodeDrag.hoverTarget.valid
                ? nodeDrag.hoverTarget.kind === "container"
                  ? "Release to move inside container"
                  : "Release to group into a new Level 1 container"
                : nodeDrag.hoverTarget.reason || "Invalid drop target"}
            </div>
          )}

          {isAutoLayoutPreviewing && onApplyAutoLayout && onResetAutoLayout && (
            <div
              className="map-auto-layout-preview-bar"
              role="region"
              aria-label="Auto-layout preview controls"
              data-testid="map-auto-layout-preview-bar"
              onPointerDown={(e) => e.stopPropagation()}
            >
              <span className="map-auto-layout-preview-label">
                <LayoutGrid size={13} aria-hidden="true" />
                <span>Auto-Layout Preview (Current View)</span>
              </span>
              <div className="map-auto-layout-preview-actions">
                <button
                  type="button"
                  className="btn btn-cyan map-auto-layout-preview-btn"
                  onClick={onApplyAutoLayout}
                  data-testid="map-auto-layout-apply-btn"
                >
                  <Check size={13} />
                  <span>Apply</span>
                </button>
                <button
                  type="button"
                  className="btn map-auto-layout-preview-btn"
                  onClick={onResetAutoLayout}
                  data-testid="map-auto-layout-reset-btn"
                >
                  <RotateCcw size={13} />
                  <span>Reset</span>
                </button>
              </div>
            </div>
          )}

          {reconcilePreview &&
            onApplyReconcilePreview &&
            onCancelReconcilePreview && (
              <div
                className="map-auto-layout-preview-bar"
                role="region"
                aria-label="Distance reconciliation preview controls"
                data-testid="map-reconcile-preview-bar"
                onPointerDown={(e) => e.stopPropagation()}
              >
                <span className="map-auto-layout-preview-label">
                  <Sparkles size={13} aria-hidden="true" />
                  <span>
                    Reconcile Distances ({reconcilePreview.adjustments.length}{" "}
                    link{reconcilePreview.adjustments.length === 1 ? "" : "s"})
                  </span>
                </span>
                <div className="map-auto-layout-preview-actions">
                  <button
                    type="button"
                    className="btn btn-cyan map-auto-layout-preview-btn"
                    onClick={onApplyReconcilePreview}
                    data-testid="map-reconcile-apply-btn"
                  >
                    <Check size={13} />
                    <span>Apply</span>
                  </button>
                  <button
                    type="button"
                    className="btn map-auto-layout-preview-btn"
                    onClick={onCancelReconcilePreview}
                    data-testid="map-reconcile-cancel-btn"
                  >
                    <X size={13} />
                    <span>Cancel</span>
                  </button>
                </div>
              </div>
            )}

          {/* Transient feedback pill */}
          {statusNotice && !nodeDrag?.hasMoved && (
            <div
              style={{
                position: "absolute",
                top: 10,
                right: 10,
                background: "rgba(15, 23, 42, 0.92)",
                border: "1px solid rgba(56, 189, 248, 0.4)",
                color: "#e2e8f0",
                padding: "5px 10px",
                borderRadius: 6,
                fontSize: "0.72rem",
                display: "flex",
                alignItems: "center",
                gap: 8,
                zIndex: 20,
              }}
            >
              <span>{statusNotice}</span>
              <button
                type="button"
                onClick={() => setStatusNotice(null)}
                style={{
                  background: "none",
                  border: "none",
                  color: "var(--text-muted)",
                  cursor: "pointer",
                  padding: 0,
                }}
              >
                <X size={12} />
              </button>
            </div>
          )}

          {/* Mobile Top-Left Floating Undo & Error-Only Validation Pills */}
          {((undoCount > 0 && !isMutatingLocked && onUndo) ||
            Boolean(validationMessage) ||
            unreachableCount > 0) && (
            <div
              className="map-canvas-tl-mobile"
              onPointerDown={(e) => e.stopPropagation()}
            >
              {undoCount > 0 && !isMutatingLocked && onUndo && (
                <button
                  type="button"
                  className="btn map-mobile-pill-btn map-mobile-pill-btn--amber"
                  onClick={onUndo}
                  title="Undo last map change"
                  aria-label={`Undo (${undoCount})`}
                >
                  <RotateCcw size={13} />
                  <span>Undo ({undoCount})</span>
                </button>
              )}
              {(validationMessage || unreachableCount > 0) && (
                <button
                  type="button"
                  className="btn map-mobile-pill-btn map-mobile-pill-btn--warn"
                  onClick={onFocusInvalid}
                  title={
                    validationMessage ||
                    "Some nodes cannot reach/return from the Starting Location."
                  }
                >
                  <AlertTriangle size={13} />
                  <span>
                    {validationMessage
                      ? validationMessage
                      : `${unreachableCount} Unlinked`}
                  </span>
                </button>
              )}
            </div>
          )}

          {/* Floating Bottom-Left Legend (Desktop) & ? / + Controls (Mobile) */}
          <div
            className="map-canvas-bl-controls"
            onPointerDown={(e) => e.stopPropagation()}
          >
            <div className="map-legend-desktop">
              <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                <strong style={{ color: "#f59e0b" }}>■</strong>{" "}
                {mode === "campaign" ? "Current / Start" : "Starting Location"}
              </span>
              <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                <DoorOpen size={11} color="#22d3ee" /> Portal
              </span>
              <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                <Layers size={11} color="#fbbf24" /> Container
              </span>
              <span className="map-legend-hint">
                Drag nodes · Middle-drag to pan · Drag ports to link · Click link to inspect · Shift+click badge for travel time · Double-click distance to edit
              </span>
            </div>

            {showMobileLegend && (
              <div
                className="map-mobile-legend-popover"
                role="dialog"
                aria-label="Map Legend"
              >
                <div className="map-mobile-legend-header">
                  <span>Map Legend</span>
                  <button
                    type="button"
                    className="btn"
                    style={{ padding: "2px 5px" }}
                    aria-label="Close map legend"
                    onClick={() => setShowMobileLegend(false)}
                  >
                    <X size={12} />
                  </button>
                </div>
                <div className="map-mobile-legend-items">
                  <span>
                    <strong style={{ color: "#f59e0b" }}>■</strong>{" "}
                    {mode === "campaign" ? "Current / Start" : "Starting Location"}
                  </span>
                  <span>
                    <DoorOpen size={11} color="#22d3ee" /> Portal
                  </span>
                  <span>
                    <Layers size={11} color="#fbbf24" /> Container
                  </span>
                </div>
                <div className="map-mobile-legend-gestures">
                  Drag to pan · Pinch or double-tap empty map to zoom · Tap node to select · Drag ports to link
                </div>
              </div>
            )}

            {showMobileAddMenu && !isMutatingLocked && onQuickAdd && (
              <div
                className="map-mobile-add-menu"
                role="menu"
                aria-label="Add map element"
              >
                <button
                  type="button"
                  role="menuitem"
                  className="btn map-mobile-add-item"
                  onClick={() => {
                    onQuickAdd("location");
                    setShowMobileAddMenu(false);
                  }}
                >
                  <MapPin size={13} color="#22d3ee" />
                  <span>+ Location</span>
                </button>
                <button
                  type="button"
                  role="menuitem"
                  className="btn map-mobile-add-item"
                  disabled={!canAddContainerHere}
                  title={
                    !canAddContainerHere
                      ? "Level 1 containers cannot hold nested containers"
                      : "Add Container"
                  }
                  onClick={() => {
                    if (!canAddContainerHere) return;
                    onQuickAdd("container");
                    setShowMobileAddMenu(false);
                  }}
                >
                  <Layers size={13} color="#fbbf24" />
                  <span>+ Container</span>
                </button>
              </div>
            )}

            <div className="map-mobile-fab-row">
              <button
                type="button"
                className={`btn map-mobile-fab${showMobileLegend ? " active" : ""}`}
                aria-label="Toggle map legend"
                aria-expanded={showMobileLegend}
                title="Map Legend"
                onClick={() => {
                  setShowMobileAddMenu(false);
                  setShowMobileLegend((v) => !v);
                }}
              >
                <HelpCircle size={16} />
              </button>
              {!isMutatingLocked && onQuickAdd && (
                <button
                  type="button"
                  className={`btn map-mobile-fab map-mobile-fab--accent${showMobileAddMenu ? " active" : ""}`}
                  aria-label="Add map element"
                  aria-expanded={showMobileAddMenu}
                  title="Add Location, Hub, or Container"
                  onClick={() => {
                    setShowMobileLegend(false);
                    setShowMobileAddMenu((v) => !v);
                  }}
                >
                  <Plus size={17} />
                </button>
              )}
            </div>
          </div>

          {/* Floating Bottom-Right Center Icon (All Viewports) + Zoom Indicator Pill (Desktop) */}
          <div
            className="map-canvas-br-controls"
            onPointerDown={(e) => e.stopPropagation()}
          >
            {handleCenter && (
              <button
                type="button"
                className="btn map-canvas-center-btn"
                onClick={handleCenter}
                title="Center on Selected / Active Location"
                aria-label="Center on Selected / Active Location"
              >
                <Crosshair size={16} />
              </button>
            )}

            <div
              data-testid="canvas-zoom-indicator"
              aria-label="Canvas Zoom Indicator"
              className="map-canvas-zoom-pill"
            >
              <button
                type="button"
                disabled={zoom <= MIN_MAP_ZOOM}
                onClick={() => setZoom((z) => clampZoom(z - 0.15))}
                title="Zoom Out"
                aria-label="Canvas Zoom Out"
                style={{
                  background: "transparent",
                  border: "none",
                  color:
                    zoom <= MIN_MAP_ZOOM
                      ? "var(--text-muted)"
                      : "var(--text-secondary)",
                  padding: "4px 7px",
                  cursor: zoom <= MIN_MAP_ZOOM ? "not-allowed" : "pointer",
                  fontWeight: 700,
                }}
              >
                −
              </button>
              <button
                type="button"
                onClick={() => setZoom(1)}
                title="Click to reset zoom to 100%"
                aria-label={`Canvas zoom ${Math.round(zoom * 100)}%`}
                style={{
                  background: "transparent",
                  border: "none",
                  borderLeft: "1px solid var(--border-subtle)",
                  borderRight: "1px solid var(--border-subtle)",
                  color:
                    Math.round(zoom * 100) === 100
                      ? "var(--text-secondary)"
                      : "var(--accent-cyan)",
                  padding: "4px 8px",
                  cursor: "pointer",
                  fontWeight: 700,
                  minWidth: 44,
                }}
              >
                {Math.round(zoom * 100)}%
              </button>
              <button
                type="button"
                disabled={zoom >= MAX_MAP_ZOOM}
                onClick={() => setZoom((z) => clampZoom(z + 0.15))}
                title="Zoom In"
                aria-label="Canvas Zoom In"
                style={{
                  background: "transparent",
                  border: "none",
                  color:
                    zoom >= MAX_MAP_ZOOM
                      ? "var(--text-muted)"
                      : "var(--text-secondary)",
                  padding: "4px 7px",
                  cursor: zoom >= MAX_MAP_ZOOM ? "not-allowed" : "pointer",
                  fontWeight: 700,
                }}
              >
                +
              </button>
            </div>
          </div>
  </>
);
