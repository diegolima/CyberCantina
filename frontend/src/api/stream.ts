import type {
  AgentDispatchMode,
  CharacterAgentDelta,
  CognitionBlock,
  Phase3ProgressEventPayload,
  Phase4AgentKind,
  Phase5CompletePayload,
  Phase5ProgressEventPayload,
  PovReplayCompleteEvent,
  PovReplayErrorEvent,
  PovReplayStartEvent,
  PovReplayStreamRequest,
  PovReplayTurnCommittedEvent,
  PreTurnAnalysis,
  RecalledMemoryItem,
  TurnNodeRecord,
  TurnRoutingDecision,
  TurnSubmitOptions,
  WorldPostTurnDelta,
} from "../types";
import {
  API_BASE,
  notifyUnauthorized,
  buildAuthHeaders,
  parseApiErrorText,
} from "./client";

export interface Phase4ProgressEventPayload {
  turn_id: string;
  dispatch_mode?: AgentDispatchMode | null;
  roster?: Array<{
    agent_key: string;
    kind: Phase4AgentKind;
    label: string;
  }> | null;
  agent_key?: string | null;
  kind?: Phase4AgentKind | null;
  label?: string | null;
  world_delta?: WorldPostTurnDelta | null;
  character_delta?: CharacterAgentDelta | null;
  contested_agent_keys?: string[] | null;
  error?: string | null;
}

export interface FastTravelFallthroughPayload {
  user_message: string;
  from_location_id: string;
  to_location_id: string;
  edge_id: string;
  completed_hops: number;
}

export interface TurnStreamCallbacks {
  onFastTravelHop?: (data: { turn: TurnNodeRecord }) => void;
  onFastTravelFallthrough?: (data: FastTravelFallthroughPayload) => void;
  onChoicesAdjusted?: (data: { dropped_character_ids: string[] }) => void;
  onRoutingDecision?: (decision: TurnRoutingDecision) => void;
  onPhase1Complete?: (data: {
    pre_turn: PreTurnAnalysis;
    recalled_items: RecalledMemoryItem[];
  }) => void;
  onCognitionDelta?: (rawBuffer: string) => void;
  onCognitionComplete?: (cognition: CognitionBlock) => void;
  onPhase3Start?: (data: Phase3ProgressEventPayload) => void;
  onPhase3AgentStart?: (data: Phase3ProgressEventPayload) => void;
  onPhase3AgentComplete?: (data: Phase3ProgressEventPayload) => void;
  onPhase3AgentError?: (data: Phase3ProgressEventPayload) => void;
  onPhase3Complete?: (data: Phase3ProgressEventPayload) => void;
  onProseDelta?: (delta: string) => void;
  onTurnSaved?: (turn: TurnNodeRecord) => void;
  onPhase5Start?: (data: Phase5ProgressEventPayload) => void;
  onPhase5AgentStart?: (data: Phase5ProgressEventPayload) => void;
  onPhase5AgentComplete?: (data: Phase5ProgressEventPayload) => void;
  onPhase5AgentError?: (data: Phase5ProgressEventPayload) => void;
  onPhase5ArbitrationStart?: (data: Phase5ProgressEventPayload) => void;
  onPhase5Complete?: (data: Phase5CompletePayload) => void;
  onPhase4Start?: (data: Phase4ProgressEventPayload) => void;
  onPhase4AgentStart?: (data: Phase4ProgressEventPayload) => void;
  onPhase4AgentComplete?: (data: Phase4ProgressEventPayload) => void;
  onPhase4AgentError?: (data: Phase4ProgressEventPayload) => void;
  onPhase4ArbitrationStart?: (data: Phase4ProgressEventPayload) => void;
  onPhase4Complete?: (data: Phase5CompletePayload) => void;
  onError?: (err: string) => void;
}

