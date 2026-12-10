---
feature: security-alerts-remediation
target_version: 0.114.1
document_type: frd
status: completed
last_updated: 2026-12-10
---

# Feature Requirements Document — CodeQL & Dependabot Security Alerts Remediation

## 1. Overview & Triage Summary

This document captures the triage of all **34 open GitHub security alerts** on `main` (`402c5ca4`), consisting of **3 CodeQL code-scanning alerts** (from the latest analyses on `402c5ca4`: JavaScript/TypeScript analysis `2366950422` = 3 alerts, Python analysis `2366947270` = 0 alerts, GitHub Actions analysis `2366937311` = 0 alerts) and **31 Dependabot alerts** across Python (`backend/uv.lock`) and npm (`frontend/package-lock.json`), cross-checked against local `pip-audit` and `npm --prefix frontend audit`.

| Alert | Rule / Advisory | Severity | Location / Package | Triage Verdict | Action |
|---|---|---|---|---|---|
| **CodeQL #62** | `js/incomplete-sanitization` (CWE-116) | High / Warning | `frontend/src/components/world/CodexLocationDetail.tsx:88` | **Valid (True Positive)** | **Fix Required** (FR-1) |
| **CodeQL #63 & #64** | `js/insecure-randomness` | High / Warning | `frontend/src/components/newCampaign/newCampaignInitializers.ts:44 -> 124,125` | **False Positive on Security Impact** (cosmetic campaign name prefix) | **Hygiene Fix Recommended** (FR-2) |
| **Dependabot #17–#19, #21–#47** (30 alerts) | 30 `filelock` CVEs (5 Medium CVSS 4.4–4.7, 25 Low CVSS 2.2–3.6; patched `4.2.12` / `4.3.0`) | Medium (5) / Low (25) | `backend/uv.lock` (`fastembed==0.9.1 -> huggingface-hub==1.33.0 -> filelock==4.2.4`) | **Valid Upstream CVEs** (low runtime exposure in single-user container; shared-host race advisories valid) | **Fix Required** (FR-3) |
| **Dependabot #20** (1 alert) | `GHSA-3924-r96c-gp9w` / `CVE-2026-141514` (`minimatch` `>= 11.0.6, <= 11.0.9`, patched `11.0.10`, CVSS 3.7) | Low | `frontend/package-lock.json` (`vite-plugin-pwa@2.0.0 -> workbox-build@7.4.1 -> glob@14.0.6 -> minimatch@11.0.9`) | **Valid Upstream CVE, Dev-Only Exposure** (Vite build-time tooling over static globs) | **Fix Cleanly via Scoped Override** (FR-4) |

### Detailed Triage Findings

