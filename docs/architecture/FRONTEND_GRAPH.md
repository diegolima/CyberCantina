# Frontend Module & Boundary Graph

Rules enforced by `npm --prefix frontend run arch:check` via [frontend/.dependency-cruiser.cjs](../../frontend/.dependency-cruiser.cjs):
- `src/types/` has zero outgoing runtime dependencies.
- `src/api/` may depend only on `src/api/` and `src/types/`.
- `src/utils/` and `src/local/` may depend only on `src/types/` and sibling utilities.
- `src/providers/` cannot import `src/components/` or `src/hooks/`.
- `src/hooks/` cannot import `src/components/`.
- Runtime circular dependencies are forbidden (`no-circular`).
- To inspect file-level Mermaid output locally, run `npm --prefix frontend run arch:graph`.

## Bucket-Level Dependency Graph

```mermaid
flowchart TD
    b_0["App"]
    b_1["api"]
    b_2["components (root)"]
    b_3["components/auth"]
    b_4["components/character"]
    b_5["components/chat"]
    b_6["components/inspector"]
    b_7["components/map"]
    b_8["components/models"]
    b_9["components/newCampaign"]
    b_10["components/party"]
    b_11["components/persona"]
    b_12["components/prompts"]
    b_13["components/providers"]
    b_14["components/shared"]
    b_15["components/story"]
    b_16["components/wizard"]
    b_17["components/workspaceGm"]
    b_18["components/world"]
    b_19["hooks"]
    b_20["local"]
    b_21["main"]
    b_22["providers"]
    b_23["types"]
    b_24["utils"]
    b_25["vite-env.d"]
    b_0 --> b_2
    b_0 --> b_14
    b_0 --> b_15
    b_0 --> b_19
    b_0 --> b_22
    b_0 --> b_23
    b_0 --> b_24
    b_1 --> b_23
    b_2 --> b_1
    b_2 --> b_3
    b_2 --> b_4
    b_2 --> b_5
    b_2 --> b_6
    b_2 --> b_7
    b_2 --> b_9
    b_2 --> b_10
    b_2 --> b_11
    b_2 --> b_12
    b_2 --> b_14
    b_2 --> b_15
    b_2 --> b_16
    b_2 --> b_18
    b_2 --> b_19
    b_2 --> b_20
    b_2 --> b_22
    b_2 --> b_23
    b_2 --> b_24
    b_3 --> b_1
    b_3 --> b_2
    b_3 --> b_5
    b_3 --> b_8
    b_3 --> b_12
    b_3 --> b_13
    b_3 --> b_14
    b_3 --> b_19
    b_3 --> b_22
    b_3 --> b_23
    b_3 --> b_24
    b_4 --> b_1
    b_4 --> b_2
    b_4 --> b_7
    b_4 --> b_10
    b_4 --> b_14
    b_4 --> b_19
    b_4 --> b_23
    b_4 --> b_24
    b_5 --> b_1
    b_5 --> b_2
    b_5 --> b_6
    b_5 --> b_7
    b_5 --> b_8
    b_5 --> b_10
    b_5 --> b_11
    b_5 --> b_14
    b_5 --> b_15
    b_5 --> b_18
    b_5 --> b_19
    b_5 --> b_23
    b_5 --> b_24
    b_6 --> b_5
    b_6 --> b_7
    b_6 --> b_10
    b_6 --> b_14
    b_6 --> b_18
    b_6 --> b_19
    b_6 --> b_23
    b_6 --> b_24
    b_7 --> b_2
    b_7 --> b_6
    b_7 --> b_14
    b_7 --> b_18
    b_7 --> b_19
    b_7 --> b_23
    b_7 --> b_24
    b_8 --> b_13
    b_8 --> b_14
    b_8 --> b_20
    b_8 --> b_22
    b_8 --> b_23
    b_8 --> b_24
    b_9 --> b_1
    b_9 --> b_2
    b_9 --> b_10
    b_9 --> b_14
    b_9 --> b_19
    b_9 --> b_23
    b_9 --> b_24
    b_10 --> b_2
    b_10 --> b_7
    b_10 --> b_14
    b_10 --> b_19
    b_10 --> b_23
    b_10 --> b_24
    b_11 --> b_2
    b_11 --> b_14
    b_11 --> b_23
    b_12 --> b_1
    b_12 --> b_2
    b_12 --> b_14
    b_12 --> b_19
    b_12 --> b_23
    b_12 --> b_24
    b_13 --> b_1
    b_13 --> b_8
    b_13 --> b_14
    b_13 --> b_19
    b_13 --> b_20
    b_13 --> b_22
    b_13 --> b_23
    b_13 --> b_24
    b_14 --> b_19
    b_14 --> b_22
    b_14 --> b_23
    b_14 --> b_24
    b_15 --> b_1
    b_15 --> b_2
    b_15 --> b_5
    b_15 --> b_14
    b_15 --> b_18
    b_15 --> b_19
    b_15 --> b_23
    b_15 --> b_24
    b_16 --> b_1
    b_16 --> b_2
    b_16 --> b_19
    b_16 --> b_23
    b_17 --> b_2
    b_17 --> b_5
    b_17 --> b_14
    b_17 --> b_18
    b_17 --> b_19
    b_17 --> b_23
    b_17 --> b_24
    b_18 --> b_1
    b_18 --> b_2
    b_18 --> b_4
    b_18 --> b_5
    b_18 --> b_7
    b_18 --> b_10
    b_18 --> b_14
    b_18 --> b_19
    b_18 --> b_23
    b_18 --> b_24
    b_19 --> b_1
    b_19 --> b_20
    b_19 --> b_22
    b_19 --> b_23
    b_19 --> b_24
    b_20 --> b_23
    b_20 --> b_24
    b_21 --> b_0
    b_22 --> b_1
    b_22 --> b_20
    b_22 --> b_23
    b_22 --> b_24
    b_24 --> b_20
    b_24 --> b_23
```

