---
feature: security-alerts-remediation
target_version: 0.114.1
document_type: review
status: completed
last_updated: 2026-12-10
---

# Pre-Implementation Review — CodeQL & Dependabot Security Alerts Remediation

## Architectural Risks & Mitigations

### 1. CSS Selector Matching Semantics & Node-Only Vitest Coverage (`CodexLocationDetail.tsx`)
- **Trap:** Keeping any form of CSS attribute selector interpolation (even after escaping `\` and `"`) remains fragile against CSS control characters, brackets, or newlines. Furthermore, `frontend/package.json` runs Vitest in a Node-only environment without `jsdom` or `@testing-library/react`: typing the helper with `Pick<HTMLElement, "querySelectorAll">` / `HTMLElement | null` would fail strict `tsc --typeRoots ./node_modules/@types --noEmit` on plain Node test mocks (`HTMLElement["querySelectorAll"]` returns `NodeListOf<...>`, and `Element` lacks `.dataset`).
- **Mitigation:**
  - Replace the interpolated `querySelector(\`[data-lore-id="${escaped}"]\`)` call with a static `container.querySelectorAll("[data-lore-id]")` scan matching `(typeof node.getAttribute === "function" ? node.getAttribute("data-lore-id") : node.dataset?.loreId) === highlightedLoreId` (and returning `null` early when `!highlightedLoreId`).
  - Export `LoreElementCandidate`, `LoreQueryRoot`, and generic `findHighlightedLoreElement<T extends LoreElementCandidate>(container: LoreQueryRoot<T>, highlightedLoreId: string): T | null` from `CodexLocationDetail.tsx` (keeping `CodexLocationDetail.tsx` ~585 LOC, well below the `800 LOC` budget, without adding lines to `codexHelpers.ts`). Both `detailStackRef.current` (`HTMLDivElement`, whose `NodeListOf<Element>` satisfies `ArrayLike<Element>` and `Element.scrollIntoView` exists natively) and Node-only Vitest structural mocks typecheck cleanly with zero casts.

### 2. Plain HTTP LAN & Non-Crypto Environment Fallback (`newCampaignInitializers.ts`)
- **Trap:** Replacing `Math.random()` with `crypto.randomUUID()` would fail or throw on plain HTTP LAN origins (`http://192.168.x.x`, non-Secure Context) and isn't an integer index anyway, while referencing `crypto.getRandomValues` unconditionally could fail in stripped-down SSR or test globals.
- **Mitigation:**
  - Gate on `typeof crypto !== "undefined" && typeof crypto.getRandomValues === "function"`, which is available in browsers over both HTTPS and plain HTTP LAN as well as Node 20+.
  - Use `crypto.getRandomValues(new Uint32Array(1))[0] % CAMPAIGN_PREFIXES.length` (modulo bias across 10 items from $2^{32}$ is $< 1.4 \times 10^{-9}$, negligible for a cosmetic campaign title prefix).
  - Fall back to a post-incremented deterministic module-scoped rotating index (`const idx = fallbackPrefixIndex; fallbackPrefixIndex = (fallbackPrefixIndex + 1) % CAMPAIGN_PREFIXES.length; return CAMPAIGN_PREFIXES[idx];`) when Web Crypto is unavailable, removing `Math.random()` entirely from `newCampaignInitializers.ts`.
  - In Vitest tests using `vi.stubGlobal("crypto", ...)`, pair with `afterEach(() => { vi.unstubAllGlobals(); })` so failed assertions never leak stubbed globals across tests.

### 3. Scoped npm Override Blast Radius (`workbox-build > glob > minimatch`)
- **Trap:** Writing `"workbox-build": { "glob": "^14.0.6", "minimatch": "^11.0.10" }` or a top-level `"minimatch": "^11.0.10"` override in `frontend/package.json` would recursively overwrite `workbox-build -> @trickfilm400/rollup-plugin-off-main-thread -> ejs -> jake -> filelist@1.0.6 -> minimatch@5.1.9` (and potentially `eslint` -> `minimatch@3.1.5`), risking breaking legacy v3/v5 API consumers that are not in the `>= 11.0.6, <= 11.0.9` vulnerable range.
- **Mitigation:**
  - Use npm's nested `"."` package syntax under `workbox-build`:
    ```json
    "overrides": {
      "workbox-build": {
        "glob": {
          ".": "^14.0.9",
          "minimatch": "^11.0.10"
        }
      }
    }
    ```
  - Verified npm metadata: `glob@14.0.9` declares `engines.node: "18 || 20 || >=22"` and depends on `minimatch@^11.0.8`; `minimatch@11.0.12` declares `engines.node: "20 || >=22"` with both CJS (`./dist/commonjs/index.js`) and ESM (`./dist/esm/index.js`) exports. Both `frontend/Dockerfile` (`node:22-alpine`) and GitHub Actions CI run Node 22+.
  - After regenerating `frontend/package-lock.json`, verify that `node_modules/minimatch` resolves `>= 11.0.10`, `node_modules/filelist/node_modules/minimatch` remains `5.1.9`, `eslint` keeps `3.1.5`, `npm --prefix frontend audit` reports `0` vulnerabilities, and `frontend/dist/sw.js` still builds with the expected precache manifest and `webgpu.worker-*.js` exclusion.

### 4. Backend Docker vs. `uv.lock` Consistency (`filelock>=4.3.0`)
- **Trap:** Running only `uv lock --upgrade-package filelock` without declaring `"filelock>=4.3.0"` in `backend/pyproject.toml` would update `backend/uv.lock` for CI/local `uv sync`, but `backend/Dockerfile` installs via `pip install --no-cache-dir ".[embeddings]"` directly from `pyproject.toml` without `uv.lock` — leaving Docker builds dependent on PyPI resolution timing. Conversely, adding `filelock` to core `[project] dependencies` would install it even when `[embeddings]` is omitted. Additionally, running `uv sync` without `env -u VIRTUAL_ENV` or `--all-extras --frozen` risks mutating an inherited shell `VIRTUAL_ENV` or drifting from `scripts/worktree.sh`.
- **Mitigation:**
  - Add `"filelock>=4.3.0"` specifically inside `[project.optional-dependencies] embeddings` in `backend/pyproject.toml`, then run `cd backend && env -u VIRTUAL_ENV uv lock --upgrade-package filelock && env -u VIRTUAL_ENV uv sync --all-extras --frozen`.
  - Verify `git diff backend/uv.lock` upgrades only `filelock` (`4.2.4 -> >= 4.3.0`, expected `4.4.2`) plus the `embeddings` specifier, and smoke-test `filelock`, `huggingface_hub`, and `fastembed` imports in `backend/.venv/bin/python`.
  - Verified compatibility: `huggingface-hub==1.33.0` requires `filelock>=3.10.0` (unbounded upper limit) and `filelock==4.4.2` requires `Python >=3.11` (compatible with Python 3.14).

### 5. Layer Boundaries, Code Budgets & Local CodeQL Verification
- **Checks:** Neither `CodexLocationDetail.tsx` nor `newCampaignInitializers.ts` introduces new module imports (`dependency-cruiser` / `arch:check` remains unaffected, and `tach check` remains clean). File sizes stay well below CI budgets (`CodexLocationDetail.tsx` ~585 LOC vs. `800 LOC` limit; `newCampaignInitializers.ts` ~245 LOC), and `scripts/check_code_budgets.py` matches CI with both `--check` and `--check-clean-caps`.
- **Local CodeQL CLI Gate:** Run `/home/linuxbrew/.linuxbrew/bin/codeql` (`codeql/javascript-queries:codeql-suites/javascript-security-extended.qls`) from the worktree root `.worktrees/security-alerts-remediation` over an isolated `/tmp/codeql_src` copy of tracked/non-ignored worktree files (per the `github-security-triage` skill) to confirm `0` alerts in `CodexLocationDetail.tsx` and `newCampaignInitializers.ts` before handoff, then remove `/tmp/codeql_*`.
