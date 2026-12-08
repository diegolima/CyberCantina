import { useMemo, useRef } from "react";
import type {
  LocationContainer,
  LocationEdge,
  LocationNode,
  MagicContextRef,
  WorldPromptContext,
} from "../../../types";
import { useMagicWand } from "../../../hooks/useMagicWand";
import { normalizeTagList } from "../../TagChipsInput";
import {
  computeSecretOnlyCharacterStartIds,
  containerHasVisitedDescendants,
} from "../mapValidation";

export interface UseDrawerMagicWandsParams {
  mode: "editor" | "campaign";
  selectedLocation: LocationNode | null;
  selectedContainer: LocationContainer | null;
  containers: LocationContainer[];
  allLocations: LocationNode[];
  allEdges: LocationEdge[];
  visitedContainerIds: string[];
  worldContext?: WorldPromptContext;
  isMutatingLocked: boolean;
  unlockLore: boolean;
  onPatchLocation: (locId: string, patch: Partial<LocationNode>) => void;
  onPatchContainer: (contId: string, patch: Partial<LocationContainer>) => void;
}

export function useDrawerMagicWands({
  mode,
  selectedLocation,
  selectedContainer,
  containers,
  allLocations,
  allEdges,
  visitedContainerIds,
  worldContext,
  isMutatingLocked,
  unlockLore,
  onPatchLocation,
  onPatchContainer,
}: UseDrawerMagicWandsParams) {
  const selectedLocIdRef = useRef<string | null>(selectedLocation?.id ?? null);
  selectedLocIdRef.current = selectedLocation?.id ?? null;
  const selectedContIdRef = useRef<string | null>(selectedContainer?.id ?? null);
  selectedContIdRef.current = selectedContainer?.id ?? null;
  const selectedContDepthRef = useRef<number | null>(selectedContainer?.depth ?? null);
  selectedContDepthRef.current = selectedContainer?.depth ?? null;

  const isLocStructuralLocked =
    isMutatingLocked ||
    (mode === "campaign" && Boolean(selectedLocation?.is_visited));
  const isLocNarrativeLocked =
    isMutatingLocked ||
    (mode === "campaign" && Boolean(selectedLocation?.is_visited) && !unlockLore);

  const isContVisited =
    visitedContainerIds.includes(selectedContainer?.id ?? "") ||
    Boolean(
      selectedContainer &&
        containerHasVisitedDescendants(
          selectedContainer.id,
          containers,
          allLocations
        )
    );
  const isContNarrativeLocked =
    isMutatingLocked ||
    (mode === "campaign" && isContVisited);

  const isLevel1ContainerSelected = Boolean(selectedContainer && selectedContainer.depth === 1);
  const selectedContainerChildNames = useMemo(() => {
    if (!selectedContainer || selectedContainer.depth !== 1) return [];
    return allLocations
      .filter((loc) => loc.container_id === selectedContainer.id)
      .map((loc) => loc.name)
      .filter((n) => n.trim().length > 0);
  }, [selectedContainer, allLocations]);

  const parentContainerName = useMemo(() => {
    const parentId = selectedContainer
      ? selectedContainer.parent_container_id
      : selectedLocation?.container_id;
    if (!parentId) return null;
    return containers.find((c) => c.id === parentId)?.name?.trim() || null;
  }, [selectedContainer, selectedLocation, containers]);

  const activeMagicEntityKey = selectedContainer
    ? `cont:${selectedContainer.id}`
    : selectedLocation
    ? `loc:${selectedLocation.id}`
    : "none";

  const isMagicWandDisabled = selectedContainer
    ? selectedContainer.depth !== 1 || isContNarrativeLocked
    : selectedLocation
    ? isLocNarrativeLocked
    : true;

  const locationContextRef = useMemo<MagicContextRef>(() => {
    if (selectedContainer && selectedContainer.depth === 1) {
      return {
        scope: "world_location",
        entity_kind: "container",
        world_id: selectedContainer.world_id || worldContext?.worldId || null,
        location_id: null,
        world_name: worldContext?.worldName || null,
        genre: worldContext?.genre || null,
        tone: worldContext?.tone || null,
        setting_overview: worldContext?.settingOverview || null,
        parent_container_name: parentContainerName,
        location_name: selectedContainer.name || null,
        location_summary: null,
        location_description: selectedContainer.description || null,
        existing_tags: selectedContainer.environmental_tags ?? [],
        child_names: selectedContainerChildNames,
      };
    }
    const loc = selectedLocation;
    return {
      scope: "world_location",
      entity_kind: "location",
      world_id: loc?.world_id || worldContext?.worldId || null,
      location_id: loc?.id || null,
      world_name: worldContext?.worldName || null,
      genre: worldContext?.genre || null,
      tone: worldContext?.tone || null,
      setting_overview: worldContext?.settingOverview || null,
      parent_container_name: parentContainerName,
      location_name: loc?.name || null,
      location_summary: loc?.summary || null,
      location_description: loc?.description || null,
      existing_tags: loc?.environmental_tags ?? [],
    };
  }, [
    selectedContainer,
    selectedContainerChildNames,
    selectedLocation,
    worldContext,
    parentContainerName,
  ]);

  const summaryWand = useMagicWand({
    fieldRole: "location_summary",
    value: selectedLocation?.summary ?? "",
    onChange: (nextText) => {
      if (selectedLocIdRef.current) {
        onPatchLocation(selectedLocIdRef.current, { summary: nextText });
      }
    },
    contextRef: locationContextRef,
    contextKey: `summary:${activeMagicEntityKey}`,
    disabled: Boolean(selectedContainer) || !selectedLocation || isLocNarrativeLocked,
    singleLine: true,
    maxWords: 20,
  });

  const descriptionWand = useMagicWand({
    fieldRole: "location_description",
    value: selectedContainer
      ? selectedContainer.description ?? ""
      : selectedLocation?.description ?? "",
    onChange: (nextText) => {
      if (selectedContIdRef.current && selectedContDepthRef.current === 1) {
        onPatchContainer(selectedContIdRef.current, { description: nextText });
      } else if (selectedLocIdRef.current) {
        onPatchLocation(selectedLocIdRef.current, { description: nextText });
      }
    },
    contextRef: locationContextRef,
    contextKey: `desc:${activeMagicEntityKey}`,
    disabled: isMagicWandDisabled,
    singleLine: false,
    maxWords: 55,
  });

  const tagsAsString = useMemo(() => {
    const activeEntityTags = selectedContainer
      ? selectedContainer.environmental_tags ?? []
      : selectedLocation?.environmental_tags ?? [];
    return activeEntityTags.join(", ");
  }, [selectedContainer, selectedLocation]);

  const tagsWand = useMagicWand({
    fieldRole: "location_tags",
    value: tagsAsString,
    onChange: (nextRaw) => {
      const parts = nextRaw
        .split(/[,;\n]+/)
        .map((s) => s.trim())
        .filter(Boolean);
      const nextTags = normalizeTagList([], parts, 12, 48);
      if (selectedContIdRef.current && selectedContDepthRef.current === 1) {
        onPatchContainer(selectedContIdRef.current, { environmental_tags: nextTags });
      } else if (selectedLocIdRef.current) {
        onPatchLocation(selectedLocIdRef.current, { environmental_tags: nextTags });
      }
    },
    contextRef: locationContextRef,
    contextKey: `tags:${activeMagicEntityKey}`,
    disabled: isMagicWandDisabled,
    singleLine: true,
    maxWords: 32,
  });

  const selectedLocId = selectedLocation?.id;
  const selectedLocIsCharStart = selectedLocation?.is_character_starting_location;
  const selectedLocIsWorldStart = selectedLocation?.is_starting_location;

  const isSecretOnlyCharStart = useMemo(() => {
    if (
      mode !== "editor" ||
      !selectedLocId ||
      !selectedLocIsCharStart ||
      selectedLocIsWorldStart
    ) {
      return false;
    }
    return computeSecretOnlyCharacterStartIds(allLocations, allEdges).has(
      selectedLocId
    );
  }, [
    mode,
    selectedLocId,
    selectedLocIsCharStart,
    selectedLocIsWorldStart,
    allLocations,
    allEdges,
  ]);


  return {
    isLocStructuralLocked,
    isLocNarrativeLocked,
    isContVisited,
    isContNarrativeLocked,
    isLevel1ContainerSelected,
    parentContainerName,
    summaryWand,
    descriptionWand,
    tagsWand,
    isSecretOnlyCharStart,
  };
}
