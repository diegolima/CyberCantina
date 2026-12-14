"""Container layer-level (depth 1-4) validation, icon sync, and batch helpers for Workspace GM."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from pydantic import ValidationError

from app.engine.workspace_gm.proposals_common import (
    ProposalConflictError,
    ProposalNotFoundError,
    ProposalValidationError,
)
from app.schemas.world import (
    LocationContainer,
    LocationNode,
    LoreNode,
    WorldRecord,
    validate_container_hierarchy_integrity,
)
from app.schemas.workspace_gm import WorkspaceGmChangeItem

DEFAULT_CONTAINER_ICON_BY_DEPTH: dict[int, str] = {
    1: "building-2",
    2: "map",
    3: "globe-2",
    4: "globe-2",
}


def find_world_container_any_depth(world: WorldRecord, cont_id: str | None) -> LocationContainer:
    """Resolve any base container (L1-L4) in a world by ID."""
    if not cont_id:
        raise ProposalValidationError("Container patch requires target container ID.")
    cont = next(
        (c for c in (world.containers or []) if c.id == cont_id and not c.created_at_turn_id),
        None,
    )
    if cont is None:
        raise ProposalNotFoundError("Target container was not found in this world.")
    return cont


def parse_container_depth_value(value: Any) -> int:
    """Strictly parse a container depth integer in {1, 2, 3, 4}."""
    if isinstance(value, bool) or not isinstance(value, int) or value not in (1, 2, 3, 4):
        raise ProposalValidationError("Container depth must be an integer between 1 and 4.")
    return value


def sync_default_container_icon_for_depth(
    cont: LocationContainer, old_depth: int, new_depth: int
) -> None:
    """Update icon when unset or matching old tier's default; preserve any custom icon."""
    if old_depth == new_depth:
        return
    old_default = DEFAULT_CONTAINER_ICON_BY_DEPTH.get(old_depth)
    if not cont.icon or cont.icon == old_default:
        cont.icon = DEFAULT_CONTAINER_ICON_BY_DEPTH[new_depth]


def build_container_depth_change_item(
    world: WorldRecord,
    *,
    target_id: str | None,
    value: Any,
    rationale: str,
    change_id: str,
) -> WorkspaceGmChangeItem | None:
    """Build a staged WorkspaceGmChangeItem for a `container.depth` patch."""
    cont = find_world_container_any_depth(world, target_id)
    next_depth = parse_container_depth_value(value)
    before_depth = int(cont.depth)
    if next_depth == before_depth:
        return None
    return WorkspaceGmChangeItem(
        change_id=change_id,
        field_path="container.depth",
        op="set",
        label=f"{cont.name} — Layer Level (L1–L4)",
        target_id=cont.id,
        value_kind="number",
        before=before_depth,
        after=next_depth,
        editable_inline=True,
        min_value=1,
        max_value=4,
        rationale=rationale,
    )


def validate_combined_world_containers(
    world_id: str,
    containers: Sequence[LocationContainer],
    locations: Sequence[LocationNode],
) -> list[LocationContainer]:
    """Re-validate container models (depth/lore rules) and hierarchy monotonicity/acyclic links."""
    by_id = {c.id: c for c in containers}
    for c in containers:
        if int(c.depth) > 1 and c.lore_nodes:
            raise ProposalValidationError(
                "Macro containers (Level 2–4) cannot hold Container Lore; remove container lore first."
            )
        if c.parent_container_id:
            parent = by_id.get(c.parent_container_id)
            if parent is not None and int(parent.depth) <= int(c.depth):
                raise ProposalValidationError(
                    "Container hierarchy requires every parent container to have a strictly higher layer level than its children."
                )
    try:
        validated = [LocationContainer.model_validate(c.model_dump()) for c in containers]
        validate_container_hierarchy_integrity(
            world_id=world_id,
            containers=validated,
            locations=locations,
        )
    except (ValidationError, ValueError) as exc:
        raise ProposalValidationError(
            "Container updates failed spatial hierarchy validation."
        ) from exc
    return validated


def prescan_world_post_batch_depths(
    world: WorldRecord,
    patches: Sequence[Any],
) -> dict[str, int]:
    """Validate all `container.depth` patches in a batch and compute post-batch depths."""
    post_depths: dict[str, int] = {
        c.id: int(c.depth) for c in (world.containers or []) if not c.created_at_turn_id
    }
    seen_depth_targets: set[str] = set()
    for patch in patches:
        if not isinstance(patch, dict):
            raise ProposalValidationError("Each patch entry must be an object.")
        field = str(patch.get("field") or "").strip()
        if field != "container.depth":
            continue
        op = str(patch.get("op") or "set").strip()
        if op != "set":
            raise ProposalValidationError("Field 'container.depth' only supports 'set' operation.")
        target_id = str(patch["target_id"]).strip() if patch.get("target_id") else None
        cont = find_world_container_any_depth(world, target_id)
        if cont.id in seen_depth_targets:
            raise ProposalValidationError(
                f"Duplicate 'container.depth' patch for container '{cont.name}'."
            )
        seen_depth_targets.add(cont.id)
        post_depths[cont.id] = parse_container_depth_value(patch.get("value"))
    return post_depths


