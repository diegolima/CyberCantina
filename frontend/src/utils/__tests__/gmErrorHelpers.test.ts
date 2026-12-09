import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/client";
import { workspaceGmApi } from "../../api/workspaceGm";
import { formatGmStreamError, formatTurnStreamError } from "../gmErrorHelpers";

describe("formatGmStreamError", () => {
  it("formats browser interrupted stream errors cleanly instead of raw Network Error", () => {
    const cases = [
      new TypeError("network error"),
      new TypeError("Failed to fetch"),
      new TypeError("Load failed"),
      new Error("NetworkError when attempting to fetch resource."),
      new Error("net::ERR_INCOMPLETE_CHUNKED_ENCODING"),
    ];
    for (const err of cases) {
      const msg = formatGmStreamError(err, "Neuromancer");
      expect(msg).toContain("Connection to Neuromancer was interrupted");
      expect(msg).toContain("fewer changes at a time");
    }
  });

  it("formats proxy 504/524/502/503 and HTML error bodies cleanly", () => {
    expect(
      formatGmStreamError(new ApiError("<html>504 Gateway Time-out</html>", 504, null))
    ).toContain("timed out before the model finished responding (HTTP 504)");

    expect(
      formatGmStreamError(new ApiError("<html>524 A timeout occurred</html>", 524, null))
    ).toContain("HTTP 524");

    expect(
      formatGmStreamError(new ApiError("Bad Gateway", 502, null))
    ).toContain("could not be reached through the server or proxy (HTTP 502)");

    expect(
      formatGmStreamError(new ApiError("<!DOCTYPE html><html>err</html>", 500, null))
    ).toContain("unexpected server error (HTTP 500)");
  });

  it("preserves clean curated server messages", () => {
    expect(
      formatGmStreamError(new Error("No model is configured for Neuromancer."))
    ).toBe("No model is configured for Neuromancer.");
  });
});

describe("formatTurnStreamError", () => {
  it("formats browser interrupted stream errors cleanly instead of raw network error", () => {
    for (const err of [
      new TypeError("network error"),
      new TypeError("Failed to fetch"),
      new Error("net::ERR_INCOMPLETE_CHUNKED_ENCODING"),
    ]) {
      const msg = formatTurnStreamError(err);
      expect(msg).toContain("Connection was interrupted before the turn finished streaming");
    }
  });

  it("formats HTML proxy errors and preserves regular messages", () => {
    expect(formatTurnStreamError(new Error("<html>504 Gateway Time-out</html>"))).toContain(
      "server or proxy returned an unexpected error"
    );
    expect(
      formatTurnStreamError(
        new Error("The model reached its max_tokens limit before producing any visible text.")
      )
    ).toBe("The model reached its max_tokens limit before producing any visible text.");
  });
});

describe("workspaceGmApi.streamWorkspaceGmChat", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("ignores SSE : keepalive heartbeat comments and processes meta + done events", async () => {
    const encoder = new TextEncoder();
    const chunks = [
      'event: meta\ndata: {"sources":[]}\n\n',
      ": keepalive\n\n",
      ": keepalive\n\n",
      'event: token\ndata: {"text":"Updated map."}\n\n',
      'event: done\ndata: {"user_message":{"id":"u1","user_id":"usr","role":"user","content":"Edit map","mentions":[],"sources":[],"proposals":[],"created_at":"2026-01-01T00:00:00Z"},"assistant_message":{"id":"a1","user_id":"usr","role":"assistant","content":"Updated map.","mentions":[],"sources":[],"proposals":[],"created_at":"2026-01-01T00:00:01Z"}}\n\n',
    ];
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
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(stream, {
          status: 200,
          headers: { "Content-Type": "text/event-stream" },
        })
      )
    );

    const tokens: string[] = [];
    let doneId: string | null = null;
    await workspaceGmApi.streamWorkspaceGmChat(
      { message: "Edit map", mentions: [] },
      {
        onToken: (t) => tokens.push(t),
        onDone: (d) => {
          doneId = d.assistant_message.id;
        },
      }
    );
    expect(tokens.join("")).toBe("Updated map.");
    expect(doneId).toBe("a1");
  });

  it("throws ApiError preserving HTTP status on non-OK stream response", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response("<html>504 Gateway Time-out</html>", { status: 504 })
      )
    );

    await expect(
      workspaceGmApi.streamWorkspaceGmChat({ message: "Edit map", mentions: [] }, {})
    ).rejects.toMatchObject({ status: 504 });
  });
});
