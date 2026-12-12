import { useCallback, useEffect, useRef, useState } from "react";
import type {
  GmMentionRef,
  GmModelOverride,
  GmStreamChapterModelHintEvent,
} from "../types";
import type { GmModelMeta, PendingChapterSwitchMessage } from "./gmTalkTypes";
import { hasChapterMentionOrText } from "../utils/gmChapterDiff";

type PromptDecision = "undecided" | "accepted" | "declined";

export function useGmChapterModelSwitch(
  campaignId: string,
  modelMeta: GmModelMeta | null
) {
  const overrideMapRef = useRef<Map<string, GmModelOverride>>(new Map());
  const decisionMapRef = useRef<Map<string, PromptDecision>>(new Map());
  const prevCampaignIdRef = useRef(campaignId);

  const [modelOverride, setModelOverride] = useState<GmModelOverride>("default");
  const [promptDecision, setPromptDecision] =
    useState<PromptDecision>("undecided");
  const [pendingSwitchPrompt, setPendingSwitchPrompt] =
    useState<PendingChapterSwitchMessage | null>(null);
  const [chapterModelHint, setChapterModelHint] =
    useState<GmStreamChapterModelHintEvent | null>(null);
  const [toolsUnsupportedNotice, setToolsUnsupportedNotice] = useState<
    string | null
  >(null);
  const [readOnlyChapterNotice, setReadOnlyChapterNotice] = useState<
    string | null
  >(null);
  const readOnlyDismissedRef = useRef(false);

  useEffect(() => {
    if (prevCampaignIdRef.current === campaignId) return;
    prevCampaignIdRef.current = campaignId;
    readOnlyDismissedRef.current = false;
    setModelOverride(overrideMapRef.current.get(campaignId) ?? "default");
    setPromptDecision(decisionMapRef.current.get(campaignId) ?? "undecided");
    setPendingSwitchPrompt(null);
    setChapterModelHint(null);
    setToolsUnsupportedNotice(null);
    setReadOnlyChapterNotice(null);
  }, [campaignId]);

  const shouldShowPrePinPrompt = useCallback(
    (text: string, mentions: readonly GmMentionRef[]): boolean => {
      if (!modelMeta?.chapterModelAvailable) return false;
      if (modelOverride === "chapter") return false;
      if (promptDecision !== "undecided") return false;
      return hasChapterMentionOrText(text, mentions);
    },
    [modelMeta?.chapterModelAvailable, modelOverride, promptDecision]
  );

  const shouldPromptBeforeSend = shouldShowPrePinPrompt;

  const maybeShowReadOnlyNotice = useCallback(
    (
      text: string,
      mentions: readonly GmMentionRef[],
      toolsEnabledOverride?: boolean
    ) => {
      if (readOnlyDismissedRef.current) return;
      const effTools = toolsEnabledOverride ?? modelMeta?.toolsEnabled;
      if (effTools === false && hasChapterMentionOrText(text, mentions)) {
        setReadOnlyChapterNotice(
          "GM Agentic Tools are off — Neuromancer can read chapter titles, summaries, and turn spans, but full prose reading and chapter editing require enabling GM Agentic Tools on a tool-capable model."
        );
      }
    },
    [modelMeta?.toolsEnabled]
  );

  const dismissReadOnlyChapterNotice = useCallback(() => {
    readOnlyDismissedRef.current = true;
    setReadOnlyChapterNotice(null);
  }, []);

  const acceptSwitchAndConsumePending = useCallback(() => {
    overrideMapRef.current.set(campaignId, "chapter");
    decisionMapRef.current.set(campaignId, "accepted");
    setModelOverride("chapter");
    setPromptDecision("accepted");
    setChapterModelHint(null);
    setToolsUnsupportedNotice(null);
    const pending = pendingSwitchPrompt;
    setPendingSwitchPrompt(null);
    return pending;
  }, [campaignId, pendingSwitchPrompt]);

  const declineSwitchAndConsumePending = useCallback(() => {
    decisionMapRef.current.set(campaignId, "declined");
    setPromptDecision("declined");
    const pending = pendingSwitchPrompt;
    setPendingSwitchPrompt(null);
    return pending;
  }, [campaignId, pendingSwitchPrompt]);

  const declineSwitchPrePin = useCallback(() => {
    decisionMapRef.current.set(campaignId, "declined");
    setPromptDecision("declined");
  }, [campaignId]);

  const switchToChapterModel = useCallback(() => {
    overrideMapRef.current.set(campaignId, "chapter");
    decisionMapRef.current.set(campaignId, "accepted");
    setModelOverride("chapter");
    setPromptDecision("accepted");
    setChapterModelHint(null);
    setToolsUnsupportedNotice(null);
  }, [campaignId]);

  const switchBackToDefaultModel = useCallback(() => {
    overrideMapRef.current.set(campaignId, "default");
    decisionMapRef.current.set(campaignId, "declined");
    setModelOverride("default");
    setPromptDecision("declined");
    setToolsUnsupportedNotice(null);
    setPendingSwitchPrompt(null);
  }, [campaignId]);

  const resetForClearChat = useCallback(() => {
    overrideMapRef.current.delete(campaignId);
    decisionMapRef.current.delete(campaignId);
    readOnlyDismissedRef.current = false;
    setModelOverride("default");
    setPromptDecision("undecided");
    setPendingSwitchPrompt(null);
    setChapterModelHint(null);
    setToolsUnsupportedNotice(null);
    setReadOnlyChapterNotice(null);
  }, [campaignId]);

  return {
    modelOverride,
    pendingSwitchPrompt,
    setPendingSwitchPrompt,
    chapterModelHint,
    setChapterModelHint,
    toolsUnsupportedNotice,
    setToolsUnsupportedNotice,
    readOnlyChapterNotice,
    setReadOnlyChapterNotice,
    dismissReadOnlyChapterNotice,
    shouldPromptBeforeSend,
    shouldShowPrePinPrompt,
    maybeShowReadOnlyNotice,
    acceptSwitchAndConsumePending,
    declineSwitchAndConsumePending,
    declineSwitchPrePin,
    switchToChapterModel,
    switchBackToDefaultModel,
    resetForClearChat,
  };
}
