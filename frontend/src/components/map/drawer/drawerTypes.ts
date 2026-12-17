import type {
  CharacterRecord,
  CharacterStateSnapshot,
  LocationContainer,
  LocationEdge,
  LocationLoreNodeDraft,
  LocationNode,
  LocationOverrideOptions,
  LocationProp,
  LoreNode,
  MechanicsTopicId,
  PartyRecord,
  WorldMediaItem,
  WorldPromptContext,
} from "../../../types";
import type { PropTransferTarget } from "../MapPropsSection";
import type {
  LinkPairInspectorData,
  ProjectedGhostEdge,
  ProjectedGhostExternalNode,
} from "../topologyProjection";
import type { ConsistencyReport } from "../spatialConsistency";
import type { EdgePairPatch } from "../useTopologyMutations";
import type {
  ProjectedMapPresenceModel,
  VisibleMapPresenceModel,
} from "../../../utils/mapPresence";
import type { MapMoveController } from "../../../utils/mapMovementResolver";
import type { CampaignSpatialAccessContext } from "../../../utils/spatialAccessHelpers";

export type { WorldPromptContext };

export interface ContainerSupernodeStats {
  descendantLocationCount: number;
  externalPortalsCount: number;
  hasActivePlayer: boolean;
}

export interface ExternalPortalEntry {
  edgeId: string;
  destinationName: string;
  destinationContainerName: string;
  directionLabel?: string;
  compassDirection?: string | null;
  distanceMeters: number;
  speedModifier: number;
  travelMode: string | null;
  obstacles: string[];
  isBlocked: boolean;
  isSecret: boolean;
  isUndiscoveredSecret: boolean;
}

export interface MapDetailsDrawerProps {
  mode: "editor" | "campaign";
  selectedLocation: LocationNode | null;
  selectedContainer: LocationContainer | null;
  selectedGhost?: ProjectedGhostExternalNode | null;
  selectedGhostEdges?: ProjectedGhostEdge[];
  selectedEdgePair?: LinkPairInspectorData | null;
  selectedEdgeBundle?: LinkPairInspectorData[] | null;
  returnBundleEdgeIds?: string[];
  revealedEdgeIds?: readonly string[];
  allEdges?: LocationEdge[];
  isEdgeSavedSecretInDb?: boolean;
  hasGhostOverride?: boolean;
  containers: LocationContainer[];
  allLocations: LocationNode[];
  dynamicPortalIds: Set<string>;
  externalPortals: ExternalPortalEntry[];
  containerStats: ContainerSupernodeStats | null;
  activeLocId?: string;
  worldContext?: WorldPromptContext;
  isMutatingLocked?: boolean;
  /** Whether the selected item already exists on the server (campaign lore endpoint requires saved ID). */
  isLocationSavedInDb?: boolean;
  isContainerSavedInDb?: boolean;
  depthLabels: Record<1 | 2 | 3 | 4, string>;
  onClose: () => void;
  onPatchLocation: (locId: string, patch: Partial<LocationNode>) => void;
  onPatchContainer: (contId: string, patch: Partial<LocationContainer>) => void;
  onPatchEdgePair?: (edgeId: string, patch: EdgePairPatch) => void;
  onResetCoordinates: (kind: "location" | "container", id: string) => void;
  onResetGhostCoords?: (externalLocId: string) => void;
  onDeleteEdge?: (edgeId: string) => void;
  canDeleteEdge?: (edgeId: string) => { allowed: boolean; reason?: string };
  onInspectEdgePair?: (edgeId: string, groupedEdgeIds?: string[]) => void;
  onSelectEdgePair?: (edgeId: string, returnBundleEdgeIds?: string[]) => void;
  onBackToBundle?: () => void;
  onToggleEdgeReveal?: (
    edgeId: string,
    revealed: boolean
  ) => Promise<void> | void;
  onJumpToContainer?: (containerId: string | null, focusLocId?: string) => void;
  onDrillIntoContainer: (contId: string) => void;
  coLocatedPartyNpcs?: Array<{ id: string; name: string }>;
  onOverrideLocation?: (
    locationId: string,
    options?: LocationOverrideOptions
  ) => Promise<void> | void;
  mapMove?: MapMoveController;
  isOverriding?: boolean;
  onSaveCampaignLocationLore?: (
    locationId: string,
    drafts: LocationLoreNodeDraft[]
  ) => Promise<void> | void;
  onSaveCampaignContainerLore?: (
    containerId: string,
    drafts: LocationLoreNodeDraft[]
  ) => Promise<void> | void;
  unlockLore?: boolean;
  revealedLoreIds?: readonly string[];
  onToggleLoreReveal?: (
    loreId: string,
    revealed: boolean
  ) => Promise<void> | void;
  revealedPropIds?: readonly string[];
  worldArtifactLore?: LoreNode[];
  propTransferTargets?: PropTransferTarget[];
  onSaveCampaignLocationProps?: (
    locationId: string,
    props: LocationProp[]
  ) => Promise<void> | void;
  onTogglePropReveal?: (
    propId: string,
    revealed: boolean
  ) => Promise<void> | void;
  onTransferProp?: (
    propId: string,
    holderId: string
  ) => Promise<void> | void;
  usedIconKeys?: string[];
  worldMedia?: WorldMediaItem[];
  defaultStartingCharsByLocationId?: Record<string, string[]>;
  visitedContainerIds?: string[];
  parties?: PartyRecord[];
  characterStates?: Record<string, CharacterStateSnapshot>;
  characterRecords?: Record<string, CharacterRecord>;
  onOpenIconBrowser?: (req: {
    targetKind: "location" | "container";
    targetId: string;
    kind: "location" | "container";
    depth?: 1 | 2 | 3 | 4;
    currentIconKey?: string | null;
    name?: string;
    tags?: string[];
  }) => void;
  canDeleteLocation?: (locId: string) => { allowed: boolean; reason?: string };
  canDeleteContainer?: (contId: string) => { allowed: boolean; reason?: string };
  canConvertLocation?: (locId: string) => { allowed: boolean; reason?: string };
  canMoveOutToParent?: (
    kind: "location" | "container",
    id: string
  ) => { allowed: boolean; reason?: string; parentLabel?: string };
  onDeleteLocation?: (locId: string) => void;
  onDeleteContainer?: (contId: string) => void;
  onChangeContainerDepth?: (contId: string, nextDepth: 1 | 2 | 3 | 4) => void;
  onSetStartingLocation?: (locId: string) => void;
  onConvertToContainer?: (locId: string) => void;
  onMoveOutToParent?: (kind: "location" | "container", id: string) => void;
  onOpenMechanicsHelp?: (topicId: MechanicsTopicId) => void;
  consistencyReport?: ConsistencyReport | null;
  worldTimestamp?: string | null;
  mapPresence?: VisibleMapPresenceModel;
  projectedPresence?: ProjectedMapPresenceModel;
  spatialAccessContext?: CampaignSpatialAccessContext | null;
}

