import { describe, expect, it, vi } from "vitest";
import {
  applyInlineMarkdownFormat,
  CHAPTER_EDITOR_MODE_STORAGE_KEY,
  computeProseStats,
  evaluateChapterLeaveGuard,
  insertSceneBreak,
  loadStoredMarkdownEditorMode,
  resolveEffectiveEditorMode,
  saveStoredMarkdownEditorMode,
  toggleLineMarkdownPrefix,
} from "../markdownEditor";

describe("markdownEditor pure utilities", () => {
  it("wraps and unwraps bold, italic, and strikethrough without corrupting **bold** / ***bold italic***", () => {
    expect(applyInlineMarkdownFormat("hello world", 6, 11, "**")).toEqual({
      value: "hello **world**",
      selectionStart: 8,
      selectionEnd: 13,
    });

    // Handles reversed selection (start > end)
    expect(applyInlineMarkdownFormat("hello world", 11, 6, "**")).toEqual({
      value: "hello **world**",
      selectionStart: 8,
      selectionEnd: 13,
    });

    expect(applyInlineMarkdownFormat("hello **world**", 8, 13, "**")).toEqual({
      value: "hello world",
      selectionStart: 6,
      selectionEnd: 11,
    });

    // Multi-span bold selection must not strip outer ** across separate spans
    expect(applyInlineMarkdownFormat("**a** **b**", 2, 9, "**")).toEqual({
      value: "****a** **b****",
      selectionStart: 4,
      selectionEnd: 11,
    });

    expect(applyInlineMarkdownFormat("hello world", 6, 11, "~~")).toEqual({
      value: "hello ~~world~~",
      selectionStart: 8,
      selectionEnd: 13,
    });
    expect(applyInlineMarkdownFormat("hello ~~world~~", 8, 13, "~~")).toEqual({
      value: "hello world",
      selectionStart: 6,
      selectionEnd: 11,
    });

    // Empty selection inserts placeholder inside markers for all inline styles
    expect(applyInlineMarkdownFormat("start ", 6, 6, "*", "italic")).toEqual({
      value: "start *italic*",
      selectionStart: 7,
      selectionEnd: 13,
    });
    expect(applyInlineMarkdownFormat("", 0, 0, "**", "bold")).toEqual({
      value: "**bold**",
      selectionStart: 2,
      selectionEnd: 6,
    });
    expect(applyInlineMarkdownFormat("", 0, 0, "~~", "strike")).toEqual({
      value: "~~strike~~",
      selectionStart: 2,
      selectionEnd: 8,
    });

    // Toggling italic inside **bold** wraps into ***bold*** and unwraps cleanly back to **bold**
    const boldItalic = applyInlineMarkdownFormat("**bold**", 2, 6, "*");
    expect(boldItalic).toEqual({
      value: "***bold***",
      selectionStart: 3,
      selectionEnd: 7,
    });
    expect(
      applyInlineMarkdownFormat(
        boldItalic.value,
        boldItalic.selectionStart,
        boldItalic.selectionEnd,
        "*"
      )
    ).toEqual({
      value: "**bold**",
      selectionStart: 2,
      selectionEnd: 6,
    });

    // Selecting **bold** itself with italic wraps into ***bold***; selecting ***bold*** unwraps one *
    expect(applyInlineMarkdownFormat("**bold**", 0, 8, "*")).toEqual({
      value: "***bold***",
      selectionStart: 1,
      selectionEnd: 9,
    });
    expect(applyInlineMarkdownFormat("***bold***", 0, 10, "*")).toEqual({
      value: "**bold**",
      selectionStart: 0,
      selectionEnd: 8,
    });
  });

  it("cycles scene headings (### / #### / plain) and toggles blockquotes, bullets, and numbered lists", () => {
    const h3 = toggleLineMarkdownPrefix("The Dockyard", 0, 5, "heading");
    expect(h3.value).toBe("### The Dockyard");

    const h4 = toggleLineMarkdownPrefix(h3.value, 4, 8, "heading");
    expect(h4.value).toBe("#### The Dockyard");

    const plain = toggleLineMarkdownPrefix(h4.value, 0, h4.value.length, "heading");
    expect(plain.value).toBe("The Dockyard");

    // Existing # or ## gets normalized to ### so export hierarchy (# Campaign / ## Chapter) stays intact
    expect(toggleLineMarkdownPrefix("# Top Heading", 2, 5, "heading").value).toBe(
      "### Top Heading"
    );
    expect(toggleLineMarkdownPrefix("## Sub Heading", 0, 14, "heading").value).toBe(
      "### Sub Heading"
    );

    const quoted = toggleLineMarkdownPrefix("Line one\n\nLine two", 0, 18, "blockquote");
    expect(quoted.value).toBe("> Line one\n\n> Line two");
    expect(
      toggleLineMarkdownPrefix(quoted.value, 0, quoted.value.length, "blockquote").value
    ).toBe("Line one\n\nLine two");

    const bullets = toggleLineMarkdownPrefix("First\nSecond", 0, 12, "bullet");
    expect(bullets.value).toBe("- First\n- Second");
    // Switching directly between bullet and numbered replaces prefixes cleanly
    const numberedFromBullet = toggleLineMarkdownPrefix(
      bullets.value,
      0,
      bullets.value.length,
      "numbered"
    );
    expect(numberedFromBullet.value).toBe("1. First\n2. Second");
    expect(
      toggleLineMarkdownPrefix(
        numberedFromBullet.value,
        0,
        numberedFromBullet.value.length,
        "bullet"
      ).value
    ).toBe("- First\n- Second");
    expect(
      toggleLineMarkdownPrefix(
        numberedFromBullet.value,
        0,
        numberedFromBullet.value.length,
        "numbered"
      ).value
    ).toBe("First\nSecond");
  });

  it("inserts * * * scene breaks with clean paragraph spacing", () => {
    expect(insertSceneBreak("", 0, 0)).toEqual({
      value: "* * *\n\n",
      selectionStart: 7,
      selectionEnd: 7,
    });

    expect(insertSceneBreak("Para one.\nPara two.", 9, 9)).toEqual({
      value: "Para one.\n\n* * *\n\nPara two.",
      selectionStart: 17,
      selectionEnd: 17,
    });

    expect(insertSceneBreak("Para one.\n\nPara two.", 9, 11)).toEqual({
      value: "Para one.\n\n* * *\n\nPara two.",
      selectionStart: 18,
      selectionEnd: 18,
    });
  });

  it("computes word count and reading time while ignoring formatting, dividers, and hitting exact 200-wpm boundaries", () => {
    expect(computeProseStats("")).toEqual({ wordCount: 0, readingMinutes: 0 });
    expect(computeProseStats("* * *\n\n---\n\n___\n")).toEqual({
      wordCount: 0,
      readingMinutes: 0,
    });
    expect(
      computeProseStats("### Dockside\n\n> *Rain* fell **hard**.\n\n* * *\n\n1. Run")
    ).toEqual({
      wordCount: 5,
      readingMinutes: 1,
    });

    const words200 = Array.from({ length: 200 }, () => "word").join(" ");
    expect(computeProseStats(words200)).toEqual({
      wordCount: 200,
      readingMinutes: 1,
    });

    const words201 = Array.from({ length: 201 }, () => "word").join(" ");
    expect(computeProseStats(words201)).toEqual({
      wordCount: 201,
      readingMinutes: 2,
    });
  });

  it("clamps split mode on narrow viewports and handles valid, invalid, and throwing localStorage", () => {
    expect(resolveEffectiveEditorMode("split", false)).toBe("split");
    expect(resolveEffectiveEditorMode("split", true)).toBe("write");
    expect(resolveEffectiveEditorMode("preview", true)).toBe("preview");
    expect(loadStoredMarkdownEditorMode()).toBe("split");

    const store = new Map<string, string>();
    const prevWindow = globalThis.window;
    try {
      (globalThis as { window?: unknown }).window = {
        localStorage: {
          getItem: (k: string) => store.get(k) ?? null,
          setItem: (k: string, v: string) => {
            store.set(k, v);
          },
        },
      };
      saveStoredMarkdownEditorMode("preview");
      expect(store.get(CHAPTER_EDITOR_MODE_STORAGE_KEY)).toBe("preview");
      expect(loadStoredMarkdownEditorMode()).toBe("preview");

      store.set(CHAPTER_EDITOR_MODE_STORAGE_KEY, "invalid-mode");
      expect(loadStoredMarkdownEditorMode()).toBe("split");

      (globalThis as { window?: unknown }).window = {
        localStorage: {
          getItem: () => {
            throw new Error("SecurityError");
          },
          setItem: () => {
            throw new Error("QuotaExceededError");
          },
        },
      };
      expect(loadStoredMarkdownEditorMode()).toBe("split");
      expect(() => saveStoredMarkdownEditorMode("write")).not.toThrow();
    } finally {
      (globalThis as { window?: unknown }).window = prevWindow;
    }
  });

  it("evaluates leave guard without double-invoking onProceed on StoryModal exits and defers when dirty", () => {
    const onProceed = vi.fn();
    const onDeferExit = vi.fn();
    const onCleanExitEdit = vi.fn();

    // Clean exit via leaveGuardRef (invokeOnClean=false): clears edit state, caller invokes onProceed once
    const blockedCleanBridge = evaluateChapterLeaveGuard({
      isEditing: true,
      isDirty: false,
      onProceed,
      onDeferExit,
      onCleanExitEdit,
      invokeOnClean: false,
    });
    expect(blockedCleanBridge).toBe(false);
    expect(onCleanExitEdit).toHaveBeenCalledTimes(1);
    expect(onProceed).not.toHaveBeenCalled();
    expect(onDeferExit).not.toHaveBeenCalled();

    // Clean exit via direct requestGuardedAction (invokeOnClean=true): invokes onProceed once
    const blockedCleanDirect = evaluateChapterLeaveGuard({
      isEditing: true,
      isDirty: false,
      onProceed,
      onDeferExit,
      onCleanExitEdit,
      invokeOnClean: true,
    });
    expect(blockedCleanDirect).toBe(false);
    expect(onCleanExitEdit).toHaveBeenCalledTimes(2);
    expect(onProceed).toHaveBeenCalledTimes(1);

    // Dirty exit: blocks and defers onProceed without exiting edit mode
    const blockedDirty = evaluateChapterLeaveGuard({
      isEditing: true,
      isDirty: true,
      onProceed,
      onDeferExit,
      onCleanExitEdit,
      invokeOnClean: false,
    });
    expect(blockedDirty).toBe(true);
    expect(onDeferExit).toHaveBeenCalledTimes(1);
    expect(onDeferExit).toHaveBeenCalledWith(onProceed);
    expect(onProceed).toHaveBeenCalledTimes(1);
  });
});
