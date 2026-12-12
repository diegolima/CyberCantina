import { useCallback, useEffect, useRef, useState } from "react";
import { api, triggerDownload } from "../../api";
import type { CampaignChapterRecord } from "../../types";
import { formatCampaignStoryMarkdown } from "./chapterHelpers";

export interface CachedChapterProseEntry {
  updatedAt: string;
  prose: string;
}

/**
 * Resolve fresh chapter prose while invalidating stale cache entries whose `updatedAt`
 * no longer matches `selectedChapter.updated_at`.
 */
export function resolveCachedChapterProse(
  selectedChapter: CampaignChapterRecord | null,
  cacheById: Record<string, CachedChapterProseEntry>
): { cachedProse: string | undefined; resolvedProse: string } {
  if (!selectedChapter) {
    return { cachedProse: undefined, resolvedProse: "" };
  }
  const entry = cacheById[selectedChapter.id];
  const validCached =
    entry && entry.updatedAt === selectedChapter.updated_at
      ? entry.prose
      : undefined;
  const resolvedProse =
    selectedChapter.prose_loaded !== false
      ? selectedChapter.novel_prose
      : (validCached ?? selectedChapter.novel_prose);
  return { cachedProse: validCached, resolvedProse };
}

export interface UseLazyChapterProseParams {
  campaignId: string;
  campaignName: string;
  isSlimBundle: boolean;
  chapters: readonly CampaignChapterRecord[];
  selectedChapter: CampaignChapterRecord | null;
  onError?: (message: string | null) => void;
}

/**
 * Manage on-demand chapter prose loading/caching and full-story Markdown export.
 */
export function useLazyChapterProse({
  campaignId,
  campaignName,
  isSlimBundle,
  chapters,
  selectedChapter,
  onError,
}: UseLazyChapterProseParams) {
  const [proseCacheById, setProseCacheById] = useState<
    Record<string, CachedChapterProseEntry>
  >({});
  const [isLoadingProse, setIsLoadingProse] = useState(false);
  const [proseLoadError, setProseLoadError] = useState<string | null>(null);
  const [isExportingMarkdown, setIsExportingMarkdown] = useState(false);
  const [retrySeq, setRetrySeq] = useState(0);

  const exportControllerRef = useRef<AbortController | null>(null);

  useEffect(() => {
    setProseCacheById({});
    setProseLoadError(null);
    setIsLoadingProse(false);
  }, [campaignId]);

  useEffect(() => {
    return () => {
      exportControllerRef.current?.abort();
    };
  }, []);

  const seedChapterProse = useCallback(
    (chapterId: string, novelProse: string, updatedAt?: string) => {
      const targetUpdatedAt =
        updatedAt ??
        chapters.find((c) => c.id === chapterId)?.updated_at ??
        "";
      setProseCacheById((prev) => ({
        ...prev,
        [chapterId]: { updatedAt: targetUpdatedAt, prose: novelProse },
      }));
    },
    [chapters]
  );

  const selectedId = selectedChapter?.id ?? null;
  const selectedUpdatedAt = selectedChapter?.updated_at ?? "";
  const selectedHasProse = Boolean(selectedChapter?.has_prose);
  const selectedProseLoaded = selectedChapter?.prose_loaded;
  const { cachedProse: cachedForSelected, resolvedProse } =
    resolveCachedChapterProse(selectedChapter, proseCacheById);

  const isProsePendingLoad = Boolean(
    selectedId &&
      selectedHasProse &&
      selectedProseLoaded === false &&
      cachedForSelected === undefined
  );

  useEffect(() => {
    if (
      !selectedId ||
      !selectedHasProse ||
      selectedProseLoaded !== false ||
      cachedForSelected !== undefined
    ) {
      setIsLoadingProse(false);
      setProseLoadError(null);
      return;
    }

    const ctrl = new AbortController();
    setIsLoadingProse(true);
    setProseLoadError(null);

    api
      .getCampaignChapter(campaignId, selectedId, ctrl.signal)
      .then((ch) => {
        if (ctrl.signal.aborted) return;
        setProseCacheById((prev) => ({
          ...prev,
          [selectedId]: { updatedAt: ch.updated_at || selectedUpdatedAt, prose: ch.novel_prose },
        }));
      })
      .catch((err) => {
        if (ctrl.signal.aborted) return;
        setProseLoadError(err instanceof Error ? err.message : String(err));
      })
      .finally(() => {
        if (!ctrl.signal.aborted) {
          setIsLoadingProse(false);
        }
      });

    return () => {
      ctrl.abort();
    };
  }, [
    campaignId,
    selectedId,
    selectedUpdatedAt,
    selectedHasProse,
    selectedProseLoaded,
    cachedForSelected,
    retrySeq,
  ]);

  const retryLoadProse = useCallback(() => {
    setRetrySeq((n) => n + 1);
  }, []);

  const handleExportMarkdown = useCallback(async () => {
    if (!chapters.length) return;
    onError?.(null);
    exportControllerRef.current?.abort();
    const ctrl = new AbortController();
    exportControllerRef.current = ctrl;
    setIsExportingMarkdown(true);
    try {
      const needsServerExport =
        isSlimBundle || chapters.some((c) => c.prose_loaded === false);
      if (needsServerExport) {
        const res = await api.exportCampaignChaptersMarkdown(
          campaignId,
          ctrl.signal
        );
        if (ctrl.signal.aborted) return;
        const blob = new Blob([res.markdown], {
          type: "text/markdown;charset=utf-8",
        });
        triggerDownload(blob, res.filename);
      } else {
        const md = formatCampaignStoryMarkdown(campaignName, chapters);
        const slug = (campaignName || "campaign")
          .toLowerCase()
          .replace(/[^a-z0-9]+/g, "-")
          .replace(/^-|-$/g, "");
        const blob = new Blob([md], { type: "text/markdown;charset=utf-8" });
        triggerDownload(blob, `${slug || "campaign"}-story.md`);
      }
    } catch (err) {
      if (!ctrl.signal.aborted) {
        onError?.(err instanceof Error ? err.message : String(err));
      }
    } finally {
      if (exportControllerRef.current === ctrl) {
        exportControllerRef.current = null;
        setIsExportingMarkdown(false);
      }
    }
  }, [campaignId, campaignName, isSlimBundle, chapters, onError]);

  return {
    resolvedProse,
    isLoadingProse,
    isProsePendingLoad,
    proseLoadError,
    retryLoadProse,
    seedChapterProse,
    isExportingMarkdown,
    handleExportMarkdown,
  };
}
