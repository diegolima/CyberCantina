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
    b_11["components/prompts"]
    b_12["components/providers"]
    b_13["components/shared"]
    b_14["components/story"]
    b_15["components/wizard"]
    b_16["components/workspaceGm"]
    b_17["components/world"]
    b_18["hooks"]
    b_19["local"]
    b_20["main"]
    b_21["providers"]
    b_22["types"]
    b_23["utils"]
    b_24["vite-env.d"]
    b_0 --> b_2
    b_0 --> b_13
    b_0 --> b_14
    b_0 --> b_18
    b_0 --> b_21
    b_0 --> b_22
    b_0 --> b_23
    b_1 --> b_22
    b_2 --> b_1
    b_2 --> b_3
    b_2 --> b_4
    b_2 --> b_5
    b_2 --> b_6
    b_2 --> b_7
    b_2 --> b_9
    b_2 --> b_10
    b_2 --> b_11
    b_2 --> b_13
    b_2 --> b_14
    b_2 --> b_15
    b_2 --> b_17
    b_2 --> b_18
    b_2 --> b_19
    b_2 --> b_21
    b_2 --> b_22
    b_2 --> b_23
    b_3 --> b_1
    b_3 --> b_2
    b_3 --> b_5
    b_3 --> b_8
    b_3 --> b_11
    b_3 --> b_12
    b_3 --> b_13
    b_3 --> b_18
    b_3 --> b_21
    b_3 --> b_22
    b_3 --> b_23
    b_4 --> b_1
    b_4 --> b_2
    b_4 --> b_7
    b_4 --> b_10
    b_4 --> b_13
    b_4 --> b_18
    b_4 --> b_22
    b_4 --> b_23
    b_5 --> b_1
    b_5 --> b_2
    b_5 --> b_6
    b_5 --> b_7
    b_5 --> b_8
    b_5 --> b_10
    b_5 --> b_13
    b_5 --> b_14
    b_5 --> b_17
    b_5 --> b_18
    b_5 --> b_22
    b_5 --> b_23
    b_6 --> b_5
    b_6 --> b_7
    b_6 --> b_10
    b_6 --> b_13
    b_6 --> b_17
    b_6 --> b_18
    b_6 --> b_22
    b_6 --> b_23
    b_7 --> b_2
    b_7 --> b_6
    b_7 --> b_13
    b_7 --> b_17
    b_7 --> b_18
    b_7 --> b_22
    b_7 --> b_23
    b_8 --> b_12
    b_8 --> b_13
    b_8 --> b_19
    b_8 --> b_21
    b_8 --> b_22
    b_8 --> b_23
    b_9 --> b_1
    b_9 --> b_2
    b_9 --> b_10
    b_9 --> b_13
    b_9 --> b_18
    b_9 --> b_22
    b_9 --> b_23
    b_10 --> b_2
    b_10 --> b_7
    b_10 --> b_13
    b_10 --> b_18
    b_10 --> b_22
    b_10 --> b_23
    b_11 --> b_1
    b_11 --> b_2
    b_11 --> b_13
    b_11 --> b_18
    b_11 --> b_22
    b_11 --> b_23
    b_12 --> b_1
    b_12 --> b_8
    b_12 --> b_13
    b_12 --> b_18
    b_12 --> b_19
    b_12 --> b_21
    b_12 --> b_22
    b_12 --> b_23
    b_13 --> b_18
    b_13 --> b_21
    b_13 --> b_22
    b_13 --> b_23
    b_14 --> b_1
    b_14 --> b_2
    b_14 --> b_5
    b_14 --> b_13
    b_14 --> b_17
    b_14 --> b_18
    b_14 --> b_22
    b_14 --> b_23
    b_15 --> b_1
    b_15 --> b_2
    b_15 --> b_18
    b_15 --> b_22
    b_16 --> b_2
    b_16 --> b_5
    b_16 --> b_13
    b_16 --> b_17
    b_16 --> b_18
    b_16 --> b_22
    b_16 --> b_23
    b_17 --> b_1
    b_17 --> b_2
    b_17 --> b_4
    b_17 --> b_5
    b_17 --> b_7
    b_17 --> b_10
    b_17 --> b_13
    b_17 --> b_18
    b_17 --> b_22
    b_17 --> b_23
    b_18 --> b_1
    b_18 --> b_19
    b_18 --> b_21
    b_18 --> b_22
    b_18 --> b_23
    b_19 --> b_22
    b_19 --> b_23
    b_20 --> b_0
    b_21 --> b_1
    b_21 --> b_19
    b_21 --> b_22
    b_21 --> b_23
    b_23 --> b_19
    b_23 --> b_22
