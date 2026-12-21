"""Pure deterministic prose hygiene and linear literal search/replace engine."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.schemas.prose_edit import ProseReplaceDiffSnippet

_SNIPPET_CONTEXT_CHARS = 40
_MAX_SNIPPETS_PER_TURN = 3
_PUNCT_NO_SPACE_BEFORE = frozenset(",.;:!?")


@dataclass(frozen=True)
class LiteralReplaceResult:
    """Result of applying a linear literal replacement to a single turn's prose."""

    match_count: int
    proposed_prose: str
    snippets: list[ProseReplaceDiffSnippet] = field(default_factory=list)
    would_become_empty: bool = False


def normalize_manual_prose(text: str) -> str:
    """Normalize line endings, strip non-printable control chars (keeping \\n/\\t), and trim."""
    if not text:
        return ""
    unified = text.replace("\r\n", "\n").replace("\r", "\n")
    cleaned_chars: list[str] = []
    for ch in unified:
        if ch in ("\n", "\t"):
            cleaned_chars.append(ch)
            continue
        code = ord(ch)
        if code < 32 or code == 127:
            continue
        cleaned_chars.append(ch)
    return "".join(cleaned_chars).strip()


def _is_word_char(ch: str) -> bool:
    return ch.isalnum() or ch == "'"


def _build_casefold_with_orig_map(text: str) -> tuple[str, list[int]]:
    """Lowercase text per character while retaining exact original string indices."""
    folded_parts: list[str] = []
    orig_map: list[int] = []
    for idx, ch in enumerate(text):
        lowered = ch.lower()
        folded_parts.append(lowered)
        orig_map.extend([idx] * len(lowered))
    return "".join(folded_parts), orig_map


def _capitalize_first_alpha(text: str) -> str:
    for idx, ch in enumerate(text):
        if ch.isalpha():
            return text[:idx] + ch.upper() + text[idx + 1 :]
    return text


def _apply_preserve_case(matched: str, replacement: str) -> str:
    if not replacement:
        return ""
    alpha_chars = [ch for ch in matched if ch.isalpha()]
    if not alpha_chars:
        return replacement

    # ALL CAPS (requires at least one alpha char; single uppercase letter treats as capitalized start
    # only if replacement is multi-letter lowercase, else uppercases)
    if all(ch.isupper() for ch in alpha_chars) and (len(alpha_chars) > 1 or len(replacement) == 1):
        return replacement.upper()

    # Title Case across >= 2 alphabetic words
    words = matched.split()
    alpha_words = [w for w in words if any(ch.isalpha() for ch in w)]
    if len(alpha_words) >= 2 and all(
        next((c for c in w if c.isalpha()), "").isupper() for w in alpha_words
    ):
        parts: list[str] = []
        cur: list[str] = []
        in_space = False
        for ch in replacement:
            ch_space = ch.isspace()
            if ch_space != in_space and cur:
                chunk = "".join(cur)
                parts.append(chunk if in_space else _capitalize_first_alpha(chunk))
                cur = []
            in_space = ch_space
            cur.append(ch)
        if cur:
            chunk = "".join(cur)
            parts.append(chunk if in_space else _capitalize_first_alpha(chunk))
        return "".join(parts)

    first_alpha = alpha_chars[0]
    if first_alpha.isupper():
        return _capitalize_first_alpha(replacement)
    return replacement


def _tidy_deleted_line(line: str) -> str:
    """Collapse horizontal double spaces and stray space before punctuation on one modified line."""
    out: list[str] = []
    prev_space = False
    for ch in line:
        is_h_space = ch == " " or ch == "\t"
        if is_h_space:
            if not prev_space:
                out.append(" ")
            prev_space = True
            continue
        if ch in _PUNCT_NO_SPACE_BEFORE and out and out[-1] == " ":
            out.pop()
        out.append(ch)
        prev_space = False
    return "".join(out).strip(" \t")