def partition_world_container_changes(
    selected_items: Sequence[WorkspaceGmChangeItem],
) -> tuple[list[WorkspaceGmChangeItem], list[WorkspaceGmChangeItem], list[WorkspaceGmChangeItem]]:
    """Split selected `container.*` changes into lore removals, depth sets, and remaining edits."""
    lore_removals: list[WorkspaceGmChangeItem] = []
    depth_changes: list[WorkspaceGmChangeItem] = []
    remaining: list[WorkspaceGmChangeItem] = []
    for chg in selected_items:
        if not chg.field_path.startswith("container."):
            continue
        if chg.field_path == "container.lore_nodes" and chg.op == "remove_item":
            lore_removals.append(chg)
        elif chg.field_path == "container.depth":
            depth_changes.append(chg)
        else:
            remaining.append(chg)
    return lore_removals, depth_changes, remaining


def apply_ordered_container_changes(
    containers: list[LocationContainer],
    *,
    world_id: str,
    selected_items: Sequence[WorkspaceGmChangeItem],
    resolve_value: Callable[[WorkspaceGmChangeItem], Any],
    apply_lore_edit_fn: Callable[..., list[LoreNode]],
    sanitize_str_fn: Callable[..., str],
) -> None:
    """Apply container lore removals, depth updates (with icon sync), and Level-1 gated edits."""
    lore_removals, depth_changes, remaining = partition_world_container_changes(selected_items)
    cont_by_id = {c.id: c for c in containers}

    for chg in lore_removals:
        cont_obj = cont_by_id.get(chg.parent_id or "")
        if cont_obj is None:
            raise ProposalConflictError("Target container no longer exists.")
        cont_obj.lore_nodes = apply_lore_edit_fn(
            cont_obj.lore_nodes,
            world_id=world_id,
            location_id=None,
            container_id=cont_obj.id,
            chg=chg,
            eff_after=resolve_value(chg),
        )

    for chg in depth_changes:
        cont_obj = cont_by_id.get(chg.target_id or "")
        if cont_obj is None:
            raise ProposalConflictError("Target container no longer exists.")
        new_depth = parse_container_depth_value(resolve_value(chg))
        old_depth = int(cont_obj.depth)
        cont_obj.depth = new_depth
        sync_default_container_icon_for_depth(cont_obj, old_depth, new_depth)

    for chg in remaining:
        eff_val = resolve_value(chg)
        if chg.field_path == "container.lore_nodes":
            cont_obj = cont_by_id.get(chg.parent_id or "")
            if cont_obj is None:
                raise ProposalConflictError("Target container no longer exists.")
            if int(cont_obj.depth) != 1:
                raise ProposalValidationError(
                    "Container edits and lore are only permitted on Level 1 (depth=1) containers."
                )
            cont_obj.lore_nodes = apply_lore_edit_fn(
                cont_obj.lore_nodes,
                world_id=world_id,
                location_id=None,
                container_id=cont_obj.id,
                chg=chg,
                eff_after=eff_val,
            )
            continue

        cont_obj = cont_by_id.get(chg.target_id or "")
        if cont_obj is None:
            raise ProposalConflictError("Target container no longer exists.")
        if int(cont_obj.depth) != 1:
            raise ProposalValidationError(
                "Container edits and lore are only permitted on Level 1 (depth=1) containers."
            )
        subkey = chg.field_path.split(".", 1)[1]
        if subkey not in ("name", "description", "environmental_tags"):
            raise ProposalValidationError("Unsupported container field.")
        if subkey == "environmental_tags":
            cont_obj.environmental_tags = [
                clean_t
                for clean_t in (
                    sanitize_str_fn(str(t), single_line=True).strip() for t in (eff_val or [])
                )
                if clean_t
            ]
        else:
            clean_s = sanitize_str_fn(str(eff_val or ""), single_line=(subkey == "name"))
            if subkey == "name" and not clean_s.strip():
                raise ProposalValidationError("Container name cannot be empty.")
            setattr(cont_obj, subkey, clean_s.strip() if subkey == "name" else clean_s)


def simulate_world_container_batch(
    world: WorldRecord,
    changes: Sequence[WorkspaceGmChangeItem],
    *,
    apply_lore_edit_fn: Callable[..., list[LoreNode]],
    sanitize_str_fn: Callable[..., str],
) -> list[LocationContainer]:
    """Simulate all staged `container.*` changes and validate the combined post-batch hierarchy."""
    sim_containers = [
        c.model_copy(deep=True) for c in (world.containers or []) if not c.created_at_turn_id
    ]
    base_locations = [loc for loc in world.locations if not loc.created_at_turn_id]
    apply_ordered_container_changes(
        sim_containers,
        world_id=world.id,
        selected_items=changes,
        resolve_value=lambda chg: chg.after,
        apply_lore_edit_fn=apply_lore_edit_fn,
        sanitize_str_fn=sanitize_str_fn,
    )
    return validate_combined_world_containers(world.id, sim_containers, base_locations)
