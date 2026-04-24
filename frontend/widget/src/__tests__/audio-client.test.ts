import { describe, expect, it, vi, beforeEach } from "vitest";
import { uploadAudio } from "@/lib/audio-client";

beforeEach(() => {
  vi.restoreAllMocks();
});

describe("uploadAudio", () => {
  it("posts multipart with X-Widget-Session header and returns transcript", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({
          upload_id: "u",
          transcript: "हाय",
          language: "hi",
          actual_seconds: 2,
          billed_seconds: 10,
          latency_ms: 42,
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );
    const blob = new Blob([new Uint8Array([1, 2, 3])], { type: "audio/webm" });
    const result = await uploadAudio({
      baseUrl: "http://localhost:8000",
      sessionUuid: "sess-1",
      blob,
      filename: "voice.webm",
    });
    expect(result.transcript).toBe("हाय");
    expect(result.billed_seconds).toBe(10);
    const req = fetchSpy.mock.calls[0][0] as Request;
    expect(req.url).toBe("http://localhost:8000/widget/audio");
    expect(req.headers.get("X-Widget-Session")).toBe("sess-1");
    expect(req.method).toBe("POST");
  });

  it("strips trailing slashes from baseUrl", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({
          upload_id: "u",
          transcript: "ok",
          language: "en",
          actual_seconds: 1,
          billed_seconds: 10,
          latency_ms: 5,
        }),
        { status: 200 },
      ),
    );
    await uploadAudio({
      baseUrl: "http://localhost:8000//",
      sessionUuid: "s",
      blob: new Blob([new Uint8Array(1)], { type: "audio/webm" }),
      filename: "v.webm",
    });
    expect((fetchSpy.mock.calls[0][0] as Request).url).toBe(
      "http://localhost:8000/widget/audio",
    );
  });

  it("throws AudioUploadError with the http status on 413", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response("too big", { status: 413 }),
    );
    const blob = new Blob([new Uint8Array(1)], { type: "audio/webm" });
    await expect(
      uploadAudio({
        baseUrl: "http://test",
        sessionUuid: "s",
        blob,
        filename: "v.webm",
      }),
    ).rejects.toMatchObject({
      name: "AudioUploadError",
      status: 413,
    });
  });

  it("throws AudioUploadError on 401 (unknown session)", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response("unauthorized", { status: 401 }),
    );
    await expect(
      uploadAudio({
        baseUrl: "http://test",
        sessionUuid: "bad",
        blob: new Blob([new Uint8Array(1)], { type: "audio/webm" }),
        filename: "v.webm",
      }),
    ).rejects.toMatchObject({
      name: "AudioUploadError",
      status: 401,
    });
  });

  it("propagates AbortSignal", async () => {
    const abortController = new AbortController();
    abortController.abort();
    const fetchSpy = vi
      .spyOn(globalThis, "fetch")
      .mockImplementation((_req) => Promise.reject(new Error("AbortError")));
    await expect(
      uploadAudio({
        baseUrl: "http://test",
        sessionUuid: "s",
        blob: new Blob([new Uint8Array(1)], { type: "audio/webm" }),
        filename: "v.webm",
        signal: abortController.signal,
      }),
    ).rejects.toBeTruthy();
    expect(fetchSpy).toHaveBeenCalled();
  });
});
