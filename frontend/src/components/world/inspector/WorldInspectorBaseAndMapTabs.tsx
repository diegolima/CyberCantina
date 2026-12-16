import React, { useRef, useState } from "react";
import { ArrowLeft, Plus, Sparkles } from "lucide-react";
import type {
  CharacterRecord,
  CharacterStateSnapshot,
  CodexReturnTarget,
  EdgeBranchLockUpdatePayload,
  LocationContainer,
  LocationEdge,
  LocationLoreNodeDraft,
  LocationNode,
  LocationProp,
  LoreNode,
  MechanicsTopicId,
  PartyRecord,
  PersonaRecord,
  PersonaTurnStateSnapshot,
  WorldGlobalRules,
  WorldMediaItem,
} from "../../../types";
import type { MapExternalFocusRequest, WorldTab } from "../../../types/appShell";
import { extractActivePlayerPartyAccessContext } from "../../../utils/spatialAccessHelpers";
import { SpatialTopologyView } from "../../SpatialTopologyView";
import { ClickToEditField } from "../../shared/ClickToEditField";
import type { CodexCampaignCharacterEntry } from "../codexHelpers";
import { useWorldSheetSubEditor } from "./WorldSheetDirtyContext";

export interface WorldInspectorBaseTabProps {
  activeTab: WorldTab;
  mode: "inspector" | "wizard" | "campaign";
  isCampaignMode: boolean;
  name: string;
  globalRules: WorldGlobalRules;
  onChangeName: (val: string) => void;
  onChangeGlobalRules: (rules: WorldGlobalRules) => void;
  onMarkDirty: () => void;
}

export const WorldInspectorBaseTab: React.FC<WorldInspectorBaseTabProps> = ({
  activeTab,
  mode,
  isCampaignMode,
  name,
  globalRules,
  onChangeName,
  onChangeGlobalRules,
  onMarkDirty,
}) => (
  <div
    style={{
      display: activeTab === "base" ? "flex" : "none",
      flexDirection: "column",
      gap: 14,
    }}
  >
    <div
      style={{
        fontSize: "0.76rem",
        color: "var(--text-secondary)",
        background: "var(--bg-card)",
        padding: "8px 12px",
        borderRadius: 6,
        border: "1px solid var(--border-subtle)",
      }}
    >
      {mode === "wizard"
        ? "Click on any field below to edit it, or switch to the Map and Codex tabs above to customize locations, passages, and GraphRAG lore before committing your world."
        : isCampaignMode
        ? "Base world identity and rules are pinned to this campaign's snapshot. Adjust campaign behavior in the World Settings tab."
        : "Click on any field below to edit it. Active campaigns running in this world remain pinned to their original world snapshot automatically."}
    </div>

    <div className="world-inspector-base-grid">
      <ClickToEditField
        label="World Name"
        value={name}
        readOnly={isCampaignMode}
        onChange={(val) => {
          onChangeName(val);
          onMarkDirty();
        }}
      />
      <ClickToEditField
        label="Genre"
        value={globalRules.genre}
        readOnly={isCampaignMode}
        onChange={(val) => {
          onChangeGlobalRules({ ...globalRules, genre: val });
          onMarkDirty();
        }}
      />
      <ClickToEditField
        label="Starting Clock (YYYY-MM-DD HH:MM)"
        value={globalRules.starting_timestamp}
        readOnly={isCampaignMode}
        onChange={(val) => {
          onChangeGlobalRules({ ...globalRules, starting_timestamp: val });
          onMarkDirty();
        }}
      />
    </div>

    <ClickToEditField
      label="Narrative Tone & Stylistic Atmosphere"
      value={globalRules.tone}
      readOnly={isCampaignMode}
      onChange={(val) => {
        onChangeGlobalRules({ ...globalRules, tone: val });
        onMarkDirty();
      }}
    />

    <ClickToEditField
      label="Setting Overview (Zone 1 Static Prefix)"
      value={globalRules.setting_overview}
      readOnly={isCampaignMode}
      multiline
      rows={3}
      onChange={(val) => {
        onChangeGlobalRules({ ...globalRules, setting_overview: val });
        onMarkDirty();
      }}
    />

    <ClickToEditField
      label="Technology / Magic / World Consistency Rules"
      value={globalRules.tech_or_magic_rules}
      readOnly={isCampaignMode}
      multiline
      rows={2}
      onChange={(val) => {
        onChangeGlobalRules({ ...globalRules, tech_or_magic_rules: val });
        onMarkDirty();
      }}
    />
  </div>
);