```

## Bucket Inventory

| Bucket | Files | Outgoing Dependencies |
| :--- | ---: | :--- |
| `App` | 1 | `components (root)`, `components/shared`, `components/story`, `hooks`, `providers`, `types`, `utils` |
| `api` | 19 | `types` |
| `components (root)` | 33 | `api`, `components/auth`, `components/character`, `components/chat`, `components/inspector`, `components/map`, `components/newCampaign`, `components/party`, `components/prompts`, `components/shared`, `components/story`, `components/wizard`, `components/world`, `hooks`, `local`, `providers`, `types`, `utils` |
| `components/auth` | 20 | `api`, `components (root)`, `components/chat`, `components/models`, `components/prompts`, `components/providers`, `components/shared`, `hooks`, `providers`, `types`, `utils` |
| `components/character` | 14 | `api`, `components (root)`, `components/map`, `components/party`, `components/shared`, `hooks`, `types`, `utils` |
| `components/chat` | 67 | `api`, `components (root)`, `components/inspector`, `components/map`, `components/models`, `components/party`, `components/shared`, `components/story`, `components/world`, `hooks`, `types`, `utils` |
| `components/inspector` | 16 | `components/chat`, `components/map`, `components/party`, `components/shared`, `components/world`, `hooks`, `types`, `utils` |
| `components/map` | 68 | `components (root)`, `components/inspector`, `components/shared`, `components/world`, `hooks`, `types`, `utils` |
| `components/models` | 15 | `components/providers`, `components/shared`, `local`, `providers`, `types`, `utils` |
| `components/newCampaign` | 8 | `api`, `components (root)`, `components/party`, `components/shared`, `hooks`, `types`, `utils` |
| `components/party` | 17 | `components (root)`, `components/map`, `components/shared`, `hooks`, `types`, `utils` |
| `components/prompts` | 7 | `api`, `components (root)`, `components/shared`, `hooks`, `types`, `utils` |
| `components/providers` | 20 | `api`, `components/models`, `components/shared`, `hooks`, `local`, `providers`, `types`, `utils` |
| `components/shared` | 20 | `hooks`, `providers`, `types`, `utils` |
| `components/story` | 25 | `api`, `components (root)`, `components/chat`, `components/shared`, `components/world`, `hooks`, `types`, `utils` |
| `components/wizard` | 2 | `api`, `components (root)`, `hooks`, `types` |
| `components/workspaceGm` | 6 | `components (root)`, `components/chat`, `components/shared`, `components/world`, `hooks`, `types`, `utils` |
| `components/world` | 49 | `api`, `components (root)`, `components/character`, `components/chat`, `components/map`, `components/party`, `components/shared`, `hooks`, `types`, `utils` |
| `hooks` | 26 | `api`, `local`, `providers`, `types`, `utils` |
| `local` | 12 | `types`, `utils` |
| `main` | 1 | `App`, `styles.css` |
| `providers` | 3 | `api`, `local`, `types`, `utils` |
| `types` | 31 | *(leaf)* |
| `utils` | 57 | `local`, `types` |
| `vite-env.d` | 1 | *(leaf)* |
