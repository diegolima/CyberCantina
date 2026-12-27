import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  CopyPlus,
  ExternalLink,
  Pencil,
  Plus,
  Trash2,
  UserPlus,
  Users,
} from "lucide-react";
import { api } from "../../api";
import type {
  BundledCharacterModalState,
  BundledCharacterSyncEvent,
} from "../../hooks/useWorkspaceModalSync";
import type {
  AppSettings,
  CharacterRecord,
  WorldCastCreatePayload,
  WorldRecord,
} from "../../types";
import { CharacterInspectorModal } from "../character/CharacterInspectorModal";
import { WorldCastQuickEditor } from "./WorldCastQuickEditor";

export interface WorldCastTabProps {
  isActive: boolean;
  mode: "inspector" | "wizard" | "campaign";
  world: WorldRecord;
  isDirty: boolean;
  appSettings?: AppSettings | null;
  isAdmin?: boolean;
  onWorldMutated: (updated: WorldRecord) => void;
  renderBundledCharWorkspaceGmTrigger?: (
    char: CharacterRecord,
    world: { id: string; name: string }
  ) => React.ReactNode;
  onRestoreWorldWorkspaceGmContext?: (
    world: { id: string; name: string },
    expectedCharId?: string
  ) => void;
  onRemapBundledCharWorkspaceGmContext?: (
    oldId: string,
    newId: string,
    newLabel: string
  ) => void;
  onBundledCharModalStateChange?: (state: BundledCharacterModalState) => void;
  worldCastSyncRevision?: number;
  bundledCastSyncRevision?: number;
  lastBundledCharacterSync?: BundledCharacterSyncEvent | null;
}

