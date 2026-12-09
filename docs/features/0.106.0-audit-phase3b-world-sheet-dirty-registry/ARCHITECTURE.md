---
feature: audit-phase3b-world-sheet-dirty-registry
target_version: 0.106.0
epic: engineering-hardening-and-guardrails
github_issue: 21
document_type: architecture
status: completed
last_updated: 2026-12-09
---

# Architecture Reference
## Phase 3B: World Sheet Dirty-State & Save Registry

---

## 1. Registry & Leave-Guard Data Flow

```mermaid
flowchart TD
    Modal["WorldInspectorModal + WorldSheetDirtyProvider"] --> Store["createWorldSheetDirtyRegistryStore()"]
    Modal --> Hook["useWorldInspectorState()"]
    Hook -->|"useWorldSheetDirtySnapshot"| Store
    Hook -->|"saveAllDirty()"| Actions["saveWorldInspectorChanges()"]

    subgraph SubEditors["Adapter Sub-Editors (useWorldSheetSubEditor)"]
        SchedTab["CampaignCharacterScheduleTab (id: 'codex-schedule', tab: 'codex', priority: 10)"]
        MapTab["WorldInspectorMapTab (id: 'campaign-map', tab: 'map', priority: 20)"]
        LoreReg["World Lore State (id: 'campaign-world-lore', tab: 'codex')"]
    end

    SchedTab -->|"local saveHandleRef"| SchedEd["ScheduleEditor (context-free)"]
    MapTab -->|"local saveHandleRef"| TopoView["SpatialTopologyView (context-free)"]

    SchedTab --> Store
    MapTab --> Store
    LoreReg --> Store

    CodexState["useWorldCodexState()"] -->|"isDirty('codex-schedule')"| Store
    CodexState -->|"item/view switch while dirty"| Guard["NavigationGuardModal + useOverlayBackHandler (priority: 25)"]
```

---

## 2. Core Design Contracts

### Context-Free Reusable Editors
- `ScheduleEditor` and `SpatialTopologyView` stay untouched and independent of `WorldSheetDirtyContext` so `PartyManagementModal` and standalone Map modals incur zero extra coupling.
- `CampaignCharacterScheduleTab` and `WorldInspectorMapTab` bridge their local `saveHandleRef` / `onDirtyChange` into the modal-scoped registry via `useWorldSheetSubEditor`.

### Two-Pass Priority Save Semantics
1. Pre-flight check resolves `entry.getSaveHandler()` for every dirty sub-editor in scope before invoking any mutation (focusing `entry.tab` and returning `missingHandlerError` if any handler is `null`).
2. Resolved savers execute sequentially in priority order (`codex-schedule: 10` -> `campaign-map: 20` -> `campaign world settings` -> `campaign world lore`), halting cleanly on the first error so remaining edits stay marked dirty.

### Scoped Codex Navigation Guard
- **Guarded:** Switching Codex entry (`selectEntryForDetail`, `ArrowUp`/`ArrowDown`, `handleJumpToLoreId`, `handleAddLoreEntry`, differing `externalFocusRequest`), switching sections, returning to Hub (`All Categories`), or clearing Global Search when `activeSection === null`; auto-select/deselect in `visibleRowKeys` `useEffect` pauses while `"codex-schedule"` is dirty.
- **Unblocked:** Same-character subtabs (`Bio`/`Current`/`Inventory`/`Memories`/`Schedule`), mobile CSS list toggle, and top-level `WorldInspectorModal` tab switching (`Codex` <-> `Map` <-> `Settings`).