export interface WorldInspectorMapTabProps {
  activeTab: WorldTab;
  mode: "inspector" | "wizard" | "campaign";
  isCampaignMode: boolean;
  worldId: string;
  activeWorldId: string;
  name: string;
  globalRules: WorldGlobalRules;
  effectiveContainers: LocationContainer[];
  effectiveLocations: LocationNode[];
  effectiveEdges: LocationEdge[];
  activeLocationId?: string;
  campaignUnlockLore: boolean;
  isMutatingLocked: boolean;
  revealedLoreIds: readonly string[];
  revealedEdgeIds: readonly string[];
  revealedPropIds: readonly string[];
  parties: PartyRecord[];
  characterStates: Record<string, CharacterStateSnapshot>;
  characterRecords: Record<string, CharacterRecord>;
  worldTimestamp: string | null;
  loreNodes: LoreNode[];
  activePersona?: PersonaRecord | null;
  campaignCharacters: CodexCampaignCharacterEntry[];
  visitedContainerIds: string[];
  media: WorldMediaItem[];
  defaultStartingCharsByLocationId?: Record<string, string[]>;
  externalMapFocus: MapExternalFocusRequest | null;
  mapReturnLabel?: string | null;
  onReturnToCodex?: () => void;
  isDirty: boolean;
  saving: boolean;
  onCreateStarterLocation: (loc: LocationNode) => void;
  onOpenReimagine: () => void;
  onSaveCampaignMap?: (payload: {
    containers: LocationContainer[];
    locations: LocationNode[];
    edges: LocationEdge[];
  }) => Promise<void> | void;
  onSaveMapEditor: (closeAfter: boolean) => Promise<boolean>;
  onRequestClose: () => void;
  onChangeGraph: (next: {
    containers: LocationContainer[];
    locations: LocationNode[];
    edges: LocationEdge[];
  }) => void;
  onSaveCampaignLocationLore?: (
    locationId: string,
    drafts: LocationLoreNodeDraft[]
  ) => Promise<void> | void;
  onSaveCampaignContainerLore?: (
    containerId: string,
    drafts: LocationLoreNodeDraft[]
  ) => Promise<void> | void;
  onToggleCampaignLoreReveal?: (
    loreId: string,
    revealed: boolean
  ) => Promise<void> | void;
  onToggleCampaignEdgeReveal?: (
    edgeId: string,
    revealed: boolean
  ) => Promise<void> | void;
  onSaveCampaignLocationProps?: (
    locationId: string,
    props: LocationProp[]
  ) => Promise<void> | void;
  onToggleCampaignPropReveal?: (
    propId: string,
    revealed: boolean
  ) => Promise<void> | void;
  onTransferCampaignProp?: (propId: string, holderId: string) => Promise<void> | void;
  onOpenInternalMechanicsHelp: (
    topicId: MechanicsTopicId,
    returnTarget: CodexReturnTarget
  ) => void;
  onSaveWorldToLibrary?: () => void;
  edgeBlockOverrides?: Readonly<Record<string, boolean>>;
  activePersonaTurnState?: PersonaTurnStateSnapshot | null;
  activePovActorId?: string | null;
  onUpdateEdgeBranchLock?: (
    edgeId: string,
    payload: EdgeBranchLockUpdatePayload
  ) => Promise<unknown> | void;
}

