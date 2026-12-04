import { describe, expect, it } from "vitest";
import {
  applyInlineMarkdownFormat,
  computeProseStats,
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

    expect(applyInlineMarkdownFormat("hello **world**", 8, 13, "**")).toEqual({
      value: "hello world",
      selectionStart: 6,
      selectionEnd: 11,
    });

    expect(applyInlineMarkdownFormat("hello world", 6, 11, "~~")).toEqual({
      value: "hello ~~world~~",
      selectionStart: 8,
      selectionEnd: 13,
    });

    // Empty selection inserts placeholder inside markers
    expect(applyInlineMarkdownFormat("start ", 6, 6, "*", "italic")).toEqual({
      value: "start *italic*",
      selectionStart: 7,
      selectionEnd: 13,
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

    const quoted = toggleLineMarkdownPrefix("Line one\n\nLine two", 0, 18, "blockquote");
    expect(quoted.value).toBe("> Line one\n\n> Line two");
    expect(
      toggleLineMarkdownPrefix(quoted.value, 0, quoted.value.length, "blockquote").value
    ).toBe("Line one\n\nLine two");

    const bullets = toggleLineMarkdownPrefix("First\nSecond", 0, 12, "bullet");
    expect(bullets.value).toBe("- First\n- Second");
    expect(
      toggleLineMarkdownPrefix(bullets.value, 0, bullets.value.length, "bullet").value
    ).toBe("First\nSecond");

    const numbered = toggleLineMarkdownPrefix("Alpha\nBeta", 0, 10, "numbered");
    expect(numbered.value).toBe("1. Alpha\n2. Beta");
    expect(
      toggleLineMarkdownPrefix(numbered.value, 0, numbered.value.length, "numbered").value
    ).toBe("Alpha\nBeta");
  });

  it("inserts * * * scene breaks with clean paragraph spacing", () => {
    expect(insertSceneBreak("", 0, 0)).toEqual({
      value: "* * *\n\n",
      selectionStart: 7,
      selectionEnd: 7,
    });

    expect(insertSceneBreak("Para one.\n\nPara two.", 9, 11)).toEqual({
      value: "Para one.\n\n* * *\n\nPara two.",
      selectionStart: 18,
      selectionEnd: 18,
    });
  });

  it("computes word count and reading time while ignoring formatting and scene breaks", () => {
    expect(computeProseStats("")).toEqual({ wordCount: 0, readingMinutes: 0 });
    expect(computeProseStats("* * *\n\n---\n")).toEqual({
      wordCount: 0,
      readingMinutes: 0,
    });
    expect(
      computeProseStats("### Dockside\n\n> *Rain* fell **hard**.\n\n* * *\n\n1. Run")
    ).toEqual({
      wordCount: 5,
      readingMinutes: 1,
    });

    const longText = Array.from({ length: 401 }, () => "word").join(" ");
    expect(computeProseStats(longText)).toEqual({
      wordCount: 401,
      readingMinutes: 3,
    });
  });

  it("clamps split mode on narrow viewports and stays SSR-safe for localStorage", () => {
    expect(resolveEffectiveEditorMode("split", false)).toBe("split");
    expect(resolveEffectiveEditorMode("split", true)).toBe("write");
    expect(resolveEffectiveEditorMode("preview", true)).toBe("preview");
    expect(loadStoredMarkdownEditorMode()).toBe("split");
    expect(() => saveStoredMarkdownEditorMode("preview")).not.toThrow();
  });
});
