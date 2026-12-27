import { describe, expect, it } from "vitest";
import adminUsersTabSource from "../../components/auth/AdminUsersTab.tsx?raw";
import authScreenSource from "../../components/auth/AuthScreen.tsx?raw";
import initialSetupScreenSource from "../../components/auth/InitialSetupScreen.tsx?raw";
import profileAccountTabSource from "../../components/auth/ProfileAccountTab.tsx?raw";
import appAuthenticatedWorkspaceSource from "../../components/AppAuthenticatedWorkspace.tsx?raw";
import chatStageSource from "../../components/ChatStage.tsx?raw";
import homeScreenSource from "../../components/HomeScreen.tsx?raw";
import { shouldEnterSubmitComposer } from "../../components/chat/chatHelpers";
import liveStreamingTurnCardSource from "../../components/chat/LiveStreamingTurnCard.tsx?raw";
import chatStageHeaderSource from "../../components/chat/stage/ChatStageHeader.tsx?raw";
import { shouldDeferTurnCardRendering } from "../../components/chat/stage/chatStageHelpers";
import imageLightboxModalSource from "../../components/shared/ImageLightboxModal.tsx?raw";
import themePaneBackdropSource from "../../components/shared/ThemePaneBackdrop.tsx?raw";
import { classifyFetchError, probeRemoteProvider } from "../../local/remoteProviderDriver";
import { formatDocumentTitle } from "../documentTitle";
import { isImeComposing } from "../keyboard";

const FS_SPEC = "node:fs";

interface NodeFsMinimal {
  readdirSync: (path: URL) => string[];
  readFileSync: (path: URL, encoding: string) => string;
}

async function getNodeFs(): Promise<NodeFsMinimal> {
  return (await import(/* @vite-ignore */ FS_SPEC)) as NodeFsMinimal;
}

async function readStylePartial(filename: string): Promise<string> {
  const fs = await getNodeFs();
  return fs.readFileSync(
    new URL(`../../styles/${filename}`, import.meta.url),
    "utf8"
  );
}

describe("isImeComposing & shouldEnterSubmitComposer", () => {
  it("detects standard isComposing and WebKit/Safari keyCode 229", () => {
    expect(isImeComposing({})).toBe(false);
    expect(isImeComposing({ isComposing: false, keyCode: 13 })).toBe(false);
    expect(isImeComposing({ isComposing: true })).toBe(true);
    expect(isImeComposing({ nativeEvent: { isComposing: true } })).toBe(true);
    expect(isImeComposing({ keyCode: 229 })).toBe(true);
    expect(isImeComposing({ nativeEvent: { keyCode: 229 } })).toBe(true);
  });

  it("blocks Enter submission when IME composition is active", () => {
    expect(
      shouldEnterSubmitComposer(
        { key: "Enter", shiftKey: false, isComposing: true },
        false
      )
    ).toBe(false);
    expect(
      shouldEnterSubmitComposer(
        { key: "Enter", shiftKey: false, nativeEvent: { keyCode: 229 } },
        false
      )
    ).toBe(false);
    expect(
      shouldEnterSubmitComposer(
        { key: "Enter", shiftKey: false, ctrlKey: true, keyCode: 229 },
        true
      )
    ).toBe(false);
    expect(
      shouldEnterSubmitComposer({ key: "Enter", shiftKey: false }, false)
    ).toBe(true);
    // WebKit/Safari bug 165004: compositionend before Enter still leaves keyCode === 229
    expect(
      shouldEnterSubmitComposer(
        { key: "Enter", shiftKey: false, isComposing: false, keyCode: 229 },
        false
      )
    ).toBe(false);
    // Coarse pointer (mobile/tablet) Ctrl/Cmd+Enter also respects active IME composition
    expect(
      shouldEnterSubmitComposer(
        { key: "Enter", shiftKey: false, metaKey: true, isComposing: true },
        true
      )
    ).toBe(false);
    expect(
      shouldEnterSubmitComposer(
        { key: "Enter", shiftKey: false, metaKey: true, isComposing: false },
        true
      )
    ).toBe(true);
  });
});

describe("FR-2 credential autofill metadata", () => {
  it("wires passkey current-password autofill and label while leaving admin CRUD free of new-password", () => {
    expect(profileAccountTabSource).toContain('id="passkey-current-password"');
    expect(profileAccountTabSource).toContain('htmlFor="passkey-current-password"');
    expect(profileAccountTabSource).toContain('autoComplete="current-password"');
    expect(adminUsersTabSource).not.toContain('autoComplete="new-password"');
  });
});

