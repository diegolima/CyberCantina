import { afterEach, describe, expect, it, vi } from "vitest";
import { fetchBlob } from "../client";
import { gmApi } from "../gm";
import { workspaceGmApi } from "../workspaceGm";
import { chaptersApi } from "../chapters";
import { createChapterStreamRunner } from "../../components/story/useChapterGenerationStream";
import {
  computeShortestPathForPlan,
  evaluateRoutinePlanDisplay,
} from "../../utils/movementHelpers";
import { WALKING_METERS_PER_MINUTE } from "../../utils/spatialDistance";
import { buildBranchGraphModel } from "../../components/story/branchGraphLayout";
import {
  probeRemoteProvider,
  runRemoteProviderChat,
} from "../../local/remoteProviderDriver";
import type {
  CampaignStateBundle,
  LocationEdge,
  MovementPlan,
  TurnNodeRecord,
} from "../../types";

function makeStreamResponse(chunks: string[]): Response {
  const encoder = new TextEncoder();
  let idx = 0;
  const stream = new ReadableStream<Uint8Array>({
    pull(controller) {
      if (idx < chunks.length) {
        controller.enqueue(encoder.encode(chunks[idx++]));
      } else {
        controller.close();
      }
    },
  });
  return new Response(stream, {
    status: 200,
    headers: { "Content-Type": "text/event-stream" },
  });
}

describe("shared postSseJsonStream across gm/workspaceGm/chapters APIs (#9.4)", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("parses CRLF frames and trailing EOF done frame in gmApi.streamGmChat", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        makeStreamResponse([
          'event: token\r\ndata: {"text":"Hello "}\r\n\r\n',
          'event: token\r\ndata: {"text":"world"}\r\n\r\n',
          'event: done\r\ndata: {"user_message":{"id":"u1"},"assistant_message":{"id":"a1"}}',
        ])
      )
    );
    const tokens: string[] = [];
    let doneId: string | null = null;
    await gmApi.streamGmChat(
      "camp-1",
      { message: "Hi", mentions: [] },
      {
        onToken: (t) => tokens.push(t),
        onDone: (d) => {
          doneId = d.assistant_message.id;
        },
      }
    );
    expect(tokens.join("")).toBe("Hello world");
    expect(doneId).toBe("a1");
  });

  it("parses CRLF frames and trailing EOF done frame in workspaceGmApi.streamWorkspaceGmChat", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        makeStreamResponse([
          'event: token\r\ndata: {"text":"Drafted"}\r\n\r\n',
          'event: done\r\ndata: {"user_message":{"id":"u2"},"assistant_message":{"id":"a2"}}',
        ])
      )
    );
    const tokens: string[] = [];
    let doneId: string | null = null;
    await workspaceGmApi.streamWorkspaceGmChat(
      { message: "Help", mentions: [] },
      {
        onToken: (t) => tokens.push(t),
        onDone: (d) => {
          doneId = d.assistant_message.id;
        },
      }
    );
    expect(tokens.join("")).toBe("Drafted");
    expect(doneId).toBe("a2");
  });

  it("parses CRLF frames and trailing EOF done frame in chaptersApi.streamCampaignChapterGeneration", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        makeStreamResponse([
          'event: token\r\ndata: {"text":"Chapter one."}\r\n\r\n',
          'event: done\r\ndata: {"chapter_id":"ch-1","bundle":{"campaign":{"id":"c1"}}}',
        ])
      )
    );
    const tokens: string[] = [];
    let doneChapterId: string | null = null;
    await chaptersApi.streamCampaignChapterGeneration(
      "c1",
      "ch-1",
      {
        pov_mode: "third_person",
        length_preset: "standard",
        steering_note: "",
        keep_existing_title: false,
        overwrite_user_edits: true,
      },
      {
        onToken: (t) => tokens.push(t),
        onDone: (d) => {
          doneChapterId = d.chapter_id;
        },
      }
    );
    expect(tokens.join("")).toBe("Chapter one.");
    expect(doneChapterId).toBe("ch-1");
  });

  it("preserves prefixed Error message on chapter stream HTTP failure", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ detail: "Upstream timeout" }), { status: 504 })
      )
    );
    await expect(
      chaptersApi.streamCampaignChapterGeneration(
        "c1",
        "ch-1",
        {
          pov_mode: "third_person",
          length_preset: "standard",
          steering_note: "",
          keep_existing_title: false,
          overwrite_user_edits: true,
        },
        {}
      )
    ).rejects.toThrow("Chapter stream failed (504): Upstream timeout");
  });
});

