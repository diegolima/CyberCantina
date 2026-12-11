import type {
  Phase3AgentProgressItem,
  Phase3ProgressEventPayload,
  Phase3TurnProgress,
  Phase4AgentProgressItem,
  Phase4TurnProgress,
  Phase5ProgressEventPayload,
} from "../types";

export function buildPhase3StartProgress(
  data: Phase3ProgressEventPayload
): Phase3TurnProgress {
  const rosterAgents: Record<string, Phase3AgentProgressItem> = {};
  const orderedIds: string[] = [];
  for (const entry of data.roster || []) {
    orderedIds.push(entry.character_id);
    rosterAgents[entry.character_id] = {
      characterId: entry.character_id,
      characterName: entry.character_name,
      role: entry.role,
      status: "queued",
    };
  }
  return {
    dispatchMode: data.dispatch_mode || "sequential",
    isComplete: false,
    orderedCharacterIds: orderedIds,
    agents: rosterAgents,
  };
}

export function applyPhase3AgentUpdate(
  prev: Phase3TurnProgress | null,
  data: Phase3ProgressEventPayload,
  status: "thinking" | "completed" | "failed"
): Phase3TurnProgress | null {
  if (!prev || !data.character_id) return prev;
  const agent = prev.agents[data.character_id];
  return {
    ...prev,
    agents: {
      ...prev.agents,
      [data.character_id]: {
        ...(agent || {
          characterId: data.character_id,
          characterName: data.character_name || data.character_id,
          role: data.role || "co_present",
        }),
        status,
        ...(status === "completed"
          ? { cognition: data.cognition, usedFallback: data.used_fallback }
          : {}),
        ...(status === "failed" ? { error: data.error } : {}),
      },
    },
  };
}

export function applyPhase5StartProgress(
  prev: Record<string, Phase4TurnProgress>,
  data: Phase5ProgressEventPayload
): Record<string, Phase4TurnProgress> {
  const rosterAgents: Record<string, Phase4AgentProgressItem> = {};
  const orderedKeys: string[] = [];
  for (const entry of data.roster || []) {
    orderedKeys.push(entry.agent_key);
    rosterAgents[entry.agent_key] = {
      agentKey: entry.agent_key,
      kind: entry.kind,
      label: entry.label,
      channel: entry.channel ?? "local",
      status: "queued",
      reconciled: false,
    };
  }
  return {
    ...prev,
    [data.turn_id]: {
      turnId: data.turn_id,
      dispatchMode: data.dispatch_mode || "parallel",
      isComplete: false,
      orderedAgentKeys: orderedKeys,
      agents: rosterAgents,
    },
  };
}

export function applyPhase5AgentUpdate(
  prev: Record<string, Phase4TurnProgress>,
  data: Phase5ProgressEventPayload,
  status: "running" | "completed" | "failed"
): Record<string, Phase4TurnProgress> {
  if (!data.agent_key) return prev;
  const current = prev[data.turn_id];
  if (!current) return prev;
  const agent = current.agents[data.agent_key];
  return {
    ...prev,
    [data.turn_id]: {
      ...current,
      agents: {
        ...current.agents,
        [data.agent_key]: {
          ...(agent || {
            agentKey: data.agent_key,
            kind: data.kind || "character",
            label: data.label || data.agent_key,
            channel: data.channel ?? "local",
            reconciled: false,
          }),
          ...(data.channel ? { channel: data.channel } : {}),
          status,
          ...(status === "completed"
            ? {
                reconciled: false,
                provisionalWorldDelta:
                  data.world_delta ?? agent?.provisionalWorldDelta,
                provisionalCharacterDelta:
                  data.character_delta ?? agent?.provisionalCharacterDelta,
              }
            : {}),
          ...(status === "failed" ? { error: data.error } : {}),
        },
      },
    },
  };
}

export function applyPhase5ArbitrationStart(
  prev: Record<string, Phase4TurnProgress>,
  data: Phase5ProgressEventPayload
): Record<string, Phase4TurnProgress> {
  const current = prev[data.turn_id];
  if (!current) return prev;
  const contested = new Set(data.contested_agent_keys || []);
  const updatedAgents = { ...current.agents };
  for (const [key, item] of Object.entries(updatedAgents)) {
    if (contested.has(key)) {
      updatedAgents[key] = { ...item, status: "arbitrating" };
    }
  }
  return {
    ...prev,
    [data.turn_id]: {
      ...current,
      agents: updatedAgents,
    },
  };
}

export function applyPhase5CompleteProgress(
  prev: Record<string, Phase4TurnProgress>,
  turnId: string
): Record<string, Phase4TurnProgress> {
  const current = prev[turnId];
  if (!current) return prev;
  const markedAgents: Record<string, Phase4AgentProgressItem> = {};
  for (const [key, item] of Object.entries(current.agents)) {
    markedAgents[key] = {
      ...item,
      status: item.status === "failed" ? "failed" : "completed",
      reconciled: true,
    };
  }
  return {
    ...prev,
    [turnId]: {
      ...current,
      isComplete: true,
      agents: markedAgents,
    },
  };
}
