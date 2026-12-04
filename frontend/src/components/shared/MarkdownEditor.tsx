import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Bold,
  Columns2,
  Eye,
  Heading3,
  Italic,
  List,
  ListOrdered,
  Minus,
  PenLine,
  Quote,
  Strikethrough,
} from "lucide-react";
import {
  applyInlineMarkdownFormat,
  CHAPTER_EDITOR_MODE_STORAGE_KEY,
  computeProseStats,
  insertSceneBreak,
  loadStoredMarkdownEditorMode,
  MARKDOWN_EDITOR_NARROW_MAX_WIDTH,
  type InlineMarkdownMarker,
  type LineMarkdownPrefixKind,
  type MarkdownEditorMode,
  resolveEffectiveEditorMode,
  saveStoredMarkdownEditorMode,
  type TextSelectionEdit,
  toggleLineMarkdownPrefix,
} from "../../utils/markdownEditor";

export interface MarkdownEditorProps {
  value: string;
  onChange: (nextValue: string) => void;
  renderPreview: (markdown: string) => React.ReactNode;
  disabled?: boolean;
  placeholder?: string;
  ariaLabel?: string;
  storageKey?: string;
  /** Optional initial mode override (helpful in SSR tests). */
  initialMode?: MarkdownEditorMode;
  isDirty?: boolean;
  savedJustNow?: boolean;
  onSaveShortcut?: () => void;
}