describe("formatDocumentTitle", () => {
  it("formats concise view-specific titles across shell states", () => {
    expect(formatDocumentTitle({ authChecking: true })).toBe("CyberCantina");
    expect(formatDocumentTitle({ serverUnreachable: true })).toBe(
      "Server Unreachable — CyberCantina"
    );
    expect(formatDocumentTitle({ setupRequired: true })).toBe(
      "Setup — CyberCantina"
    );
    expect(formatDocumentTitle({ hasUser: false })).toBe(
      "Sign In — CyberCantina"
    );
    expect(formatDocumentTitle({ hasUser: true })).toBe("Home — CyberCantina");
    expect(
      formatDocumentTitle({ hasUser: true, campaignTitle: "  " })
    ).toBe("Home — CyberCantina");
    expect(
      formatDocumentTitle({ hasUser: true, campaignTitle: "Neon Meridian" })
    ).toBe("Neon Meridian — CyberCantina");
  });
});

describe("shouldDeferTurnCardRendering", () => {
  it("keeps the latest 3 unchaptered turns eager and defers older quiescent turns", () => {
    expect(
      shouldDeferTurnCardRendering({
        isInsideChapter: false,
        turnIndex: 0,
        segmentLength: 5,
        isEditing: false,
        isHighlighted: false,
        hasOpenPopover: false,
      })
    ).toBe(true);

    expect(
      shouldDeferTurnCardRendering({
        isInsideChapter: false,
        turnIndex: 2,
        segmentLength: 5,
        isEditing: false,
        isHighlighted: false,
        hasOpenPopover: false,
      })
    ).toBe(false);
  });

  it("keeps the top 3 turns of an expanded chapter eager (top-down reading)", () => {
    expect(
      shouldDeferTurnCardRendering({
        isInsideChapter: true,
        turnIndex: 0,
        segmentLength: 10,
        isEditing: false,
        isHighlighted: false,
        hasOpenPopover: false,
      })
    ).toBe(false);

    expect(
      shouldDeferTurnCardRendering({
        isInsideChapter: true,
        turnIndex: 2,
        segmentLength: 10,
        isEditing: false,
        isHighlighted: false,
        hasOpenPopover: false,
      })
    ).toBe(false);

    expect(
      shouldDeferTurnCardRendering({
        isInsideChapter: true,
        turnIndex: 3,
        segmentLength: 10,
        isEditing: false,
        isHighlighted: false,
        hasOpenPopover: false,
      })
    ).toBe(true);
  });

  it("never defers editing, highlighted, or popover-open turns", () => {
    for (const overrides of [
      { isEditing: true },
      { isHighlighted: true },
      { hasOpenPopover: true },
    ]) {
      expect(
        shouldDeferTurnCardRendering({
          isInsideChapter: false,
          turnIndex: 0,
          segmentLength: 20,
          isEditing: false,
          isHighlighted: false,
          hasOpenPopover: false,
          ...overrides,
        })
      ).toBe(false);
      expect(
        shouldDeferTurnCardRendering({
          isInsideChapter: true,
          turnIndex: 5,
          segmentLength: 20,
          isEditing: false,
          isHighlighted: false,
          hasOpenPopover: false,
          ...overrides,
        })
      ).toBe(false);
    }
  });

  it("handles exact unchaptered boundary at segmentLength 3 vs 4", () => {
    expect(
      shouldDeferTurnCardRendering({
        isInsideChapter: false,
        turnIndex: 0,
        segmentLength: 3,
        isEditing: false,
        isHighlighted: false,
        hasOpenPopover: false,
      })
    ).toBe(false);
    expect(
      shouldDeferTurnCardRendering({
        isInsideChapter: false,
        turnIndex: 0,
        segmentLength: 4,
        isEditing: false,
        isHighlighted: false,
        hasOpenPopover: false,
      })
    ).toBe(true);
  });
});