export const WorldCastTab: React.FC<WorldCastTabProps> = ({
  isActive,
  mode,
  world,
  isDirty,
  appSettings = null,
  isAdmin = false,
  onWorldMutated,
  renderBundledCharWorkspaceGmTrigger,
  onRestoreWorldWorkspaceGmContext,
  onRemapBundledCharWorkspaceGmContext,
  onBundledCharModalStateChange,
  worldCastSyncRevision = 0,
  bundledCastSyncRevision = 0,
  lastBundledCharacterSync = null,
}) => {
  const [castList, setCastList] = useState<CharacterRecord[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [editorMode, setEditorMode] = useState<"closed" | "create" | "edit">(
    "closed"
  );
  const [editingChar, setEditingChar] = useState<CharacterRecord | null>(null);
  const [quickEditDirty, setQuickEditDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [fullSheetChar, setFullSheetChar] = useState<CharacterRecord | null>(
    null
  );
  const [fullSheetDirty, setFullSheetDirty] = useState(false);
  const [showCopyFromLib, setShowCopyFromLib] = useState(false);
  const [libraryChoices, setLibraryChoices] = useState<CharacterRecord[]>([]);
  const [copyingLibId, setCopyingLibId] = useState<string | null>(null);
  const [copiedToLibId, setCopiedToLibId] = useState<string | null>(null);

  const loadCast = useCallback(async () => {
    if (!world.id || mode !== "inspector") return;
    setLoading(true);
    setError(null);
    try {
      const items = await api.listWorldCast(world.id);
      setCastList(items);
    } catch (err) {
      setError(String(err));
    } finally {
      setLoading(false);
    }
  }, [world.id, mode]);

  const refreshWorldAfterCastMutation = useCallback(async () => {
    try {
      const freshWorld = await api.getWorld(world.id);
      onWorldMutated(freshWorld);
    } catch {
      // Cast list stays current; world count refreshes on next fetch.
    }
  }, [world.id, onWorldMutated]);

  useEffect(() => {
    if (isActive && mode === "inspector") {
      loadCast();
    }
  }, [isActive, mode, loadCast, worldCastSyncRevision]);

  const onBundledStateRef = useRef(onBundledCharModalStateChange);
  onBundledStateRef.current = onBundledCharModalStateChange;

  useEffect(() => {
    if (fullSheetChar) {
      onBundledStateRef.current?.({
        isOpen: true,
        entityId: fullSheetChar.id,
        worldId: world.id,
        surface: "full_sheet",
        isDirty: fullSheetDirty,
      });
      return;
    }
    if (editorMode === "edit" && editingChar) {
      onBundledStateRef.current?.({
        isOpen: true,
        entityId: editingChar.id,
        worldId: world.id,
        surface: "quick_edit",
        isDirty: quickEditDirty,
      });
      return;
    }
    onBundledStateRef.current?.({
      isOpen: false,
      entityId: null,
      worldId: null,
      surface: null,
      isDirty: false,
    });
  }, [fullSheetChar, fullSheetDirty, editorMode, editingChar, quickEditDirty, world.id]);

  useEffect(() => {
    return () => {
      onBundledStateRef.current?.({
        isOpen: false,
        entityId: null,
        worldId: null,
        surface: null,
        isDirty: false,
      });
    };
  }, []);

  const lastProcessedSyncRevRef = useRef(0);
  useEffect(() => {
    if (!lastBundledCharacterSync || lastBundledCharacterSync.rev <= 0) return;
    if (lastBundledCharacterSync.rev === lastProcessedSyncRevRef.current) return;
    const { oldId, updatedChar, worldId } = lastBundledCharacterSync;
    const matchesOpenTarget =
      worldId === world.id ||
      (oldId !== null && (fullSheetChar?.id === oldId || editingChar?.id === oldId));
    if (!matchesOpenTarget) return;
    lastProcessedSyncRevRef.current = lastBundledCharacterSync.rev;
    if (updatedChar) {
      if (fullSheetChar && (fullSheetChar.id === oldId || fullSheetChar.id === updatedChar.id)) {
        setFullSheetChar(updatedChar);
        setFullSheetDirty(false);
      }
      if (editingChar && (editingChar.id === oldId || editingChar.id === updatedChar.id)) {
        setEditingChar(updatedChar);
        setQuickEditDirty(false);
      }
    }
    void loadCast();
    void refreshWorldAfterCastMutation();
  }, [
    lastBundledCharacterSync,
    world.id,
    fullSheetChar,
    editingChar,
    loadCast,
    refreshWorldAfterCastMutation,
  ]);

  const locNameMap = useMemo(
    () => new Map(world.locations.map((l) => [l.id, l.name])),
    [world.locations]
  );

  if (!isActive || mode !== "inspector") {
    return null;
  }

  const handleSaveQuickEditor = async (
    payload: WorldCastCreatePayload,
    pendingPortraitBlob: Blob | null
  ) => {
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const wasEditingId = editorMode === "edit" ? editingChar?.id : undefined;
      let saved =
        wasEditingId && editingChar
          ? await api.updateWorldCastMember(world.id, editingChar.id, payload)
          : await api.createWorldCastMember(world.id, payload);
      if (pendingPortraitBlob) {
        saved = await api.uploadCharacterPortrait(
          saved.id,
          "default",
          pendingPortraitBlob
        );
      }
      await loadCast();
      await refreshWorldAfterCastMutation();
      setEditorMode("closed");
      setEditingChar(null);
      setQuickEditDirty(false);
      if (wasEditingId) {
        onRestoreWorldWorkspaceGmContext?.(
          { id: world.id, name: world.name },
          wasEditingId
        );
      }
      setNotice(`Saved "${saved.name}" to world cast.`);
    } catch (err) {
      setError(String(err));
    } finally {
      setSaving(false);
    }
  };

  const handleOpenCopyFromLibrary = async () => {
    setShowCopyFromLib((prev) => !prev);
    if (!showCopyFromLib) {
      try {
        const libs = await api.listCharacters();
        setLibraryChoices(libs.filter((c) => !c.pending_deletion));
      } catch (err) {
        setError(String(err));
      }
    }
  };

  const handleImportFromLibrary = async (sourceCharId: string) => {
    setCopyingLibId(sourceCharId);
    setError(null);
    setNotice(null);
    try {
      const cloned = await api.importLibraryCharacterToWorldCast(world.id, {
        source_character_id: sourceCharId,
      });
      await loadCast();
      await refreshWorldAfterCastMutation();
      setShowCopyFromLib(false);
      setNotice(`Cloned "${cloned.name}" into world cast.`);
    } catch (err) {
      setError(String(err));
    } finally {
      setCopyingLibId(null);
    }
  };

  const handleCopyToLibrary = async (char: CharacterRecord) => {
    setError(null);
    setNotice(null);
    try {
      const cloned = await api.copyCharacterToLibrary(char.id);
      setCopiedToLibId(char.id);
      await refreshWorldAfterCastMutation();
      setNotice(`Copied "${cloned.name}" to your main Character Library.`);
    } catch (err) {
      setError(String(err));
    }
  };

  const handleDeleteCastMember = async (char: CharacterRecord) => {
    if (
      typeof window !== "undefined" &&
      typeof window.confirm === "function" &&
      !window.confirm(
        `Remove "${char.name}" from this world's bundled cast? Active campaigns using them remain unaffected.`
      )
    ) {
      return;
    }
    setError(null);
    setNotice(null);
    try {
      await api.deleteWorldCastMember(world.id, char.id);
      await loadCast();
      await refreshWorldAfterCastMutation();
      if (editingChar?.id === char.id) {
        setEditorMode("closed");
        setEditingChar(null);
        setQuickEditDirty(false);
      }
      if (fullSheetChar?.id === char.id) {
        setFullSheetChar(null);
        setFullSheetDirty(false);
      }
      onRestoreWorldWorkspaceGmContext?.(
        { id: world.id, name: world.name },
        char.id
      );
      setNotice(`Removed "${char.name}" from world cast.`);
    } catch (err) {
      setError(String(err));
    }
  };

  return (
    <div
      className="world-cast-tab"
      style={{ display: "flex", flexDirection: "column", gap: 12 }}
    >
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          flexWrap: "wrap",
          gap: 8,
        }}
      >
        <div style={{ fontSize: "0.82rem", color: "var(--text-secondary)" }}>
          Supporting locals &amp; NPCs bundled with <strong>{world.name}</strong>.
          Excluded from your main Characters list and kept spoiler-free until met in play.
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <button
            type="button"
            className="btn"
            onClick={handleOpenCopyFromLibrary}
            style={{ display: "inline-flex", alignItems: "center", gap: 6 }}
          >
            <UserPlus size={14} />
            <span>Copy from Library</span>
          </button>
          <button
            type="button"
            className="btn btn-amber"
            onClick={() => {
              setEditingChar(null);
              setEditorMode("create");
              setShowCopyFromLib(false);
            }}
            style={{ display: "inline-flex", alignItems: "center", gap: 6 }}
          >
            <Plus size={14} />
            <span>Add Supporting Character</span>
          </button>
        </div>
      </div>

      {isDirty && (
        <div
          className="cog-step"
          style={{
            borderColor: "rgba(245, 158, 11, 0.4)",
            fontSize: "0.78rem",
            display: "flex",
            alignItems: "center",
            gap: 8,
          }}
        >
          <AlertTriangle size={14} color="var(--accent-amber)" />
          <span>
            You have unsaved World Sheet edits. Save World changes before referencing newly added locations in a cast member&apos;s starting room or routine.
          </span>
        </div>
      )}

      {notice && (
        <div
          className="badge badge-emerald"
          style={{ alignSelf: "flex-start", fontSize: "0.78rem", padding: "4px 10px" }}
        >
          {notice}
        </div>
      )}

      {error && editorMode === "closed" && (
        <div className="save-world-error-banner" role="alert">
          {error}
        </div>
      )}

      {showCopyFromLib && (
        <div
          style={{
            border: "1px solid var(--border-subtle)",
            background: "var(--bg-card)",
            borderRadius: 8,
            padding: 12,
            display: "flex",
            flexDirection: "column",
            gap: 8,
          }}
        >
          <div style={{ fontSize: "0.82rem", fontWeight: 600 }}>
            Clone a Character from your Library into this World&apos;s Cast
          </div>
          {libraryChoices.length === 0 ? (
            <div style={{ fontSize: "0.78rem", color: "var(--text-muted)" }}>
              No library characters available to clone.
            </div>
          ) : (
            <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
              {libraryChoices.map((lib) => (
                <button
                  key={lib.id}
                  type="button"
                  className="btn"
                  disabled={copyingLibId === lib.id}
                  onClick={() => handleImportFromLibrary(lib.id)}
                  style={{ fontSize: "0.78rem" }}
                >
                  {copyingLibId === lib.id
                    ? "Cloning..."
                    : `${lib.name}${lib.tagline ? ` — ${lib.tagline}` : ""}`}
                </button>
              ))}
            </div>
          )}
        </div>
      )}

      {editorMode !== "closed" && (
        <WorldCastQuickEditor
          key={`${editingChar?.id ?? "new-cast"}:${bundledCastSyncRevision}`}
          world={world}
          editingChar={editingChar}
          saving={saving}
          error={error}
          workspaceGmTrigger={
            editingChar && renderBundledCharWorkspaceGmTrigger
              ? renderBundledCharWorkspaceGmTrigger(editingChar, {
                  id: world.id,
                  name: world.name,
                })
              : undefined
          }
          onDirtyChange={setQuickEditDirty}
          onCancel={() => {
            const prevEditId = editorMode === "edit" ? editingChar?.id : undefined;
            setEditorMode("closed");
            setEditingChar(null);
            setQuickEditDirty(false);
            setError(null);
            if (prevEditId) {
              onRestoreWorldWorkspaceGmContext?.(
                { id: world.id, name: world.name },
                prevEditId
              );
            }
          }}
          onSubmit={handleSaveQuickEditor}
          onOpenFullSheet={
            editingChar
              ? () => {
                  setFullSheetChar(editingChar);
                  setFullSheetDirty(false);
                  setEditorMode("closed");
                  setQuickEditDirty(false);
                }
              : undefined
          }
        />
      )}

      {loading ? (
        <div style={{ fontSize: "0.82rem", color: "var(--text-muted)" }}>
          Loading world cast...
        </div>
      ) : castList.length === 0 ? (
        <div
          style={{
            border: "1px dashed var(--border-subtle)",
            borderRadius: 8,
            padding: 18,
            textAlign: "center",
            color: "var(--text-muted)",
            fontSize: "0.82rem",
          }}
        >
          <Users size={22} style={{ marginBottom: 6, opacity: 0.7 }} />
          <div>No bundled supporting cast added to this world yet.</div>
        </div>
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          {castList.map((char) => {
            const locName = char.default_starting_location_id
              ? locNameMap.get(char.default_starting_location_id) ??
                "Unknown room"
              : "World Starting Location";
            const routineStops = char.default_routine?.routine_entries?.length ?? 0;
            const aliases = char.address_aliases ?? [];
            const portraitUrl = char.portraits?.default ?? null;
            return (
              <div
                key={char.id}
                className="world-cast-card"
                style={{
                  border: "1px solid var(--border-subtle)",
                  background: "var(--bg-card)",
                  borderRadius: 8,
                  padding: "10px 12px",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 12,
                  flexWrap: "wrap",
                }}
              >
                <div style={{ display: "flex", alignItems: "center", gap: 10, minWidth: 220, flex: 1 }}>
                  {portraitUrl ? (
                    <img
                      src={portraitUrl}
                      alt={char.name}
                      loading="lazy"
                      decoding="async"
                      width={40}
                      height={40}
                      style={{
                        width: 40,
                        height: 40,
                        borderRadius: 8,
                        objectFit: "cover",
                      }}
                    />
                  ) : (
                    <div
                      style={{
                        width: 40,
                        height: 40,
                        borderRadius: 8,
                        background: "var(--bg-card-hover)",
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "center",
                        color: "var(--text-muted)",
                      }}
                    >
                      <Users size={16} />
                    </div>
                  )}
                  <div style={{ display: "flex", flexDirection: "column", gap: 3 }}>
                    <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                      <strong style={{ fontSize: "0.88rem" }}>{char.name}</strong>
                      {char.tagline && (
                        <span style={{ fontSize: "0.78rem", color: "var(--text-secondary)" }}>
                          — {char.tagline}
                        </span>
                      )}
                    </div>
                    <div style={{ display: "flex", gap: 6, flexWrap: "wrap", fontSize: "0.72rem" }}>
                      <span className="badge">{locName}</span>
                      {routineStops > 0 && (
                        <span className="badge badge-cyan">
                          {routineStops} routine stop{routineStops === 1 ? "" : "s"}
                        </span>
                      )}
                      {aliases.slice(0, 4).map((alias) => (
                        <span key={alias} className="badge badge-amber">
                          @{alias}
                        </span>
                      ))}
                      {aliases.length > 4 && (
                        <span className="badge">+{aliases.length - 4} more</span>
                      )}
                    </div>
                  </div>
                </div>

                <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                  <button
                    type="button"
                    className="btn"
                    onClick={() => {
                      setEditingChar(char);
                      setEditorMode("edit");
                      setShowCopyFromLib(false);
                    }}
                    title="Quick Edit"
                    style={{ fontSize: "0.76rem", display: "inline-flex", alignItems: "center", gap: 4 }}
                  >
                    <Pencil size={12} />
                    <span>Edit</span>
                  </button>
                  <button
                    type="button"
                    className="btn"
                    onClick={() => setFullSheetChar(char)}
                    title="Open Full Character Sheet"
                    style={{ fontSize: "0.76rem", display: "inline-flex", alignItems: "center", gap: 4 }}
                  >
                    <ExternalLink size={12} />
                    <span>Full Sheet</span>
                  </button>
                  <button
                    type="button"
                    className="btn"
                    onClick={() => handleCopyToLibrary(char)}
                    title="Copy a standalone copy into your main Character Library"
                    style={{ fontSize: "0.76rem", display: "inline-flex", alignItems: "center", gap: 4 }}
                  >
                    <CopyPlus size={12} />
                    <span>
                      {copiedToLibId === char.id ? "Copied" : "Copy to Library"}
                    </span>
                  </button>
                  <button
                    type="button"
                    className="btn btn-danger"
                    onClick={() => handleDeleteCastMember(char)}
                    aria-label={`Delete ${char.name}`}
                    title="Remove from World Cast"
                    style={{ fontSize: "0.76rem", display: "inline-flex", alignItems: "center" }}
                  >
                    <Trash2 size={12} />
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {fullSheetChar && (
        <CharacterInspectorModal
          key={`${fullSheetChar.id}:${bundledCastSyncRevision}`}
          character={fullSheetChar}
          worlds={[world]}
          appSettings={appSettings}
          isAdmin={isAdmin}
          onDirtyChange={setFullSheetDirty}
          workspaceGmTrigger={renderBundledCharWorkspaceGmTrigger?.(
            fullSheetChar,
            { id: world.id, name: world.name }
          )}
          onClose={() => {
            const closingId = fullSheetChar.id;
            setFullSheetChar(null);
            setFullSheetDirty(false);
            onRestoreWorldWorkspaceGmContext?.(
              {
                id: world.id,
                name: world.name,
              },
              closingId
            );
          }}
          onSaved={async (updatedChar, closeModal = true) => {
            const prevId = fullSheetChar.id;
            await loadCast();
            await refreshWorldAfterCastMutation();
            if (closeModal) {
              setFullSheetChar(null);
              setFullSheetDirty(false);
              onRestoreWorldWorkspaceGmContext?.(
                {
                  id: world.id,
                  name: world.name,
                },
                prevId
              );
            } else {
              setFullSheetChar(updatedChar);
              setFullSheetDirty(false);
              onRemapBundledCharWorkspaceGmContext?.(
                prevId,
                updatedChar.id,
                updatedChar.name
              );
            }
          }}
        />
      )}
    </div>
  );
};