describe("fetchBlob malformed Content-Disposition resilience (#9.11)", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("falls back to raw filename instead of throwing URIError", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response("payload", {
          status: 200,
          headers: {
            "Content-Disposition": 'attachment; filename="100%_bad.zcc"',
          },
        })
      )
    );
    const result = await fetchBlob("/api/export/bundle");
    expect(result.filename).toBe("100%_bad.zcc");
  });
});

describe("createChapterStreamRunner abortOnUnmount (#9.7)", () => {
  it("does not call getCampaignState or onBundleRefresh after unmount", async () => {
    let mounted = true;
    const getCampaignState = vi.fn().mockResolvedValue({} as CampaignStateBundle);
    const onBundleRefresh = vi.fn();
    const runner = createChapterStreamRunner({
      streamCampaignChapterGeneration: async (_cid, _chid, _p, _cb, signal) => {
        await new Promise<void>((_resolve, reject) => {
          signal?.addEventListener("abort", () => {
            const err = new Error("Aborted");
            err.name = "AbortError";
            reject(err);
          });
        });
      },
      getCampaignState,
      isMounted: () => mounted,
      onStart: () => {},
      onPhase: () => {},
      onRouting: () => {},
      onToken: () => {},
      onMetadata: () => {},
      onDone: () => {},
      onError: () => {},
      onBundleRefresh,
      onStreamFinished: () => {},
    });

    const p = runner.start("camp-1", {
      chapterId: "ch-1",
      povMode: "third_person",
      lengthPreset: "standard",
      steeringNote: "",
      keepExistingTitle: false,
      overwriteUserEdits: true,
    });
    mounted = false;
    runner.abortOnUnmount();
    await p;

    expect(getCampaignState).not.toHaveBeenCalled();
    expect(onBundleRefresh).not.toHaveBeenCalled();
  });
});

describe("movementHelpers shortest path and routine memoization (#9.10)", () => {
  const mkEdge = (from: string, to: string, minutes: number): LocationEdge =>
    ({
      id: `${from}-${to}`,
      from_location_id: from,
      to_location_id: to,
      distance_meters: minutes * WALKING_METERS_PER_MINUTE,
      speed_modifier: 1.0,
      is_secret: false,
      is_blocked: false,
      obstacles: [],
    }) as unknown as LocationEdge;

  it("finds optimal shortest path on cyclic graph without duplicate queuing", () => {
    const edges = [
      mkEdge("a", "b", 10),
      mkEdge("b", "a", 10),
      mkEdge("a", "c", 2),
      mkEdge("c", "b", 3),
      mkEdge("b", "d", 5),
      mkEdge("c", "d", 20),
    ];
    const res = computeShortestPathForPlan("a", "d", edges);
    expect(res).not.toBeNull();
    expect(res?.waypoints).toEqual(["a", "c", "b", "d"]);
    expect(res?.minutes).toBeCloseTo(10, 5);
  });

  it("evaluates multi-stop routine display cleanly", () => {
    const edges = [
      mkEdge("a", "b", 15),
      mkEdge("b", "c", 15),
      mkEdge("c", "a", 15),
    ];
    const plan = {
      mode: "routine",
      status: "active",
      in_transit: false,
      waypoints: [],
      target_index: 0,
      scheduled_arrival_at: "2026-01-01 10:00",
      scheduled_departure_at: "2026-01-01 09:45",
      unit_speed_modifier: 1,
      bypass_blocked_links: [],
      known_secret_links: [],
      routine_entries: [
        { location_id: "b", target_time: "10:00", label: "Shift B" },
        { location_id: "c", target_time: "14:00", label: "Shift C" },
        { location_id: "a", target_time: "18:00", label: "Home" },
      ],
    } as unknown as MovementPlan;
    const out = evaluateRoutinePlanDisplay({
      plan,
      currentLocationId: "a",
      worldTimestamp: "2026-01-01 09:30",
      edges,
      locNameById: { a: "Alpha", b: "Beta", c: "Gamma" },
    });
    expect(out).toBeDefined();
    expect(out.cueKind).toBe("upcoming");
  });
});