describe("classifyFetchError & probeRemoteProvider", () => {
  it("classifies TimeoutError and non-external AbortError as timeout, and external abort as unknown", () => {
    const timeoutErr = new DOMException("Timed out", "TimeoutError");
    const abortErr = new DOMException("Aborted", "AbortError");

    expect(classifyFetchError(timeoutErr, "https://example.test", false).code).toBe(
      "timeout"
    );
    expect(classifyFetchError(timeoutErr, "https://example.test", true).code).toBe(
      "timeout"
    );
    expect(classifyFetchError(abortErr, "https://example.test", false).code).toBe(
      "timeout"
    );

    const cancelled = classifyFetchError(abortErr, "https://example.test", true);
    expect(cancelled.code).toBe("unknown");
    expect(cancelled.message).toBe("Probe cancelled.");

    expect(
      classifyFetchError(new TypeError("Failed to fetch"), "https://example.test")
        .code
    ).toBe("cors_or_network_error");
  });

  it("handles TimeoutError, external abort, and AbortSignal.any-less fallback end-to-end", async () => {
    const originalFetch = globalThis.fetch;
    const abortSignalCtor = AbortSignal as unknown as { any?: unknown };
    const originalAny = abortSignalCtor.any;
    try {
      globalThis.fetch = (async () => {
        throw new DOMException("Signal timed out", "TimeoutError");
      }) as typeof fetch;
      const timeoutRes = await probeRemoteProvider({
        type: "ollama",
        baseUrl: "https://example.test",
      });
      expect(timeoutRes.reachable).toBe(false);
      expect(timeoutRes.error_code).toBe("timeout");

      const externalCtrl = new AbortController();
      externalCtrl.abort();
      globalThis.fetch = (async () => {
        throw new DOMException("Aborted", "AbortError");
      }) as typeof fetch;
      const cancelledRes = await probeRemoteProvider({
        type: "ollama",
        baseUrl: "https://example.test",
        signal: externalCtrl.signal,
      });
      expect(cancelledRes.reachable).toBe(false);
      expect(cancelledRes.error_code).toBe("unknown");
      expect(cancelledRes.error).toBe("Probe cancelled.");

      // When AbortSignal.any is unavailable, fallback still combines external abort and timeout:
      // an aborted external signal cancels immediately ("Probe cancelled."), while an active
      // external signal preserves "timeout" classification on timeout AbortError.
      abortSignalCtor.any = undefined;
      const fallbackCancelledRes = await probeRemoteProvider({
        type: "ollama",
        baseUrl: "https://example.test",
        signal: externalCtrl.signal,
      });
      expect(fallbackCancelledRes.reachable).toBe(false);
      expect(fallbackCancelledRes.error_code).toBe("unknown");
      expect(fallbackCancelledRes.error).toBe("Probe cancelled.");

      const activeExternalCtrl = new AbortController();
      const fallbackTimeoutRes = await probeRemoteProvider({
        type: "ollama",
        baseUrl: "https://example.test",
        signal: activeExternalCtrl.signal,
      });
      expect(fallbackTimeoutRes.reachable).toBe(false);
      expect(fallbackTimeoutRes.error_code).toBe("timeout");
    } finally {
      globalThis.fetch = originalFetch;
      abortSignalCtor.any = originalAny;
    }
  });
});

