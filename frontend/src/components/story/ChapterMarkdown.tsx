import React, { useMemo } from "react";
import Markdown, { type Components } from "react-markdown";
import remarkBreaks from "remark-breaks";
import remarkGfm from "remark-gfm";
import { normalizeGmMarkdownInput } from "../../utils/gmMarkdown";

const REMARK_PLUGINS = [remarkGfm, remarkBreaks];
const BLOCK_ALL_URLS = () => "";

const CHAPTER_MARKDOWN_COMPONENTS: Components = {
  a: ({ children }) => <>{children}</>,
  img: ({ alt }) => (
    <span className="chapter-md-img-fallback">
      {alt ? `[Image: ${alt}]` : "[Image]"}
    </span>
  ),
  hr: () => <hr className="chapter-md-scene-break" aria-hidden="true" />,
  table: ({ children }) => (
    <div className="chapter-md-table-wrap">
      <table className="chapter-md-table">{children}</table>
    </div>
  ),
  input: ({ type, checked }) =>
    type === "checkbox" ? (
      <input type="checkbox" checked={Boolean(checked)} disabled readOnly />
    ) : null,
};

export interface ChapterMarkdownProps {
  /** Raw Markdown prose for the chapter (persisted or streaming). */
  content: string;
  /** Book-measure reader layout or full-width split preview layout. */
  variant?: "reader" | "preview";
}

/**
 * Security-hardened, streaming-friendly Markdown renderer for campaign chapters.
 * Matches GmMarkdown's safety invariants (no raw HTML passthrough, blocked URLs/images,
 * read-only checkboxes) with literary book typography.
 */
export const ChapterMarkdown: React.FC<ChapterMarkdownProps> = React.memo(
  ({ content, variant = "reader" }) => {
    const normalized = useMemo(() => normalizeGmMarkdownInput(content), [content]);

    return (
      <div
        className={`chapter-markdown ${
          variant === "reader"
            ? "chapter-markdown--reader"
            : "chapter-markdown--preview"
        }`}
      >
        <Markdown
          remarkPlugins={REMARK_PLUGINS}
          components={CHAPTER_MARKDOWN_COMPONENTS}
          urlTransform={BLOCK_ALL_URLS}
        >
          {normalized}
        </Markdown>
      </div>
    );
  }
);

ChapterMarkdown.displayName = "ChapterMarkdown";
