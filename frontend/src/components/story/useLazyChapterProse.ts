import { useCallback, useEffect, useRef, useState } from "react";
import { api, triggerDownload } from "../../api";
import type { CampaignChapterRecord } from "../../types";
import { formatCampaignStoryMarkdown } from "./chapterHelpers";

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
  const [proseCacheById, setProseCacheById] = useState<Record<string, string>>({});
  const [isLoadingProse, setIsLoadingProse] = useState(false);
  const [proseLoadError, setProseLoadError] = useState<string | null>(null);
  const [isExportingMarkdown, setIsExportingMarkdown] = useState(false);
  const [retrySeq, setRetrySeq] = useState(0);

  const exportControllerRef = useRef<AbortController | null>(null);
  const proseCacheRef = useRef(proseCacheById);
  proseCacheRef.current = proseCacheById;

  useEffect(() => {
    setProseCacheById({});
    setProseLoadError(null);
    setIsLoadingProse(false);
  }, [campaignId]);

  useEffect(() => {
    const ctrl = exportControllerRef.current;
    return () => {
      ctrl?.abort();
    };
  }, []);

  const seedChapterProse = useCallback((chapterId: string, novelProse: string) => {
    setProseCacheById((prev) => ({ ...prev, [chapterId]: novelProse }));
  }, []);

  const selectedId = selectedChapter?.id ?? null;
  const selectedHasProse = Boolean(selectedChapter?.has_prose);
  const selectedProseLoaded = selectedChapter?.prose_loaded;
  const cachedForSelected =
    selectedId !== null && selectedId in proseCacheById
      ? proseCacheById[selectedId]
      : undefined;

  const isProsePendingLoad = Boolean(
    selectedId &&
      selectedHasProse &&
      selectedProseLoaded === false &&
      cachedForSelected === undefined,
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
        setProseCacheById((prev) => ({ ...prev, [selectedId]: ch.novel_prose }));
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
  }, [campaignId, selectedId, selectedHasProse, selectedProseLoaded, cachedForSelected, retrySeq]);

  const retryLoadProse = useCallback(() => {
    setRetrySeq((n) => n + 1);
  }, []);

  const resolvedProse = selectedChapter
    ? (cachedForSelected !== undefined ? cachedForSelected : selectedChapter.novel_prose)
    : "";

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
        const res = await api.exportCampaignChaptersMarkdown(campaignId, ctrl.signal);
        if (ctrl.signal.aborted) return;
        const blob = new Blob([res.markdown], { type: "text/markdown;charset=utf-8" });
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