1. **CodeQL #62 (`js/incomplete-sanitization` in `frontend/src/components/world/CodexLocationDetail.tsx:88`) — Valid (True Positive)**
   - Line 88 builds a CSS attribute selector using `const escaped = highlightedLoreId.replace(/"/g, '\\"');` and passes it to `detailStackRef.current.querySelector<HTMLElement>(\`[data-lore-id="${escaped}"]\`)` at lines 89–91.
   - Because backslashes (`\`) and other CSS string metacharacters are not escaped before escaping `"`, an ID ending with `\` or containing `\"` leaves an unescaped quote in the selector string and throws a `DOMException` (`SyntaxError`) inside `querySelector`.
   - Note that sibling component `frontend/src/components/map/MapLoreSection.tsx:151-158` already avoids selector interpolation completely by querying static `"[data-lore-id]"` nodes and matching `node.dataset.loreId === highlightedLoreId`.

2. **CodeQL #63 & #64 (`js/insecure-randomness` in `frontend/src/components/newCampaign/newCampaignInitializers.ts:44 -> 124,125`) — False Positive on Security Impact**
   - `getRandomPrefix()` (`newCampaignInitializers.ts:43-46`) picks one of 10 cosmetic campaign title prefixes (`CAMPAIGN_PREFIXES`, e.g., `"Chronicles of"`) via `Math.floor(Math.random() * CAMPAIGN_PREFIXES.length)`.
   - `useNewCampaignState.ts` initializes `activePrefix` and `campaignName` from `getRandomPrefix()` and forwards `activePrefix` (line 124) and `campaignName` (line 125) into `buildCreateCampaignPayload(params)` alongside security-adjacent parameter names (`nonSecretReachableIds`), triggering CodeQL's security-context heuristic.
   - There is zero authentication, session, CSRF, token, or cryptographic role; the user can freely edit the campaign name. Replacing `Math.random()` with `crypto.getRandomValues` (plus a deterministic rotating fallback when Web Crypto is unavailable) eliminates both alerts cleanly without suppression comments, matching prior CyberCantina remediation precedent (`0.52.4` #54/#55, `0.70.1` #61).

3. **Dependabot #17–#19, #21–#47 (`filelock==4.2.4` in `backend/uv.lock`) — Valid Upstream CVEs**
   - `backend/uv.lock` pins `filelock==4.2.4`, pulled transitively via optional `embeddings` extra `cybercantina-backend[embeddings] -> fastembed==0.9.1 -> huggingface-hub==1.33.0 (filelock>=3.10.0)`.
   - Local `pip-audit` against `uv export --all-extras --no-hashes --locked --no-emit-project` confirms exactly these **30** vulnerabilities in `backend/uv.lock` and **0** in any other locked dependency (`opentelemetry-api` is already `1.45.2`):
     - **5 Medium (CVSS 4.4–4.7, all fixed in `4.3.0`):**
       - `#17` (`CVE-2026-144349` / `GHSA-jcf5-mpj4-xfg8`, CVSS 4.4, `>= 4.2.1, <= 4.2.12`): `ReadWriteLock` can remove unrelated empty directories
       - `#23` (`CVE-2026-144335` / `GHSA-cx2x-xp53-fq3w`, CVSS 4.7, `< 4.3.0`): Failed async lock construction disables fork resets for other locks
       - `#26` (`CVE-2026-144340` / `GHSA-c7vg-7rqj-fjhq`, CVSS 4.7, `< 4.3.0`): Untrusted lock waits can stall release of private async locks
       - `#35` (`CVE-2026-144395` / `GHSA-22wc-j8c9-7gxg`, CVSS 4.4, `< 4.3.0`): `ReadWriteLock` can overwrite victim-owned files through a directory swap
       - `#45` (`CVE-2026-144334` / `GHSA-fmp2-7mgr-gp5h`, CVSS 4.7, `< 4.3.0`): Planted Windows path prevents private soft-lock recovery
     - **25 Low (CVSS 2.2–3.6):** `#18`, `#19`, `#21` (`CVE-2026-144405`, fixed in `4.2.12`), `#22`, `#24`, `#25`, `#27`–`#34`, `#36`–`#44`, `#46`, `#47` (all others fixed in `4.3.0`).
   - **Exposure & compatibility:** In production (`backend/Dockerfile`), `fastembed` runs as unprivileged user `cantina` in an isolated Linux container, limiting local multi-user lock race exposure, though Linux multi-user/shared-tmp advisories remain relevant on shared dev/CI hosts. PyPI's latest `filelock==4.4.2` requires `Python >=3.11` (compatible with `python:3.14-slim` and `huggingface-hub==1.33.0`'s `filelock>=3.10.0`).

4. **Dependabot #20 (`minimatch@11.0.9` in `frontend/package-lock.json`) — Valid Upstream CVE, Dev-Only Exposure**
   - `frontend/package-lock.json` currently resolves `vite-plugin-pwa@2.0.0 -> workbox-build@7.4.1 -> glob@14.0.6` (via the existing `"overrides": { "workbox-build": { "glob": "^14.0.6" } }` in `frontend/package.json`) `-> minimatch@11.0.9` (`>= 11.0.6, <= 11.0.9`), which is affected by `GHSA-3924-r96c-gp9w` / `CVE-2026-141514` (*Proto Key Bypasses Cache-Key Weighting in minimatch's Shared Matcher Cache*, CVSS 3.7, patched in `11.0.10`).
   - `npm --prefix frontend audit` confirms this single `low` advisory and `0` others.
   - **Exposure & compatibility:** `workbox-build` runs strictly at Vite build time (`node:22-alpine` builder stage in `frontend/Dockerfile`) over static `globPatterns` and `globIgnores` in `frontend/vite.config.ts`; neither `glob` nor `minimatch` ships in the `nginx` runtime image or browser bundle. `glob@14.0.9` (`engines.node: "18 || 20 || >=22"`) and `minimatch@11.0.12` (`engines.node: "20 || >=22"`, CJS + ESM exports) are fully compatible with Node 22+.

---

## 2. Functional Requirements

### FR-1: Selector-Free Lore Element Lookup in `CodexLocationDetail.tsx` (Closes CodeQL #62)
1. Remove the interpolated `[data-lore-id="${escaped}"]` CSS selector and `.replace(/"/g, '\\"')` escaping in `frontend/src/components/world/CodexLocationDetail.tsx`.
2. Implement and export a small pure helper with structural DOM/mock compatibility (no type casts required in Node-only Vitest or strict `tsc`):
   ```ts
   export interface LoreElementCandidate {
     dataset?: { loreId?: string };
     getAttribute?(name: string): string | null;
   }
   export interface LoreQueryRoot<T extends LoreElementCandidate = Element> {
     querySelectorAll(selectors: string): ArrayLike<T>;
   }
   export function findHighlightedLoreElement<T extends LoreElementCandidate>(
     container: LoreQueryRoot<T>,
     highlightedLoreId: string
   ): T | null
   ```
   Return `null` immediately when `!highlightedLoreId`, call `container.querySelectorAll("[data-lore-id]")` (static literal), and return the first element where `(typeof node.getAttribute === "function" ? node.getAttribute("data-lore-id") : node.dataset?.loreId) === highlightedLoreId` (or `null` if unmatched).
3. Use `findHighlightedLoreElement(detailStackRef.current, highlightedLoreId)` inside `CodexLocationDetail`'s `highlightedLoreId` scroll effect.
4. Preserve exact scroll-into-view behavior (`{ behavior: "smooth", block: "nearest" }` when `typeof el.scrollIntoView === "function"`), match elements by exact ID equality—including IDs containing `\`, `"`, `'`, `]`, or newlines—without throwing a `SyntaxError`, and return `null` when `highlightedLoreId` is empty or no matching element exists.

### FR-2: Web Crypto Prefix Selection in `newCampaignInitializers.ts` (Closes CodeQL #63 & #64)
1. Replace `Math.random()` in `getRandomPrefix()` (`frontend/src/components/newCampaign/newCampaignInitializers.ts`) with a 2-tier generator with zero `Math.random()` usage:
   - **Tier 1:** When `typeof crypto !== "undefined" && typeof crypto.getRandomValues === "function"`, draw a `Uint32Array(1)` and select `CAMPAIGN_PREFIXES[buf[0] % CAMPAIGN_PREFIXES.length]`.
   - **Tier 2:** When `crypto.getRandomValues` is unavailable, select and post-increment a module-scoped deterministic index (`const idx = fallbackPrefixIndex; fallbackPrefixIndex = (fallbackPrefixIndex + 1) % CAMPAIGN_PREFIXES.length; return CAMPAIGN_PREFIXES[idx];`).
2. Preserve `CAMPAIGN_PREFIXES`, `getRandomPrefix(): string`, and `buildCreateCampaignPayload` signatures and behaviors unchanged.

### FR-3: Upgrade `filelock` to Patched `>=4.3.0` in Backend Embeddings Dependencies (Closes Dependabot #17–#19, #21–#47)
1. Add `"filelock>=4.3.0"` to `[project.optional-dependencies] embeddings` in `backend/pyproject.toml` so both `backend/uv.lock` and `backend/Dockerfile`'s `pip install --no-cache-dir ".[embeddings]"` enforce the patched floor without adding `filelock` to core non-embeddings installs.
2. Refresh `backend/uv.lock` and the worktree environment (`cd backend && env -u VIRTUAL_ENV uv lock --upgrade-package filelock && env -u VIRTUAL_ENV uv sync --all-extras --frozen`), resolving `filelock >= 4.3.0` (latest `4.4.2`), and verify `git diff backend/uv.lock` upgrades only `filelock` plus the `embeddings` specifier.
3. Verify runtime compatibility (`filelock`, `huggingface_hub`, `fastembed`) and confirm `pip-audit` reports `0` known vulnerabilities across all locked backend packages (`core`, `embeddings`, and `dev`).

### FR-4: Nested Scoped `workbox-build > glob > minimatch` Override (Closes Dependabot #20)
1. Update `overrides` in `frontend/package.json` using npm's nested `"."` package syntax scoped strictly to `workbox-build > glob`:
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
   This upgrades `glob` (`14.0.6 -> 14.0.9`) and `minimatch` (`11.0.9 -> >= 11.0.10`, expected `11.0.12`) for `workbox-build` without affecting `filelist@1.0.6 -> minimatch@5.1.9` or `eslint` -> `minimatch@3.1.5`.
2. Regenerate `frontend/package-lock.json` via `npm --prefix frontend install --package-lock-only` and validate clean install via `npm --prefix frontend ci`.
3. Verify `npm --prefix frontend audit` reports `0` vulnerabilities, `npm --prefix frontend run build` succeeds on Node 22+, and `frontend/dist/sw.js` preserves expected precache manifest behavior (`globPatterns` / `globIgnores`).

---

## 3. Non-Goals

- Modifying unflagged `Math.random()` UI draft-ID helpers outside the reported CodeQL alerts (e.g., `worldDraftMappers.ts`, `PersonaEditorModal.tsx`, `MapLoreSection.tsx`, `MapPropsSection.tsx`, `topologyProjection.ts`, `routingHelpers.ts`, `api/client.ts`).
- Suppressing CodeQL or Dependabot alerts with inline ignore comments or weakening security query suites.
- Downgrading `vite-plugin-pwa@^2.0.0` or altering PWA service-worker caching rules.
- Changing container Area Lore highlighting behavior or adding new UI states in `CodexLocationDetail.tsx`.
- Updating `../cybercantina-wiki` (no user-facing features, controls, mechanics, or setup steps change).
