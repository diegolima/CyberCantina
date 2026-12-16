import React from "react";
import type { useGmTalk } from "../../../hooks/useGmTalk";
import type {
  CampaignStateBundle,
  CharacterRecord,
  MechanicsTopicId,
} from "../../../types";
import {
  resolveActivePovDisplayName,
  resolveBundleDiscoveredState,
} from "../../../utils/actorIdentity";
import { GmTalkDrawer } from "../GmTalkDrawer";

export interface ChatFeedGmTalkDrawerProps {
  gmDrawerRef: React.RefObject<HTMLElement>;
  bundle: CampaignStateBundle;
  allCampaignCharacters: CharacterRecord[];
  gmUnlockLore: boolean;
  isBusy: boolean;
  gmTalk: ReturnType<typeof useGmTalk>;
  onOpenChapterInStory?: (chapterId: string) => void;
  onOpenCodex?: () => void;
  onOpenPartyModal?: () => void;
  onOpenMechanicsHelp?: (topicId: MechanicsTopicId) => void;
}

export const ChatFeedGmTalkDrawer: React.FC<ChatFeedGmTalkDrawerProps> = ({
  gmDrawerRef,
  bundle,
  allCampaignCharacters,
  gmUnlockLore,
  isBusy,
  gmTalk,
  onOpenChapterInStory,
  onOpenCodex,
  onOpenPartyModal,
  onOpenMechanicsHelp,
}) => {
  if (!gmTalk.isOpen) return null;
  const discovered = resolveBundleDiscoveredState(bundle);
  return (
    <GmTalkDrawer
      drawerRef={gmDrawerRef}
      campaignTitle={bundle.campaign.name}
      worldName={bundle.campaign.world_name || "Active World"}
      unlockLore={gmUnlockLore}
      isClosing={gmTalk.isClosing}
      isExpanded={gmTalk.isExpanded}
      isCampaignStreaming={isBusy}
      messages={gmTalk.messages}
      isLoading={gmTalk.isLoading}
      isStreaming={gmTalk.isStreaming}
      streamingText={gmTalk.streamingText}
      streamingSources={gmTalk.streamingSources}
      toolStatus={gmTalk.toolStatus}
      toolNotice={gmTalk.toolNotice}
      error={gmTalk.error}
      clearConfirm={gmTalk.clearConfirm}
      isClearing={gmTalk.isClearing}
      copiedId={gmTalk.copiedId}
      expandedSources={gmTalk.expandedSources}
      modelMeta={gmTalk.modelMeta}
      draftingMessageId={gmTalk.draftingMessageId}
      savingProposalId={gmTalk.savingProposalId}
      proposalErrors={gmTalk.proposalErrors}
      onInsertAtTrigger={gmTalk.insertAtTrigger}
      onClearChat={() => void gmTalk.handleClearChat()}
      onCopyMessage={gmTalk.copyMessage}
      onToggleSources={gmTalk.toggleSources}
      onDraftCodexEntry={(msgId) => void gmTalk.draftCodexEntry(msgId)}
      onConfirmCodexProposal={(msgId, propId, draft, replaceId) =>
        void gmTalk.confirmCodexProposal(msgId, propId, draft, replaceId)
      }
      onCancelCodexProposal={(msgId, propId) =>
        void gmTalk.cancelCodexProposal(msgId, propId)
      }
      visibleLocations={bundle.visible_locations}
      visibleContainers={bundle.containers ?? []}
      visibleEdges={bundle.visible_edges}
      revealedEdgeIds={discovered.revealed_edge_ids}
      visitedLocationIds={discovered.visited_location_ids}
      activeLocationId={bundle.active_location?.id ?? null}
      worldTimestamp={bundle.current_world_snapshot?.world_timestamp ?? null}
      parties={bundle.current_world_snapshot?.parties ?? []}
      characterStates={bundle.character_states}
      participants={allCampaignCharacters}
      personaName={resolveActivePovDisplayName(bundle, "") || null}
      onConfirmMovementProposal={(msgId, propId, draft) =>
        void gmTalk.confirmMovementProposal(msgId, propId, draft)
      }
      onCancelMovementProposal={(msgId, propId) =>
        void gmTalk.cancelMovementProposal(msgId, propId)
      }
      onConfirmChapterProposal={(msgId, prop, selectedIds, editedMap) =>
        void gmTalk.confirmChapterProposal(msgId, prop, selectedIds, editedMap)
      }
      onCancelChapterProposal={(msgId, propId) =>
        void gmTalk.cancelChapterProposal(msgId, propId)
      }
      onConfirmSpatialAccessProposal={(msgId, propId, draft) =>
        void gmTalk.confirmSpatialAccessProposal(msgId, propId, draft)
      }
      onCancelSpatialAccessProposal={(msgId, propId) =>
        void gmTalk.cancelSpatialAccessProposal(msgId, propId)
      }
      onConfirmCharacterProposal={(msgId, propId, draft) =>
        void gmTalk.confirmCharacterProposal(msgId, propId, draft)
      }
      onCancelCharacterProposal={(msgId, propId) =>
        void gmTalk.cancelCharacterProposal(msgId, propId)
      }
      onOpenChapter={
        onOpenChapterInStory
          ? (cid) => {
              gmTalk.minimize();
              onOpenChapterInStory(cid);
            }
          : undefined
      }
      modelOverride={gmTalk.modelOverride}
      showChapterSwitchPrompt={gmTalk.showChapterSwitchPrompt}
      pendingChapterSwitch={gmTalk.pendingChapterSwitch}
      chapterModelHint={gmTalk.chapterModelHint}
      toolsUnsupportedNotice={gmTalk.toolsUnsupportedNotice}
      readOnlyChapterNotice={gmTalk.readOnlyChapterNotice}
      onConfirmUseChapterModel={() => void gmTalk.confirmUseChapterModel()}
      onKeepDefaultModel={() => void gmTalk.keepDefaultModel()}
      onSwitchToChapterModel={gmTalk.switchToChapterModel}
      onSwitchBackToDefaultModel={gmTalk.switchBackToDefaultModel}
      onDismissChapterModelHint={gmTalk.dismissChapterModelHint}
      onDismissToolsUnsupportedNotice={gmTalk.dismissToolsUnsupportedNotice}
      onDismissReadOnlyChapterNotice={gmTalk.dismissReadOnlyChapterNotice}
      onOpenCodex={onOpenCodex}
      onOpenPartyModal={
        onOpenPartyModal
          ? () => {
              gmTalk.minimize();
              onOpenPartyModal();
            }
          : undefined
      }
      onOpenMechanicsHelp={
        onOpenMechanicsHelp
          ? (topicId) => {
              gmTalk.minimize();
              onOpenMechanicsHelp(topicId);
            }
          : undefined
      }
      onDismissToolNotice={gmTalk.dismissToolNotice}
      onDismissError={gmTalk.dismissError}
      onToggleExpanded={gmTalk.toggleExpanded}
      onMinimize={gmTalk.minimize}
    />
  );
};