def _cleanup_modified_lines(text: str, modified_line_indices: set[int]) -> str:
    if not modified_line_indices:
        return text
    lines = text.split("\n")
    for idx in modified_line_indices:
        if 0 <= idx < len(lines):
            lines[idx] = _tidy_deleted_line(lines[idx])
    return "\n".join(lines)


def _find_literal_spans(
    text: str,
    search_text: str,
    *,
    whole_word: bool,
    case_sensitive: bool,
) -> list[tuple[int, int]]:
    if not text or not search_text:
        return []
    if case_sensitive:
        haystack = text
        needle = search_text
        orig_map: list[int] | None = None
    else:
        haystack, orig_map = _build_casefold_with_orig_map(text)
        needle = search_text.lower()

    if not needle:
        return []

    spans: list[tuple[int, int]] = []
    cursor = 0
    needle_len = len(needle)
    text_len = len(text)
    while cursor <= len(haystack) - needle_len:
        found = haystack.find(needle, cursor)
        if found < 0:
            break
        f_end = found + needle_len
        if orig_map is not None:
            orig_start = orig_map[found]
            orig_end = orig_map[f_end - 1] + 1
        else:
            orig_start = found
            orig_end = f_end

        if whole_word:
            before_ok = orig_start == 0 or not _is_word_char(text[orig_start - 1])
            after_ok = orig_end >= text_len or not _is_word_char(text[orig_end])
            if not (before_ok and after_ok):
                cursor = found + 1
                continue

        spans.append((orig_start, orig_end))
        cursor = f_end
    return spans


def apply_literal_replace(
    text: str,
    search_text: str,
    replace_text: str,
    *,
    whole_word: bool = False,
    case_sensitive: bool = False,
    preserve_case: bool = True,
) -> LiteralReplaceResult:
    """Apply a linear literal search/replace with optional whole-word and case preservation."""
    spans = _find_literal_spans(
        text,
        search_text,
        whole_word=whole_word,
        case_sensitive=case_sensitive,
    )
    if not spans:
        return LiteralReplaceResult(
            match_count=0,
            proposed_prose=text,
            snippets=[],
            would_become_empty=not normalize_manual_prose(text),
        )

    out_parts: list[str] = []
    snippets: list[ProseReplaceDiffSnippet] = []
    last_end = 0
    modified_line_indices: set[int] = set()
    running_line = 0
    use_preserve = preserve_case and not case_sensitive and replace_text != ""

    for orig_start, orig_end in spans:
        unchanged = text[last_end:orig_start]
        out_parts.append(unchanged)
        running_line += unchanged.count("\n")

        matched = text[orig_start:orig_end]
        replacement = (
            _apply_preserve_case(matched, replace_text) if use_preserve else replace_text
        )
        out_parts.append(replacement)

        if replace_text == "":
            span_lines = matched.count("\n")
            for offset in range(span_lines + 1):
                modified_line_indices.add(running_line + offset)
        running_line += matched.count("\n")

        if len(snippets) < _MAX_SNIPPETS_PER_TURN:
            p_start = max(0, orig_start - _SNIPPET_CONTEXT_CHARS)
            s_end = min(len(text), orig_end + _SNIPPET_CONTEXT_CHARS)
            prefix = text[p_start:orig_start].replace("\n", " ")
            suffix = text[orig_end:s_end].replace("\n", " ")
            if p_start > 0:
                prefix = "…" + prefix
            if s_end < len(text):
                suffix = suffix + "…"
            snippets.append(
                ProseReplaceDiffSnippet(
                    before_prefix=prefix,
                    before_match=matched,
                    before_suffix=suffix,
                    after_match=replacement,
                )
            )

        last_end = orig_end

    out_parts.append(text[last_end:])
    raw_proposed = "".join(out_parts)
    if replace_text == "":
        raw_proposed = _cleanup_modified_lines(raw_proposed, modified_line_indices)

    normalized_proposed = normalize_manual_prose(raw_proposed)
    return LiteralReplaceResult(
        match_count=len(spans),
        proposed_prose=normalized_proposed if normalized_proposed else raw_proposed.strip(),
        snippets=snippets,
        would_become_empty=not bool(normalized_proposed),
    )