describe("modern web CSS & accessibility contracts", () => {
  it("enforces scrollbar standard-first order, contrast tokens, forced-colors, content-visibility, focus-visible rings, and safe @container scope", async () => {
    const tokensCss = await readStylePartial("00-tokens.css");
    const baseCss = await readStylePartial("01-base-and-shell.css");
    const primitivesCss = await readStylePartial("02-primitives.css");
    const turnsCss = await readStylePartial("04a-chat-stage-and-turns.css");
    const modalsCss = await readStylePartial("07a-modals-forms-and-auth.css");
    const notesCss = await readStylePartial("08-notes.css");
    const modelDeckCss = await readStylePartial("09e-model-deck-and-pickers.css");
    const homeCss = await readStylePartial("10-home.css");
    const codexCss = await readStylePartial("12a-world-codex-browser.css");
    const mapControlsCss = await readStylePartial("13e-map-canvas-controls.css");
    const mdEditorCss = await readStylePartial("14d-chapter-markdown-and-editor.css");
    const responsiveShellCss = await readStylePartial("15a-responsive-shell-and-mobile.css");
    const a11yCss = await readStylePartial("15b-responsive-phone-and-a11y.css");

    expect(tokensCss).toContain("--scrollbar-thumb:");
    expect(tokensCss).toContain("@media (prefers-contrast: more)");

    const stdIdx = baseCss.indexOf("scrollbar-color: var(--scrollbar-thumb)");
    const fallbackIdx = baseCss.indexOf("@supports not (scrollbar-color: auto)");
    expect(stdIdx).toBeGreaterThan(-1);
    expect(fallbackIdx).toBeGreaterThan(stdIdx);
    expect(baseCss.slice(fallbackIdx)).toContain("scrollbar-width: auto;");
    expect(baseCss).not.toMatch(/transition[^;]*scrollbar-color/);

    expect(a11yCss).toContain("@media (forced-colors: active)");

    // FR-8: Every control that suppresses default outline keeps a high-contrast focus indicator
    expect(primitivesCss).toMatch(/\.ui-search-bar:focus-within\s*\{[^}]*outline:/);
    expect(notesCss).toMatch(/\.notes-title-input:focus-visible,\s*\.notes-tag-input:focus-visible\s*\{[^}]*outline:/);
    expect(notesCss).toMatch(/\.notes-textarea:focus-visible\s*\{[^}]*outline:/);
    expect(codexCss).toMatch(/\.codex-list-row:focus-visible\s*\{[^}]*outline:\s*2px solid var\(--accent-cyan\)/);
    expect(mapControlsCss).toMatch(/\.map-inline-edge-input:focus-visible\s*\{[^}]*outline:/);
    expect(mdEditorCss).toMatch(/\.md-editor-textarea:focus-visible\s*\{[^}]*outline:/);

    expect(turnsCss).toMatch(
      /\.turn-card--cv-auto\s*\{[^}]*content-visibility:\s*auto;[^}]*contain-intrinsic-size:/
    );

    expect(modelDeckCss).not.toMatch(
      /\.model-deck-card\s*\{[^}]*container-type:/
    );
    expect(modelDeckCss).not.toMatch(
      /\.model-card-body\s*\{[^}]*container-type:/
    );
    expect(modelDeckCss).toMatch(
      /\.model-card-flyout-body\s*\{[^}]*container-type:\s*inline-size;/
    );

    // FR-11 / Trap 10: Landmarks, skip link, and UA h1 reset rules
    expect(appAuthenticatedWorkspaceSource).toContain('className="skip-link"');
    expect(appAuthenticatedWorkspaceSource).toContain('href="#main-content"');
    expect(homeScreenSource).toContain('id="main-content"');
    expect(chatStageSource).toContain('id="main-content"');
    expect(authScreenSource).toContain("<h1");
    expect(initialSetupScreenSource).toContain("<h1");
    expect(homeScreenSource).toContain("<h1");
    expect(chatStageHeaderSource).toContain("<h1");
    expect(modalsCss).toMatch(/\.modal-header-title\s*\{[^}]*margin:\s*0;/);
    expect(homeCss).toMatch(/\.home-title\s*\{[^}]*margin:\s*0;/);
    expect(responsiveShellCss).toMatch(/\.stage-campaign-title\s*\{[^}]*margin:\s*0;/);
  });

  it("pairs every vh height/max-height declaration with dvh or --app-viewport-height", async () => {
    const fs = await getNodeFs();
    const stylesDir = new URL("../../styles/", import.meta.url);
    const files = fs.readdirSync(stylesDir).filter((name) => name.endsWith(".css")).sort();
    const unpaired: string[] = [];

    for (const file of files) {
      const lines = fs.readFileSync(new URL(`../../styles/${file}`, import.meta.url), "utf8").split("\n");
      for (let i = 0; i < lines.length; i += 1) {
        if (/\b\d+(?:\.\d+)?vh\b/.test(lines[i])) {
          const next = lines[i + 1] ?? "";
          const paired =
            lines[i].includes("dvh") ||
            lines[i].includes("--app-viewport-height") ||
            next.includes("dvh") ||
            next.includes("--app-viewport-height");
          if (!paired) unpaired.push(`${file}:${i + 1}: ${lines[i].trim()}`);
        }
      }
    }

    expect(unpaired).toEqual([]);
  });

  it("keeps eager <img> elements free of loading=\"lazy\" while decoding=\"async\"", () => {
    for (const src of [themePaneBackdropSource, imageLightboxModalSource, liveStreamingTurnCardSource]) {
      expect(src).toContain('decoding="async"');
      expect(src).not.toContain('loading="lazy"');
    }
  });
});
