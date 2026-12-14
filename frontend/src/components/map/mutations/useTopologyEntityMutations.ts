import type React from "react";
import { useCallback, useMemo } from "react";
import type {
  LocationContainer,
  LocationEdge,
  LocationNode,
} from "../../../types";
import type {
  GroupIntoContainerState,
  StandaloneContainerCreateState,
} from "../MapDialogs";
import { getDefaultMapIconKey, inferMapIconKey } from "../mapIcons";
import type { PaletteItemKind } from "../MapPaletteBar";
import {
  canConvertLocationPure,
  canDeleteContainerPure,
  canDeleteLocationPure,
  canMoveOutToParentPure,
  computeChangeContainerDepthSnapshot,
  computeGroupIntoContainerSnapshot,
  computeLocationToContainerSnapshot,
  computeMoveOutSnapshot,
  sanitizeSnapshotAnchors,
} from "../topologySnapshotOps";
import {
  makeUniqueId,
  syncEdgeLabelsForLocationRename,
  type GraphSnapshot,
} from "../topologyProjection";

export interface UseTopologyEntityMutationsParams {
  worldId: string;
  mode: "editor" | "campaign";
  propContainers: LocationContainer[];
  propLocations: LocationNode[];
  workingContainers: LocationContainer[];
  workingLocations: LocationNode[];
  workingEdges: LocationEdge[];
  baselineContainerIds: Set<string>;
  currentContainerId: string | null;
  containerMap: Map<string, LocationContainer>;
  locationMap: Map<string, LocationNode>;
  fullMapCoords: Record<string, { x: number; y: number }>;
  selectedLocId: string | null;
  selectedContainerId: string | null;
  isMutatingLocked: boolean;
  commitNextGraph: (next: GraphSnapshot, pushUndo?: boolean) => void;
  commitGraphWithConsistencyAutoSync: (
    next: GraphSnapshot,
    pushUndo?: boolean,
    changedEdgeIds?: readonly string[]
  ) => number;
  setSelectedContainerId: React.Dispatch<React.SetStateAction<string | null>>;
  setSelectedLocId: React.Dispatch<React.SetStateAction<string | null>>;
  setStatusNotice: React.Dispatch<React.SetStateAction<string | null>>;
  groupModal: GroupIntoContainerState | null;
  setGroupModal: React.Dispatch<
    React.SetStateAction<GroupIntoContainerState | null>
  >;
  standaloneContainerModal: StandaloneContainerCreateState | null;
  setStandaloneContainerModal: React.Dispatch<
    React.SetStateAction<StandaloneContainerCreateState | null>
  >;
}