## Bucket Inventory

| Bucket | Files | Outgoing Dependencies |
| :--- | ---: | :--- |
| `App` | 1 | `components (root)`, `components/shared`, `components/story`, `hooks`, `providers`, `types`, `utils` |
| `api` | 19 | `types` |
| `components (root)` | 33 | `api`, `components/auth`, `components/character`, `components/chat`, `components/inspector`, `components/map`, `components/newCampaign`, `components/party`, `components/persona`, `components/prompts`, `components/shared`, `components/story`, `components/wizard`, `components/world`, `hooks`, `local`, `providers`, `types`, `utils` |
| `components/auth` | 20 | `api`, `components (root)`, `components/chat`, `components/models`, `components/prompts`, `components/providers`, `components/shared`, `hooks`, `providers`, `types`, `utils` |
| `components/character` | 14 | `api`, `components (root)`, `components/map`, `components/party`, `components/shared`, `hooks`, `types`, `utils` |
| `components/chat` | 75 | `api`, `components (root)`, `components/inspector`, `components/map`, `components/models`, `components/party`, `components/persona`, `components/shared`, `components/story`, `components/world`, `hooks`, `types`, `utils` |
| `components/inspector` | 18 | `components/chat`, `components/map`, `components/party`, `components/shared`, `components/world`, `hooks`, `types`, `utils` |
| `components/map` | 71 | `components (root)`, `components/inspector`, `components/shared`, `components/world`, `hooks`, `types`, `utils` |
| `components/models` | 15 | `components/providers`, `components/shared`, `local`, `providers`, `types`, `utils` |
| `components/newCampaign` | 9 | `api`, `components (root)`, `components/party`, `components/shared`, `hooks`, `types`, `utils` |
| `components/party` | 18 | `components (root)`, `components/map`, `components/shared`, `hooks`, `types`, `utils` |
| `components/persona` | 3 | `components (root)`, `components/shared`, `types` |
| `components/prompts` | 7 | `api`, `components (root)`, `components/shared`, `hooks`, `types`, `utils` |
| `components/providers` | 20 | `api`, `components/models`, `components/shared`, `hooks`, `local`, `providers`, `types`, `utils` |
| `components/shared` | 20 | `hooks`, `providers`, `types`, `utils` |
| `components/story` | 26 | `api`, `components (root)`, `components/chat`, `components/shared`, `components/world`, `hooks`, `types`, `utils` |
| `components/wizard` | 2 | `api`, `components (root)`, `hooks`, `types` |
| `components/workspaceGm` | 6 | `components (root)`, `components/chat`, `components/shared`, `components/world`, `hooks`, `types`, `utils` |
| `components/world` | 49 | `api`, `components (root)`, `components/character`, `components/chat`, `components/map`, `components/party`, `components/shared`, `hooks`, `types`, `utils` |
| `hooks` | 26 | `api`, `local`, `providers`, `types`, `utils` |
| `local` | 12 | `types`, `utils` |
| `main` | 1 | `App`, `styles.css` |
| `providers` | 3 | `api`, `local`, `types`, `utils` |
| `types` | 32 | *(leaf)* |
| `utils` | 60 | `local`, `types` |
| `vite-env.d` | 1 | *(leaf)* |
