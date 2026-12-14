import { describe, expect, it } from "vitest";
import { shouldEnterSubmitComposer } from "../../components/chat/chatHelpers";
import { shouldDeferTurnCardRendering } from "../../components/chat/stage/chatStageHelpers";
import { classifyFetchError } from "../../local/remoteProviderDriver";
import { formatDocumentTitle } from "../documentTitle";
import { isImeComposing } from "../keyboard";

const FS_SPEC = "node:fs";

async function readStylePartial(filename: string): Promise<string> {
  const fs = (await import(/* @vite-ignore */ FS_SPEC)) as {
    readFileSync: (path: URL, encoding: string) => string;
  };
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
    }
  });
});

describe("classifyFetchError", () => {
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
});

describe("modern web CSS contracts", () => {
  it("enforces scrollbar standard-first order, contrast tokens, forced-colors, content-visibility, and safe @container scope", async () => {
    const tokensCss = await readStylePartial("00-tokens.css");
    const baseCss = await readStylePartial("01-base-and-shell.css");
    const turnsCss = await readStylePartial("04a-chat-stage-and-turns.css");
    const modelDeckCss = await readStylePartial("09e-model-deck-and-pickers.css");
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
  });
});