export function useTopologyEntityMutations({
  worldId,
  mode,
  propContainers,
  propLocations,
  workingContainers,
  workingLocations,
  workingEdges,
  baselineContainerIds,
  currentContainerId,
  containerMap,
  locationMap,
  fullMapCoords,
  selectedLocId,
  selectedContainerId,
  isMutatingLocked,
  commitNextGraph,
  commitGraphWithConsistencyAutoSync,
  setSelectedContainerId,
  setSelectedLocId,
  setStatusNotice,
  groupModal,
  setGroupModal,
  standaloneContainerModal,
  setStandaloneContainerModal,
}: UseTopologyEntityMutationsParams) {
  const patchLocation = useCallback(
    (locId: string, patch: Partial<LocationNode>, pushUndo = false) => {
      const oldLoc = locationMap.get(locId);
      const normalizedPatch: Partial<LocationNode> = { ...patch };
      if (normalizedPatch.is_starting_location) {
        normalizedPatch.is_character_starting_location = false;
      } else if (
        normalizedPatch.is_character_starting_location &&
        (normalizedPatch.is_starting_location ?? oldLoc?.is_starting_location)
      ) {
        normalizedPatch.is_character_starting_location = false;
      }
      const nextLocs = workingLocations.map((l) =>
        l.id === locId ? { ...l, ...normalizedPatch } : l
      );
      const nextEdges =
        oldLoc && patch.name !== undefined && patch.name.trim() !== ""
          ? syncEdgeLabelsForLocationRename(
              workingEdges,
              locId,
              oldLoc.name,
              patch.name
            )
          : workingEdges;
      const anchorChanged = Object.prototype.hasOwnProperty.call(
        patch,
        "anchor_location_id"
      );
      if (anchorChanged) {
        commitGraphWithConsistencyAutoSync(
          {
            containers: workingContainers,
            locations: nextLocs,
            edges: nextEdges,
          },
          true
        );
        return;
      }
      commitNextGraph(
        {
          containers: workingContainers,
          locations: nextLocs,
          edges: nextEdges,
        },
        pushUndo
      );
    },
    [
      locationMap,
      workingLocations,
      workingContainers,
      workingEdges,
      commitNextGraph,
      commitGraphWithConsistencyAutoSync,
    ]
  );

  const patchContainer = useCallback(
    (contId: string, patch: Partial<LocationContainer>, pushUndo = false) => {
      const nextConts = workingContainers.map((c) =>
        c.id === contId ? { ...c, ...patch } : c
      );
      commitNextGraph(
        {
          containers: nextConts,
          locations: workingLocations,
          edges: workingEdges,
        },
        pushUndo
      );
    },
    [workingContainers, workingLocations, workingEdges, commitNextGraph]
  );

  const resetCoordinates = useCallback(
    (kind: "location" | "container", id: string) => {
      if (kind === "location") {
        const prev = locationMap.get(id);
        if (prev && prev.ui_x == null && prev.ui_y == null) return;
        patchLocation(id, { ui_x: null, ui_y: null }, true);
      } else {
        const prev = containerMap.get(id);
        if (prev && prev.ui_x == null && prev.ui_y == null) return;
        patchContainer(id, { ui_x: null, ui_y: null }, true);
      }
    },
    [locationMap, containerMap, patchLocation, patchContainer]
  );

  const availableContainerDepthsHere = useMemo<Array<1 | 2 | 3 | 4>>(() => {
    if (!currentContainerId) return [1, 2, 3, 4];
    const curr = containerMap.get(currentContainerId);
    if (!curr) return [1, 2, 3, 4];
    return ([1, 2, 3, 4] as Array<1 | 2 | 3 | 4>).filter(
      (d) => d < curr.depth
    );
  }, [currentContainerId, containerMap]);

  const canAddContainerHere = availableContainerDepthsHere.length > 0;

  const commitStandaloneContainer = useCallback(
    (opts: {
      name: string;
      depth: 1 | 2 | 3 | 4;
      x: number;
      y: number;
      parentContainerId: string | null;
      createEntryLocation: boolean;
    }) => {
      const contId = makeUniqueId("new_cont");
      const newCont: LocationContainer = {
        id: contId,
        world_id: worldId,
        parent_container_id: opts.parentContainerId,
        depth: opts.depth,
        name: opts.name,
        description: "A newly added region or structure awaiting refinement.",
        environmental_tags: [],
        lore_nodes: [],
        ui_x: Math.round(opts.x),
        ui_y: Math.round(opts.y),
        icon: inferMapIconKey({
          kind: "container",
          depth: opts.depth,
          name: opts.name,
        }),
      };

      const nextLocs = [...workingLocations];
      if (opts.createEntryLocation) {
        const portalId = makeUniqueId("new_loc");
        nextLocs.push({
          id: portalId,
          world_id: worldId,
          container_id: contId,
          is_entry_exit: true,
          name: `${newCont.name} Entrance`,
          summary: "Entryway into this area.",
          description:
            "The main threshold connecting this area to neighboring paths.",
          environmental_tags: ["entrance"],
          is_starting_location: false,
          is_character_starting_location: false,
          is_visited: false,
          props: [],
          icon: inferMapIconKey({
            kind: "location",
            name: `${newCont.name} Entrance`,
            tags: ["entrance"],
          }),
        });
      }

      commitNextGraph({
        containers: [...workingContainers, newCont],
        locations: nextLocs,
        edges: workingEdges,
      });
      setSelectedContainerId(contId);
      setSelectedLocId(null);
      setStatusNotice(
        opts.createEntryLocation
          ? `Added unlinked L${opts.depth} container "${newCont.name}" — connect a passage to save.`
          : `Added L${opts.depth} macro container "${newCont.name}" — drag locations or sub-containers into it.`
      );
    },
    [
      worldId,
      workingLocations,
      workingContainers,
      workingEdges,
      commitNextGraph,
      setSelectedContainerId,
      setSelectedLocId,
      setStatusNotice,
    ]
  );

  const createStandaloneAt = useCallback(
    (kind: PaletteItemKind, x: number, y: number) => {
      if (isMutatingLocked) return;
      if (kind === "container" && !canAddContainerHere) {
        setStatusNotice("Level 1 containers cannot hold nested containers.");
        return;
      }

      if (kind === "container") {
        if (availableContainerDepthsHere.length > 1) {
          setStandaloneContainerModal({
            x: Math.round(x),
            y: Math.round(y),
            parentContainerId: currentContainerId,
            availableDepths: availableContainerDepthsHere,
          });
          return;
        }
        const depth = availableContainerDepthsHere[0] ?? 1;
        const contCount = workingContainers.length + 1;
        commitStandaloneContainer({
          name: `New Container ${contCount}`,
          depth,
          x,
          y,
          parentContainerId: currentContainerId,
          createEntryLocation: true,
        });
        return;
      }

      const locId = makeUniqueId("new_loc");
      const idx = workingLocations.length + 1;
      const newLoc: LocationNode = {
        id: locId,
        world_id: worldId,
        container_id: currentContainerId,
        is_entry_exit: false,
        name: `New Location ${idx}`,
        summary: "Newly placed area.",
        description: "A newly charted area ready for sensory details.",
        environmental_tags: [],
        is_starting_location: false,
        is_character_starting_location: false,
        is_visited: false,
        props: [],
        ui_x: Math.round(x),
        ui_y: Math.round(y),
        icon: getDefaultMapIconKey("location"),
      };
      commitNextGraph({
        containers: workingContainers,
        locations: [...workingLocations, newLoc],
        edges: workingEdges,
      });
      setSelectedContainerId(null);
      setSelectedLocId(locId);
      setStatusNotice(
        `Added unlinked "${newLoc.name}" — drag a link port to connect it before saving.`
      );
    },
    [
      isMutatingLocked,
      canAddContainerHere,
      availableContainerDepthsHere,
      workingContainers,
      workingLocations,
      workingEdges,
      worldId,
      currentContainerId,
      commitStandaloneContainer,
      commitNextGraph,
      setSelectedContainerId,
      setSelectedLocId,
      setStatusNotice,
      setStandaloneContainerModal,
    ]
  );

  const handleConfirmStandaloneContainerCreate = useCallback(
    (opts: {
      name: string;
      depth: 1 | 2 | 3 | 4;
      createEntryLocation: boolean;
    }) => {
      if (!standaloneContainerModal) return;
      commitStandaloneContainer({
        name: opts.name,
        depth: opts.depth,
        x: standaloneContainerModal.x,
        y: standaloneContainerModal.y,
        parentContainerId: standaloneContainerModal.parentContainerId,
        createEntryLocation: opts.createEntryLocation,
      });
      setStandaloneContainerModal(null);
    },
    [standaloneContainerModal, commitStandaloneContainer, setStandaloneContainerModal]
  );

  const handleConfirmGroupIntoContainer = useCallback(
    (containerName: string) => {
      if (!groupModal) return;
      const { draggedLoc, targetLoc, parentContainerId } = groupModal;
      const targetPt = fullMapCoords[targetLoc.id] ?? { x: 0, y: 0 };
      const { snapshot, contId } = computeGroupIntoContainerSnapshot({
        worldId,
        containerName,
        draggedLoc,
        targetLoc,
        parentContainerId,
        targetPt,
        workingContainers,
        workingLocations,
        workingEdges,
      });
      commitNextGraph(snapshot);
      setGroupModal(null);
      setSelectedLocId(null);
      setSelectedContainerId(contId);
      setStatusNotice(
        `Grouped "${draggedLoc.name}" & "${targetLoc.name}" inside "${containerName}".`
      );
    },
    [
      groupModal,
      fullMapCoords,
      worldId,
      workingLocations,
      workingContainers,
      workingEdges,
      commitNextGraph,
      setGroupModal,
      setSelectedLocId,
      setSelectedContainerId,
      setStatusNotice,
    ]
  );

  const executeImmediateContainerMove = useCallback(
    (
      draggedKind: "location" | "container",
      draggedId: string,
      targetContainerId: string | null
    ) => {
      commitNextGraph(
        computeMoveOutSnapshot({
          draggedKind,
          draggedId,
          targetContainerId,
          workingContainers,
          workingLocations,
          workingEdges,
        })
      );
      const targetName = targetContainerId
        ? containerMap.get(targetContainerId)?.name ?? "container"
        : "World Root";
      setStatusNotice(`Moved into "${targetName}" (click Undo to revert).`);
    },
    [
      workingLocations,
      workingContainers,
      workingEdges,
      containerMap,
      commitNextGraph,
      setStatusNotice,
    ]
  );

  const canDeleteLocation = useCallback(
    (locId: string) =>
      canDeleteLocationPure({
        locId,
        mode,
        workingLocations,
        locationMap,
      }),
    [workingLocations, locationMap, mode]
  );

  const canDeleteContainer = useCallback(
    (contId: string) =>
      canDeleteContainerPure({
        contId,
        mode,
        baselineContainerIds,
        workingContainers,
        workingLocations,
      }),
    [mode, baselineContainerIds, workingContainers, workingLocations]
  );

  const canConvertLocation = useCallback(
    (locId: string) =>
      canConvertLocationPure({ locId, locationMap, containerMap }),
    [locationMap, containerMap]
  );

  const canMoveOutToParent = useCallback(
    (kind: "location" | "container", id: string) =>
      canMoveOutToParentPure({
        kind,
        id,
        mode,
        locationMap,
        containerMap,
        workingContainers,
        workingLocations,
        propContainers,
        propLocations,
      }),
    [
      locationMap,
      containerMap,
      workingContainers,
      workingLocations,
      mode,
      propContainers,
      propLocations,
    ]
  );

  const handleDeleteLocation = useCallback(
    (locId: string) => {
      const check = canDeleteLocation(locId);
      if (!check.allowed) {
        setStatusNotice(check.reason || "Cannot delete this location.");
        return;
      }
      const nextLocs = sanitizeSnapshotAnchors(
        workingContainers,
        workingLocations.filter((l) => l.id !== locId)
      );
      const nextEdges = workingEdges.filter(
        (e) => e.from_location_id !== locId && e.to_location_id !== locId
      );
      if (selectedLocId === locId) setSelectedLocId(null);
      commitNextGraph({
        containers: workingContainers,
        locations: nextLocs,
        edges: nextEdges,
      });
    },
    [
      canDeleteLocation,
      workingLocations,
      workingEdges,
      workingContainers,
      selectedLocId,
      commitNextGraph,
      setSelectedLocId,
      setStatusNotice,
    ]
  );

  const handleDeleteContainer = useCallback(
    (contId: string) => {
      const check = canDeleteContainer(contId);
      if (!check.allowed) {
        setStatusNotice(check.reason || "Cannot remove this container.");
        return;
      }
      const target = containerMap.get(contId);
      const nextParent = target?.parent_container_id ?? null;
      const nextConts = workingContainers
        .filter((c) => c.id !== contId)
        .map((c) =>
          c.parent_container_id === contId
            ? { ...c, parent_container_id: nextParent, ui_x: null, ui_y: null }
            : c
        );
      const nextLocs = sanitizeSnapshotAnchors(
        nextConts,
        workingLocations.map((l) =>
          l.container_id === contId
            ? {
                ...l,
                container_id: nextParent,
                is_entry_exit: nextParent ? l.is_entry_exit : false,
                ui_x: null,
                ui_y: null,
              }
            : l
        )
      );
      if (selectedContainerId === contId) setSelectedContainerId(null);
      commitNextGraph({
        containers: nextConts,
        locations: nextLocs,
        edges: workingEdges,
      });
    },
    [
      canDeleteContainer,
      containerMap,
      workingContainers,
      workingLocations,
      workingEdges,
      selectedContainerId,
      commitNextGraph,
      setSelectedContainerId,
      setStatusNotice,
    ]
  );

  const handleConvertLocationToContainer = useCallback(
    (locId: string) => {
      const loc = locationMap.get(locId);
      if (!loc) return;
      const check = canConvertLocation(locId);
      if (!check.allowed) {
        setStatusNotice(check.reason || "Cannot convert location.");
        return;
      }
      const res = computeLocationToContainerSnapshot({
        loc,
        worldId,
        mode,
        workingContainers,
        workingLocations,
        workingEdges,
        propContainers,
        propLocations,
      });
      if (!res.allowed) {
        setStatusNotice(res.reason);
        return;
      }
      commitNextGraph(res.snapshot);
      setSelectedLocId(null);
      setSelectedContainerId(res.contId);
    },
    [
      locationMap,
      canConvertLocation,
      worldId,
      mode,
      workingContainers,
      workingLocations,
      workingEdges,
      propContainers,
      propLocations,
      commitNextGraph,
      setStatusNotice,
      setSelectedLocId,
      setSelectedContainerId,
    ]
  );

  const handleChangeContainerDepth = useCallback(
    (contId: string, nextDepth: 1 | 2 | 3 | 4) => {
      if (mode !== "editor" || isMutatingLocked) return;
      const result = computeChangeContainerDepthSnapshot({
        contId,
        nextDepth,
        workingContainers,
        workingLocations,
        workingEdges,
      });
      if (!result.allowed) {
        if (result.reason) setStatusNotice(result.reason);
        return;
      }
      commitGraphWithConsistencyAutoSync(result.snapshot, true);
    },
    [
      mode,
      isMutatingLocked,
      workingContainers,
      workingLocations,
      workingEdges,
      commitGraphWithConsistencyAutoSync,
      setStatusNotice,
    ]
  );

  const handleSetStartingLocation = useCallback(
    (locId: string) => {
      if (mode === "campaign") return;
      const nextLocs = workingLocations.map((l) => ({
        ...l,
        is_starting_location: l.id === locId,
        is_character_starting_location:
          l.id === locId ? false : Boolean(l.is_character_starting_location),
      }));
      commitNextGraph({
        containers: workingContainers,
        locations: nextLocs,
        edges: workingEdges,
      });
    },
    [mode, workingLocations, workingContainers, workingEdges, commitNextGraph]
  );

  return {
    patchLocation,
    patchContainer,
    resetCoordinates,
    availableContainerDepthsHere,
    canAddContainerHere,
    createStandaloneAt,
    handleConfirmStandaloneContainerCreate,
    handleConfirmGroupIntoContainer,
    executeImmediateContainerMove,
    canDeleteLocation,
    canDeleteContainer,
    canConvertLocation,
    canMoveOutToParent,
    handleDeleteLocation,
    handleDeleteContainer,
    handleChangeContainerDepth,
    handleConvertLocationToContainer,
    handleSetStartingLocation,
  };
}