export const WorldInspectorMapTab: React.FC<WorldInspectorMapTabProps> = ({
  activeTab,
  mode,
  isCampaignMode,
  worldId,
  activeWorldId,
  name,
  globalRules,
  effectiveContainers,
  effectiveLocations,
  effectiveEdges,
  activeLocationId,
  campaignUnlockLore,
  isMutatingLocked,
  revealedLoreIds,
  revealedEdgeIds,
  revealedPropIds,
  parties,
  characterStates,
  characterRecords,
  worldTimestamp,
  loreNodes,
  activePersona,
  campaignCharacters,
  visitedContainerIds,
  media,
  defaultStartingCharsByLocationId,
  externalMapFocus,
  mapReturnLabel,
  onReturnToCodex,
  isDirty,
  saving,
  onCreateStarterLocation,
  onOpenReimagine,
  onSaveCampaignMap,
  onSaveMapEditor,
  onRequestClose,
  onChangeGraph,
  onSaveCampaignLocationLore,
  onSaveCampaignContainerLore,
  onToggleCampaignLoreReveal,
  onToggleCampaignEdgeReveal,
  onSaveCampaignLocationProps,
  onToggleCampaignPropReveal,
  onTransferCampaignProp,
  onOpenInternalMechanicsHelp,
  onSaveWorldToLibrary,
  edgeBlockOverrides,
  activePersonaTurnState,
  activePovActorId = null,
  onUpdateEdgeBranchLock,
}) => {
  const [mapDirty, setMapDirty] = useState(false);
  const mapSaveRef = useRef<(() => Promise<boolean>) | null>(null);

  useWorldSheetSubEditor({
    id: "campaign-map",
    tab: "map",
    priority: 20,
    label: "Map",
    missingHandlerError:
      "Unable to save map changes right now. Switch to the Map tab and click Save Map.",
    saveErrorFallback:
      "Unable to save map changes. Review the error banner on the Map tab.",
    isDirty: isCampaignMode && mapDirty,
    getSaveHandler: () => {
      const fn = mapSaveRef.current;
      return fn ? async () => ({ ok: await fn() }) : null;
    },
    enabled: isCampaignMode,
  });

  return (
    <div
    style={{
      display: activeTab === "map" ? "flex" : "none",
      flexDirection: "column",
      gap: 10,
      flex: 1,
      minHeight: 420,
      height: "100%",
    }}
  >
    {effectiveLocations.length === 0 ? (
      <div
        style={{
          padding: 30,
          textAlign: "center",
          background: "var(--bg-deep)",
          borderRadius: 8,
          border: "1px solid var(--border-subtle)",
        }}
      >
        <div style={{ color: "var(--text-muted)", marginBottom: 12 }}>
          No spatial locations defined. Add an initial starting hub or generate a map with AI.
        </div>
        <div style={{ display: "flex", gap: 10, justifyContent: "center", flexWrap: "wrap" }}>
          <button
            type="button"
            className="btn btn-amber"
            onClick={() =>
              onCreateStarterLocation({
                id: `new_loc_${Date.now()}`,
                world_id: worldId,
                name: "Main Plaza / Starting Hub",
                summary: "Central arrival threshold and starting hub.",
                description:
                  "The primary gathering hub and central gateway connecting adjoining sectors.",
                environmental_tags: ["hub", "central", "open"],
                is_starting_location: true,
                is_character_starting_location: false,
              })
            }
          >
            <Plus size={14} /> Create Starting Hub
          </button>
          <button type="button" className="btn btn-purple" onClick={onOpenReimagine}>
            <Sparkles size={14} /> Re-imagine Map with AI
          </button>
        </div>
      </div>
    ) : (
      <>
        {mapReturnLabel && onReturnToCodex && (
          <div className="world-map-return-bar">
            <button
              type="button"
              className="btn btn-sm btn-amber"
              onClick={onReturnToCodex}
            >
              <ArrowLeft size={13} /> Return to {mapReturnLabel}
            </button>
          </div>
        )}
        <SpatialTopologyView
          title={`${name} — Spatial Topology (${effectiveLocations.length} Locations, ${effectiveEdges.length} Passages)`}
          containers={effectiveContainers}
          locations={effectiveLocations}
          edges={effectiveEdges}
          activeLocationId={
            activeLocationId ??
            (effectiveLocations.find((l) => l.is_starting_location)?.id ??
              effectiveLocations[0]?.id ??
              "")
          }
          mode={isCampaignMode ? "campaign" : "editor"}
          isMutatingLocked={
            isCampaignMode && !campaignUnlockLore ? true : isMutatingLocked
          }
          unlockLore={isCampaignMode ? campaignUnlockLore : false}
          revealedLoreIds={revealedLoreIds}
          revealedEdgeIds={revealedEdgeIds}
          revealedPropIds={revealedPropIds}
          parties={parties}
          characterStates={characterStates}
          characterRecords={characterRecords}
          worldTimestamp={worldTimestamp}
          spatialAccessContext={
            isCampaignMode
              ? extractActivePlayerPartyAccessContext({
                  edgeBlockOverrides,
                  parties,
                  characterStates,
                  personaTurnState: activePersonaTurnState,
                  personaSnapshot: activePersona,
                  activeLocationId: activeLocationId ?? null,
                  activePovActorId,
                  onUpdateEdgeBranchLock,
                })
              : null
          }
          worldArtifactLore={loreNodes.filter((ln) => ln.category === "artifact")}
          propTransferTargets={[
            {
              id: activePovActorId ?? "player",
              label: activePersona?.name ? `Player (${activePersona.name})` : "Player",
            },
            ...campaignCharacters.map((c) => ({
              id: c.record.id,
              label: c.record.name,
            })),
          ]}
          onSaveCampaignLocationLore={onSaveCampaignLocationLore}
          onSaveCampaignContainerLore={onSaveCampaignContainerLore}
          onToggleLoreReveal={onToggleCampaignLoreReveal}
          onToggleEdgeReveal={onToggleCampaignEdgeReveal}
          onSaveCampaignLocationProps={onSaveCampaignLocationProps}
          onTogglePropReveal={onToggleCampaignPropReveal}
          onTransferProp={onTransferCampaignProp}
          externalFocusRequest={externalMapFocus}
          worldMedia={media}
          defaultStartingCharsByLocationId={defaultStartingCharsByLocationId}
          visitedContainerIds={visitedContainerIds}
          worldContext={{
            worldId: activeWorldId,
            worldName: name,
            genre: globalRules.genre,
            tone: globalRules.tone,
            settingOverview: globalRules.setting_overview,
          }}
          hasUnsavedChanges={isDirty}
          onDirtyChange={isCampaignMode ? setMapDirty : undefined}
          saveHandleRef={isCampaignMode ? mapSaveRef : undefined}
          isSavingMap={saving}
          onSaveMap={
            isCampaignMode
              ? onSaveCampaignMap
              : mode === "wizard"
              ? undefined
              : () => onSaveMapEditor(false)
          }
          onSaveAndCloseMap={
            isCampaignMode || mode === "wizard"
              ? undefined
              : () => onSaveMapEditor(true)
          }
          onRequestClose={isCampaignMode ? onRequestClose : undefined}
          onChangeGraph={isCampaignMode ? undefined : onChangeGraph}
          onReimagineMap={isCampaignMode ? undefined : onOpenReimagine}
          onSaveWorldToLibrary={isCampaignMode ? onSaveWorldToLibrary : undefined}
          isSaveWorldLocked={isMutatingLocked}
          onOpenMechanicsHelp={(topicId) =>
            onOpenInternalMechanicsHelp(topicId, {
              kind: "tab",
              tab: "map",
              label: "Map",
            })
          }
        />
      </>
    )}
    </div>
  );
};
