---
feature: security-alerts-remediation
target_version: 0.114.1
document_type: plan
status: completed
last_updated: 2026-12-10
---

# Implementation Plan — CodeQL & Dependabot Security Alerts Remediation

## Step 1: Feature Spec Package
- [x] Create isolated worktree `.worktrees/security-alerts-remediation` on branch `fix/security-alerts-remediation`
- [x] Author `FRD.md` (`docs/features/TBD-security-alerts-remediation/FRD.md`)
- [x] Author `REVIEW.md` (`docs/features/TBD-security-alerts-remediation/REVIEW.md`)
- [x] Author `PLAN.md` (`docs/features/TBD-security-alerts-remediation/PLAN.md`)
- [x] Obtain explicit user approval before writing production code

## Step 2: Frontend CodeQL Fixes
- [x] Update `frontend/src/components/world/CodexLocationDetail.tsx` (closes CodeQL #62):
  - Export structural interfaces `LoreElementCandidate`, `LoreQueryRoot`, and pure helper `findHighlightedLoreElement<T extends LoreElementCandidate>(container: LoreQueryRoot<T>, highlightedLoreId: string): T | null` returning `null` for `!highlightedLoreId`, calling static `container.querySelectorAll("[data-lore-id]")`, and matching `(typeof node.getAttribute === "function" ? node.getAttribute("data-lore-id") : node.dataset?.loreId) === highlightedLoreId`
  - Replace interpolated `querySelector(\`[data-lore-id="${escaped}"]\`)` and `.replace(/"/g, '\\"')` in the scroll effect with `findHighlightedLoreElement(detailStackRef.current, highlightedLoreId)`
- [x] Update `frontend/src/components/newCampaign/newCampaignInitializers.ts` (closes CodeQL #63 & #64):
  - Replace `Math.random()` in `getRandomPrefix()` with `crypto.getRandomValues(new Uint32Array(1))[0] % CAMPAIGN_PREFIXES.length` and a post-incremented module-scoped deterministic rotating index fallback (`const idx = fallbackPrefixIndex; fallbackPrefixIndex = (fallbackPrefixIndex + 1) % CAMPAIGN_PREFIXES.length; return CAMPAIGN_PREFIXES[idx];`) when Web Crypto is unavailable

## Step 3: Backend & Frontend Dependency Fixes
- [x] Update `backend/pyproject.toml` and `backend/uv.lock` (closes Dependabot #17–#19, #21–#47):
  - Add `"filelock>=4.3.0"` under `[project.optional-dependencies] embeddings` in `backend/pyproject.toml`
  - Run `cd backend && env -u VIRTUAL_ENV uv lock --upgrade-package filelock && env -u VIRTUAL_ENV uv sync --all-extras --frozen`
  - Verify `git diff backend/uv.lock` upgrades only `filelock` (`4.2.4 -> >= 4.3.0`) plus the `embeddings` specifier
  - Verify runtime imports and installed version: `backend/.venv/bin/python -c "import filelock, huggingface_hub, fastembed; from filelock import BaseFileLock, FileLock, SoftFileLock, Timeout; print(filelock.__version__)"`
- [x] Update `frontend/package.json` and `frontend/package-lock.json` (closes Dependabot #20):
  - Replace the `workbox-build` override in `frontend/package.json` with `"overrides": { "workbox-build": { "glob": { ".": "^14.0.9", "minimatch": "^11.0.10" } } }`
  - Run `npm --prefix frontend install --package-lock-only && npm --prefix frontend ci`
  - Verify lockfile isolation via Node script inspecting `frontend/package-lock.json`: `node_modules/minimatch >= 11.0.10`, `node_modules/glob >= 14.0.9`, `node_modules/filelist/node_modules/minimatch === "5.1.9"`, and `eslint` / `@eslint/*` `minimatch === "3.1.5"`

## Step 4: Regression Tests
- [x] Add Node-only Vitest tests covering `findHighlightedLoreElement` in `frontend/src/components/__tests__/worldCodex.test.tsx`:
  - Assert `querySelectorAll` is invoked with the exact static literal `"[data-lore-id]"`
  - Assert empty `highlightedLoreId` and unmatched IDs return `null`
  - Assert exact match works cleanly for adversarial IDs containing `\`, `"`, `\"`, `'`, `]`, and `\n` across both `getAttribute` and `dataset.loreId` node shapes without casts or exceptions
- [x] Add Node-only Vitest tests covering `getRandomPrefix()` in `frontend/src/components/__tests__/newCampaignModal.test.tsx`:
  - Add `afterEach(() => { vi.unstubAllGlobals(); })` to guarantee global `crypto` cleanup on failure
  - Test `crypto.getRandomValues` path deterministically via `vi.stubGlobal("crypto", ...)` returning valid `CAMPAIGN_PREFIXES` entries
  - Test `crypto = undefined` fallback path returns valid rotating `CAMPAIGN_PREFIXES` entries including index `0` (`CAMPAIGN_PREFIXES[0]`) and wrap-around across `CAMPAIGN_PREFIXES.length + 1` calls

## Step 5: Verification Gates
- [x] Backend checks (run inside `.worktrees/security-alerts-remediation`):
  - `cd backend && .venv/bin/ruff check app tests ../scripts/generate_arch_docs.py ../scripts/check_code_budgets.py && .venv/bin/pyright --pythonpath .venv/bin/python && .venv/bin/tach check`
  - `backend/.venv/bin/pytest backend/tests`
  - In `bash` from worktree root: `uvx --python backend/.venv/bin/python pip-audit --no-deps --disable-pip -r <(cd backend && uv export --all-extras --no-hashes --locked --no-emit-project)` (confirm `No known vulnerabilities found`, exit code `0`)
- [x] Frontend checks (run inside `.worktrees/security-alerts-remediation`):
  - `npm --prefix frontend audit` (`0` vulnerabilities)
  - `npm --prefix frontend run lint && (cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) && npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
  - Verify `frontend/dist/sw.js` contains `precacheAndRoute` entries and does not precache `webgpu.worker-` (e.g., via `node -e` assertion on `frontend/dist/sw.js`)
- [x] Code budgets & architecture docs checks (run inside `.worktrees/security-alerts-remediation`):
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check && backend/.venv/bin/python scripts/check_code_budgets.py --check-clean-caps`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py --check`
- [x] Local CodeQL CLI SARIF verification (per `github-security-triage` skill):
  - From `.worktrees/security-alerts-remediation`, copy tracked/non-ignored worktree files via `git ls-files -co --exclude-standard` into isolated `/tmp/codeql_src`
  - Run `codeql/javascript-queries:codeql-suites/javascript-security-extended.qls`
  - Confirm `0` alerts in `CodexLocationDetail.tsx` and `newCampaignInitializers.ts`
  - Remove `/tmp/codeql_*`

## Step 6: Planned Wiki Updates
- **None required:** All changes are internal security hardening and dependency hygiene with zero user-facing workflow, UI, mechanic, or setup changes.