export interface PovReplayStreamCallbacks {
  onStart?: (data: PovReplayStartEvent) => void;
  onTurnCommitted?: (data: PovReplayTurnCommittedEvent) => void;
  onComplete?: (data: PovReplayCompleteEvent) => void;
  onError?: (data: PovReplayErrorEvent) => void;
}

async function postSseJsonStream(
  url: string,
  payload: unknown,
  onEvent: (eventName: string, parsed: any) => void,
  signal?: AbortSignal,
  options?: {
    requireTerminalEvent?: boolean;
    terminalEvents?: readonly string[];
  }
): Promise<void> {
  const response = await fetch(url, {
    method: "POST",
    credentials: "include",
    headers: buildAuthHeaders(),
    body: JSON.stringify(payload),
    signal,
  });

  if (!response.ok || !response.body) {
    const text = await response.text();
    if (response.status === 401) {
      notifyUnauthorized();
    }
    throw new Error(`Stream failed (${response.status}): ${parseApiErrorText(response.status, text)}`);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  const terminalEvents = new Set(options?.terminalEvents ?? ["complete", "error"]);
  let sawTerminalEvent = false;
  let buffer = "";

  const dispatchBlock = (block: string) => {
    if (!block.trim()) return;
    let eventName = "message";
    let dataJson = "";
    for (const line of block.split(/\r?\n/)) {
      if (line.startsWith("event:")) {
        eventName = line.slice("event:".length).trim();
      } else if (line.startsWith("data:")) {
        dataJson += line.slice("data:".length).trim();
      }
    }
    if (!dataJson) return;
    const parsed = JSON.parse(dataJson);
    if (terminalEvents.has(eventName)) {
      sawTerminalEvent = true;
    }
    onEvent(eventName, parsed);
  };

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    const blocks = buffer.split(/\r?\n\r?\n/);
    buffer = blocks.pop() ?? "";

    for (const block of blocks) {
      dispatchBlock(block);
    }
  }

  buffer += decoder.decode();
  if (buffer.trim()) {
    for (const block of buffer.split(/\r?\n\r?\n/)) {
      dispatchBlock(block);
    }
  }

  if (options?.requireTerminalEvent && !sawTerminalEvent && !signal?.aborted) {
    throw new Error("Stream ended unexpectedly before completion.");
  }
}

export async function streamPovReplay(
  campaignId: string,
  payload: PovReplayStreamRequest,
  callbacks: PovReplayStreamCallbacks,
  signal?: AbortSignal
): Promise<void> {
  await postSseJsonStream(
    `${API_BASE}/campaigns/${encodeURIComponent(campaignId)}/pov/replay/stream`,
    payload,
    (eventName, parsed) => {
      switch (eventName) {
        case "start":
          callbacks.onStart?.(parsed as PovReplayStartEvent);
          break;
        case "turn_committed":
          callbacks.onTurnCommitted?.(parsed as PovReplayTurnCommittedEvent);
          break;
        case "complete":
          callbacks.onComplete?.(parsed as PovReplayCompleteEvent);
          break;
        case "error":
          callbacks.onError?.(parsed as PovReplayErrorEvent);
          break;
      }
    },
    signal,
    { requireTerminalEvent: true, terminalEvents: ["complete", "error"] }
  );
}