export const MarkdownEditor: React.FC<MarkdownEditorProps> = ({
  value,
  onChange,
  renderPreview,
  disabled = false,
  placeholder = "Write your chapter in Markdown...",
  ariaLabel = "Chapter Markdown Editor",
  storageKey = CHAPTER_EDITOR_MODE_STORAGE_KEY,
  initialMode,
  isDirty = false,
  savedJustNow = false,
  onSaveShortcut,
}) => {
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const previewRef = useRef<HTMLDivElement | null>(null);

  const [isNarrowViewport, setIsNarrowViewport] = useState<boolean>(() =>
    typeof window !== "undefined"
      ? window.innerWidth <= MARKDOWN_EDITOR_NARROW_MAX_WIDTH
      : false
  );
  const [preferredMode, setPreferredMode] = useState<MarkdownEditorMode>(
    () => initialMode ?? loadStoredMarkdownEditorMode(storageKey)
  );

  useEffect(() => {
    if (typeof window === "undefined") return;
    const query = `(max-width: ${MARKDOWN_EDITOR_NARROW_MAX_WIDTH}px)`;
    if (typeof window.matchMedia === "function") {
      const mql = window.matchMedia(query);
      setIsNarrowViewport(mql.matches);
      const onChangeMql = (evt: MediaQueryListEvent) =>
        setIsNarrowViewport(evt.matches);
      mql.addEventListener("change", onChangeMql);
      return () => mql.removeEventListener("change", onChangeMql);
    }
    const onResize = () =>
      setIsNarrowViewport(window.innerWidth <= MARKDOWN_EDITOR_NARROW_MAX_WIDTH);
    onResize();
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  const effectiveMode = resolveEffectiveEditorMode(
    preferredMode,
    isNarrowViewport
  );
  const stats = useMemo(() => computeProseStats(value), [value]);

  const handleSelectMode = (nextMode: MarkdownEditorMode) => {
    setPreferredMode(nextMode);
    saveStoredMarkdownEditorMode(nextMode, storageKey);
  };

  const applyTransform = useCallback(
    (
      transform: (
        current: string,
        selectionStart: number,
        selectionEnd: number
      ) => TextSelectionEdit
    ) => {
      if (disabled) return;
      const el = textareaRef.current;
      const start = el?.selectionStart ?? value.length;
      const end = el?.selectionEnd ?? value.length;
      const prevScrollTop = el?.scrollTop ?? 0;
      const next = transform(value, start, end);
      onChange(next.value);
      if (typeof window !== "undefined" && el) {
        window.requestAnimationFrame(() => {
          const currentEl = textareaRef.current;
          if (!currentEl) return;
          currentEl.focus();
          currentEl.setSelectionRange(next.selectionStart, next.selectionEnd);
          currentEl.scrollTop = prevScrollTop;
        });
      }
    },
    [disabled, onChange, value]
  );

  const handleInline = useCallback(
    (marker: InlineMarkdownMarker, fallbackPlaceholder: string) => {
      applyTransform((curr, s, e) =>
        applyInlineMarkdownFormat(curr, s, e, marker, fallbackPlaceholder)
      );
    },
    [applyTransform]
  );

  const handleLinePrefix = useCallback(
    (kind: LineMarkdownPrefixKind) => {
      applyTransform((curr, s, e) => toggleLineMarkdownPrefix(curr, s, e, kind));
    },
    [applyTransform]
  );

  const handleSceneBreak = useCallback(() => {
    applyTransform((curr, s, e) => insertSceneBreak(curr, s, e));
  }, [applyTransform]);

  const handleTextareaKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (disabled || !(e.ctrlKey || e.metaKey) || e.altKey) return;
    const key = e.key.toLowerCase();
    if (key === "b") {
      e.preventDefault();
      handleInline("**", "bold text");
    } else if (key === "i") {
      e.preventDefault();
      handleInline("*", "italic text");
    } else if (key === "s") {
      e.preventDefault();
      onSaveShortcut?.();
    }
  };

  const handleWriteScroll = () => {
    if (effectiveMode !== "split") return;
    const src = textareaRef.current;
    const dst = previewRef.current;
    if (!src || !dst) return;
    const maxSrc = src.scrollHeight - src.clientHeight;
    if (maxSrc <= 0) return;
    const maxDst = dst.scrollHeight - dst.clientHeight;
    if (maxDst <= 0) return;
    dst.scrollTop = (src.scrollTop / maxSrc) * maxDst;
  };

  const preventFocusSteal = (e: React.MouseEvent<HTMLButtonElement>) => {
    e.preventDefault();
  };

  const toolsDisabled = disabled || effectiveMode === "preview";

  return (
    <div className="md-editor">
      <div className="md-editor-toolbar" role="toolbar" aria-label="Markdown formatting">
        <div className="md-editor-toolbar-group">
          <button
            type="button"
            className="md-editor-tool-btn"
            onMouseDown={preventFocusSteal}
            onClick={() => handleInline("**", "bold text")}
            disabled={toolsDisabled}
            title="Bold (Ctrl/Cmd+B)"
            aria-label="Bold"
          >
            <Bold size={14} />
          </button>
          <button
            type="button"
            className="md-editor-tool-btn"
            onMouseDown={preventFocusSteal}
            onClick={() => handleInline("*", "italic text")}
            disabled={toolsDisabled}
            title="Italic (Ctrl/Cmd+I)"
            aria-label="Italic"
          >
            <Italic size={14} />
          </button>
          <button
            type="button"
            className="md-editor-tool-btn"
            onMouseDown={preventFocusSteal}
            onClick={() => handleInline("~~", "strikethrough")}
            disabled={toolsDisabled}
            title="Strikethrough"
            aria-label="Strikethrough"
          >
            <Strikethrough size={14} />
          </button>
          <span className="md-editor-toolbar-sep" aria-hidden="true" />
          <button
            type="button"
            className="md-editor-tool-btn"
            onMouseDown={preventFocusSteal}
            onClick={() => handleLinePrefix("heading")}
            disabled={toolsDisabled}
            title="Scene Heading (cycles ### / ####)"
            aria-label="Scene Heading"
          >
            <Heading3 size={14} />
          </button>
          <button
            type="button"
            className="md-editor-tool-btn"
            onMouseDown={preventFocusSteal}
            onClick={() => handleLinePrefix("blockquote")}
            disabled={toolsDisabled}
            title="Blockquote / Epigraph"
            aria-label="Blockquote"
          >
            <Quote size={14} />
          </button>
          <button
            type="button"
            className="md-editor-tool-btn"
            onMouseDown={preventFocusSteal}
            onClick={() => handleLinePrefix("bullet")}
            disabled={toolsDisabled}
            title="Bullet List"
            aria-label="Bullet List"
          >
            <List size={14} />
          </button>
          <button
            type="button"
            className="md-editor-tool-btn"
            onMouseDown={preventFocusSteal}
            onClick={() => handleLinePrefix("numbered")}
            disabled={toolsDisabled}
            title="Numbered List"
            aria-label="Numbered List"
          >
            <ListOrdered size={14} />
          </button>
          <span className="md-editor-toolbar-sep" aria-hidden="true" />
          <button
            type="button"
            className="md-editor-tool-btn md-editor-tool-btn--labeled"
            onMouseDown={preventFocusSteal}
            onClick={handleSceneBreak}
            disabled={toolsDisabled}
            title="Insert Scene Break (* * *)"
            aria-label="Insert Scene Break"
          >
            <Minus size={14} />
            <span>Scene Break</span>
          </button>
        </div>

        <div className="md-editor-mode-group" role="group" aria-label="Editor view mode">
          <button
            type="button"
            className={`md-editor-mode-btn ${effectiveMode === "write" ? "active" : ""}`}
            onClick={() => handleSelectMode("write")}
            aria-pressed={effectiveMode === "write"}
          >
            <PenLine size={12} />
            <span>Write</span>
          </button>
          <button
            type="button"
            className={`md-editor-mode-btn ${effectiveMode === "preview" ? "active" : ""}`}
            onClick={() => handleSelectMode("preview")}
            aria-pressed={effectiveMode === "preview"}
          >
            <Eye size={12} />
            <span>Preview</span>
          </button>
          {!isNarrowViewport && (
            <button
              type="button"
              className={`md-editor-mode-btn ${effectiveMode === "split" ? "active" : ""}`}
              onClick={() => handleSelectMode("split")}
              aria-pressed={effectiveMode === "split"}
            >
              <Columns2 size={12} />
              <span>Split</span>
            </button>
          )}
        </div>
      </div>

      <div
        className={`md-editor-body ${
          effectiveMode === "split" ? "md-editor-body--split" : ""
        }`}
      >
        {(effectiveMode === "write" || effectiveMode === "split") && (
          <textarea
            ref={textareaRef}
            className="field-textarea md-editor-textarea"
            aria-label={ariaLabel}
            value={value}
            onChange={(e) => onChange(e.target.value)}
            onKeyDown={handleTextareaKeyDown}
            onScroll={handleWriteScroll}
            placeholder={placeholder}
            disabled={disabled}
          />
        )}
        {(effectiveMode === "preview" || effectiveMode === "split") && (
          <div ref={previewRef} className="md-editor-preview">
            {value.trim() ? (
              renderPreview(value)
            ) : (
              <div className="md-editor-preview-empty">
                Nothing written yet — switch to Write or type in Split mode to preview Markdown.
              </div>
            )}
          </div>
        )}
      </div>

      <div className="md-editor-statusbar">
        <span>
          {stats.wordCount.toLocaleString()}{" "}
          {stats.wordCount === 1 ? "word" : "words"}
          {stats.readingMinutes > 0 ? ` · ${stats.readingMinutes} min read` : ""}
        </span>
        <span
          className={
            savedJustNow && !isDirty
              ? "md-editor-status--saved"
              : isDirty
                ? "md-editor-status--dirty"
                : "md-editor-status--idle"
          }
        >
          {savedJustNow && !isDirty
            ? "Saved"
            : isDirty
              ? "Unsaved changes (Ctrl/Cmd+S to save)"
              : "Markdown"}
        </span>
      </div>
    </div>
  );
};
