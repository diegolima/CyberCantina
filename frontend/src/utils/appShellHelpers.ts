import type {
  AppSettings,
  CampaignStateBundle,
  CharacterRecord,
  CodexFocusRequest,
  MechanicsTopicId,
  ProfileModelSettingsResponse,
  WorldRecord,
  WorldTab,
} from "../types";
import { slugifyTag } from "./noteSearch";

export const DEFAULT_PERSONA_STORAGE_KEY = "cybercantina_default_persona_id";

export function buildWorldInspectorModalKey(
  campaignId: string,
  tab: WorldTab
): string {
  return `${campaignId}:${tab}`;
}

export function buildMechanicsGuideFocusRequest(
  topicId: MechanicsTopicId,
  nonce: number
): CodexFocusRequest {
  return {
    kind: "mechanics",
    topicId,
    returnTarget: null,
    nonce,
  };
}

export function computeNoteContextTags({
  bundle,
  campaignWorld,
  activeWorld,
  campaignCharacter,
  activeCharacter,
}: {
  bundle: CampaignStateBundle | null;
  campaignWorld: WorldRecord | null;
  activeWorld: WorldRecord | null;
  campaignCharacter: CharacterRecord | null;
  activeCharacter: CharacterRecord | null;
}): string[] {
  const tags: string[] = [];
  if (bundle?.campaign?.name) {
    tags.push(slugifyTag(bundle.campaign.name));
  }
  const worldName = campaignWorld?.name || activeWorld?.name;
  if (worldName) {
    tags.push(slugifyTag(worldName));
  }
  const charName = campaignCharacter?.name || activeCharacter?.name;
  if (charName) {
    tags.push(slugifyTag(charName));
  }
  return Array.from(new Set(tags.filter(Boolean)));
}

export function computeCampaignActiveCharacterIds(
  bundle: CampaignStateBundle | null,
  characters: CharacterRecord[],
  campaignCharacter: CharacterRecord | null
): Set<string> {
  if (!bundle?.campaign) return new Set<string>();
  const activeIds = new Set<string>();
  const branchStateIds = Object.keys(bundle.character_states ?? {});
  const campaignCharIds =
    branchStateIds.length > 0
      ? branchStateIds
      : bundle.campaign.participant_character_ids?.length
        ? bundle.campaign.participant_character_ids
        : [bundle.campaign.character_id].filter((id): id is string => Boolean(id));

  const campaignRecords: CharacterRecord[] = [];
  for (const cid of campaignCharIds) {
    const rec =
      bundle.character_records?.[cid] ??
      (campaignCharacter?.id === cid ? campaignCharacter : null);
    if (rec) {
      campaignRecords.push(rec);
    }
  }

  for (const cid of campaignCharIds) {
    const cRec =
      campaignRecords.find((r) => r.id === cid) ??
      (campaignCharacter?.id === cid ? campaignCharacter : null);

    if (cRec?.name) {
      const matchingByName = characters.filter(
        (c) => c.name === cRec.name && !c.pending_deletion
      );
      if (matchingByName.length > 0) {
        const latest = [...matchingByName].sort((a, b) => {
          const vDiff = (b.version ?? 1) - (a.version ?? 1);
          if (vDiff !== 0) return vDiff;
          return (
            new Date(b.created_at).getTime() - new Date(a.created_at).getTime()
          );
        })[0];
        activeIds.add(latest.id);
        continue;
      }
    }

    const directMatch = characters.find((c) => c.id === cid);
    if (directMatch) {
      activeIds.add(directMatch.id);
    }
  }

  return activeIds;
}

export function resolveLiveAssetFallback<T extends { id: string; name: string; pending_deletion?: boolean }>(
  target: T,
  liveItems: T[]
): T | null {
  if (!target.pending_deletion) return target;
  return liveItems.find((item) => item.name === target.name) ?? liveItems[0] ?? null;
}

export function computeEffectiveActorModel(
  profileModels: ProfileModelSettingsResponse | null,
  appSettings: AppSettings | null
) {
  if (profileModels?.effective_actor_profile) {
    return {
      providerId: profileModels.effective_actor_profile.provider_id,
      model: profileModels.effective_actor_profile.model,
      contextSize: profileModels.effective_actor_profile.context_size,
    };
  }
  if (appSettings?.actor_profile) {
    return {
      providerId: appSettings.actor_profile.provider_id,
      model: appSettings.actor_profile.model,
      contextSize: appSettings.actor_profile.context_size,
    };
  }
  return null;
}