export async function streamCampaignTurn(
  campaignId: string,
  payload: TurnSubmitOptions,
  callbacks: TurnStreamCallbacks,
  signal?: AbortSignal
): Promise<void> {
  await postSseJsonStream(
    `${API_BASE}/campaigns/${campaignId}/turns/stream`,
    payload,
    (eventName, parsed) => {
      switch (eventName) {
        case "fast_travel_hop":
          callbacks.onFastTravelHop?.(parsed);
          break;
        case "fast_travel_fallthrough":
          callbacks.onFastTravelFallthrough?.(parsed);
          break;
        case "choices_adjusted":
          callbacks.onChoicesAdjusted?.(parsed);
          break;
        case "routing_decision":
          callbacks.onRoutingDecision?.(parsed);
          break;
        case "phase1_complete":
          callbacks.onPhase1Complete?.(parsed);
          break;
        case "phase3_start":
          callbacks.onPhase3Start?.(parsed);
          break;
        case "phase3_agent_start":
          callbacks.onPhase3AgentStart?.(parsed);
          break;
        case "phase3_agent_complete":
          callbacks.onPhase3AgentComplete?.(parsed);
          break;
        case "phase3_agent_error":
          callbacks.onPhase3AgentError?.(parsed);
          break;
        case "phase3_complete":
          callbacks.onPhase3Complete?.(parsed);
          break;
        case "cognition_delta":
          callbacks.onCognitionDelta?.(parsed.raw_buffer);
          break;
        case "cognition_complete":
          callbacks.onCognitionComplete?.(parsed);
          break;
        case "prose_delta":
          callbacks.onProseDelta?.(parsed.delta);
          break;
        case "turn_saved":
          callbacks.onTurnSaved?.(parsed);
          break;
        case "phase5_start":
          if (callbacks.onPhase5Start) {
            callbacks.onPhase5Start(parsed);
          } else {
            callbacks.onPhase4Start?.(parsed);
          }
          break;
        case "phase5_agent_start":
          if (callbacks.onPhase5AgentStart) {
            callbacks.onPhase5AgentStart(parsed);
          } else {
            callbacks.onPhase4AgentStart?.(parsed);
          }
          break;
        case "phase5_agent_complete":
          if (callbacks.onPhase5AgentComplete) {
            callbacks.onPhase5AgentComplete(parsed);
          } else {
            callbacks.onPhase4AgentComplete?.(parsed);
          }
          break;
        case "phase5_agent_error":
          if (callbacks.onPhase5AgentError) {
            callbacks.onPhase5AgentError(parsed);
          } else {
            callbacks.onPhase4AgentError?.(parsed);
          }
          break;
        case "phase5_arbitration_start":
          if (callbacks.onPhase5ArbitrationStart) {
            callbacks.onPhase5ArbitrationStart(parsed);
          } else {
            callbacks.onPhase4ArbitrationStart?.(parsed);
          }
          break;
        case "phase5_complete":
          if (callbacks.onPhase5Complete) {
            callbacks.onPhase5Complete(parsed);
          } else {
            callbacks.onPhase4Complete?.(parsed);
          }
          break;
        case "phase4_start":
          if (callbacks.onPhase4Start) {
            callbacks.onPhase4Start(parsed);
          } else {
            callbacks.onPhase5Start?.(parsed);
          }
          break;
        case "phase4_agent_start":
          if (callbacks.onPhase4AgentStart) {
            callbacks.onPhase4AgentStart(parsed);
          } else {
            callbacks.onPhase5AgentStart?.(parsed);
          }
          break;
        case "phase4_agent_complete":
          if (callbacks.onPhase4AgentComplete) {
            callbacks.onPhase4AgentComplete(parsed);
          } else {
            callbacks.onPhase5AgentComplete?.(parsed);
          }
          break;
        case "phase4_agent_error":
          if (callbacks.onPhase4AgentError) {
            callbacks.onPhase4AgentError(parsed);
          } else {
            callbacks.onPhase5AgentError?.(parsed);
          }
          break;
        case "phase4_arbitration_start":
          if (callbacks.onPhase4ArbitrationStart) {
            callbacks.onPhase4ArbitrationStart(parsed);
          } else {
            callbacks.onPhase5ArbitrationStart?.(parsed);
          }
          break;
        case "phase4_complete":
          if (callbacks.onPhase4Complete) {
            callbacks.onPhase4Complete(parsed);
          } else {
            callbacks.onPhase5Complete?.(parsed);
          }
          break;
        case "error":
          callbacks.onError?.(parsed.error || "Unknown stream error");
          break;
      }
    },
    signal
  );
}