describe("branchGraphLayout swipe indexing & tip deduplication (#9.10)", () => {
  it("collapses unfollowed swipes and deduplicates reachable tips on wide tree", () => {
    const mkTurn = (
      id: string,
      parentId: string | null,
      depth: number,
      userMessage: string
    ): TurnNodeRecord =>
      ({
        id,
        campaign_id: "c1",
        parent_turn_id: parentId,
        depth_index: depth,
        user_message: userMessage,
        prose: `Prose for ${id}`,
        created_at: "2026-01-01T00:00:00Z",
        active_location_id: "loc-1",
        world_timestamp: "2026-01-01T00:00:00Z",
      }) as unknown as TurnNodeRecord;

    const turns: TurnNodeRecord[] = [mkTurn("root", null, 0, "Start")];
    for (let i = 0; i < 12; i++) {
      turns.push(mkTurn(`active-dup-${i}`, "root", 1, "Same prompt"));
    }
    turns.push(mkTurn("leaf-keep", "active-dup-0", 2, "Continue"));

    const model = buildBranchGraphModel({
      allTurns: turns,
      activeBranchTurns: [turns[0], turns[1], turns[turns.length - 1]],
      activeLeafId: "leaf-keep",
      episodicChunks: [],
    });

    expect(model.totalHiddenSwipes).toBe(11);
    expect(model.nodes.length).toBeGreaterThanOrEqual(3);
  });
});

describe("remoteProviderDriver signal fallback & single Ollama 400 read (#9.11)", () => {
  const originalAny = (AbortSignal as any).any;

  afterEach(() => {
    (AbortSignal as any).any = originalAny;
    vi.unstubAllGlobals();
  });

  it("honors caller opts.signal when AbortSignal.any is unavailable", async () => {
    (AbortSignal as any).any = undefined;
    const ctrl = new AbortController();
    let seenSignal: AbortSignal | undefined;
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation((_url: string, init?: RequestInit) => {
        seenSignal = init?.signal as AbortSignal | undefined;
        ctrl.abort();
        return Promise.reject(Object.assign(new Error("Aborted"), { name: "AbortError" }));
      })
    );
    const res = await probeRemoteProvider({
      type: "ollama",
      baseUrl: "http://127.0.0.1:11434",
      signal: ctrl.signal,
    });
    expect(seenSignal?.aborted).toBe(true);
    expect(res.reachable).toBe(false);
    expect(res.error).toBe("Probe cancelled.");
  });

  it("reads Ollama native 400 response body only once when no retry payload is returned", async () => {
    const textMock = vi.fn().mockResolvedValue("model does not support tools");
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: false,
        status: 400,
        text: textMock,
      } as unknown as Response)
    );
    await expect(
      runRemoteProviderChat(
        {
          type: "llm.request",
          request_id: "r1",
          driver: "ollama",
          provider_id: "p1",
          mode: "complete",
          base_url: "http://127.0.0.1:11434",
          model: "llama3",
          messages: [{ role: "user", content: "hi" }],
          options: { temperature: 0.7, max_tokens: 128 },
        },
        null,
        () => {}
      )
    ).rejects.toThrow("does not support native tools");
    expect(textMock).toHaveBeenCalledTimes(1);
  });
});
