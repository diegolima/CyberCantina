import React, { useEffect, useRef, useState } from "react";
import { FolderPlus, X } from "lucide-react";
import { useModalDialog } from "../../../hooks/useModalDialog";
import type { LocationNode } from "../../../types";

export interface GroupIntoContainerState {
  draggedLoc: LocationNode;
  targetLoc: LocationNode;
  parentContainerId: string | null;
}

export interface GroupIntoContainerModalProps {
  state: GroupIntoContainerState | null;
  onCancel: () => void;
  onConfirm: (containerName: string) => void;
}

export const GroupIntoContainerModal: React.FC<GroupIntoContainerModalProps> = ({
  state,
  onCancel,
  onConfirm,
}) => {
  const [name, setName] = useState("");
  const dialogRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (state) {
      setName(state.targetLoc.name);
    }
  }, [state]);

  useModalDialog({
    isOpen: Boolean(state),
    onClose: onCancel,
    dialogRef,
  });

  if (!state) return null;

  return (
    <div
      ref={dialogRef}
      tabIndex={-1}
      className="map-inner-dialog-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="Group Locations into Container"
      style={{
        position: "absolute",
        inset: 0,
        background: "rgba(9, 13, 22, 0.82)",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        zIndex: 35,
        padding: 16,
      }}
      onClick={(e) => {
        e.stopPropagation();
        onCancel();
      }}
    >
      <div
        style={{
          width: "min(410px, 95%)",
          background: "var(--bg-card)",
          border: "1px solid rgba(245, 158, 11, 0.5)",
          borderRadius: 8,
          padding: 16,
          display: "flex",
          flexDirection: "column",
          gap: 10,
        }}
        onClick={(e) => e.stopPropagation()}
      >
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            fontSize: "0.88rem",
            fontWeight: 700,
            color: "var(--accent-amber)",
          }}
        >
          <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
            <FolderPlus size={16} /> Group into New Container (L1)
          </span>
          <button
            type="button"
            className="btn"
            style={{ padding: "2px 6px" }}
            onClick={onCancel}
            aria-label="Close"
          >
            <X size={13} />
          </button>
        </div>

        <div style={{ fontSize: "0.76rem", color: "var(--text-secondary)", lineHeight: 1.45 }}>
          Place <strong>{state.draggedLoc.name}</strong> and{" "}
          <strong>{state.targetLoc.name}</strong> together inside a new Level 1 container.
        </div>

        <div className="field-group" style={{ gap: 4 }}>
          <label style={{ fontSize: "0.72rem" }}>Container Name</label>
          <input
            className="field-input"
            value={name}
            onChange={(e) => setName(e.target.value)}
            autoFocus
          />
        </div>

        <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, marginTop: 2 }}>
          <button
            type="button"
            className="btn"
            style={{ padding: "5px 11px", fontSize: "0.75rem" }}
            onClick={onCancel}
          >
            Cancel
          </button>
          <button
            type="button"
            className="btn btn-amber"
            disabled={!name.trim()}
            style={{ padding: "5px 12px", fontSize: "0.75rem" }}
            onClick={() => onConfirm(name.trim())}
          >
            Confirm Container
          </button>
        </div>
      </div>
    </div>
  );
};
