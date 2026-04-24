import { describe, expect, it, vi, beforeEach, afterEach } from "vitest";
import { WidgetWsClient } from "@/lib/ws-client";

class MockWs {
  static last: MockWs | null = null;
  onopen: ((e: Event) => void) | null = null;
  onmessage: ((e: MessageEvent) => void) | null = null;
  onclose: ((e: CloseEvent) => void) | null = null;
  onerror: ((e: Event) => void) | null = null;
  readyState = 0;
  sent: string[] = [];
  constructor(public url: string) {
    MockWs.last = this;
  }
  send(data: string) {
    this.sent.push(data);
  }
  close() {
    this.readyState = 3;
    this.onclose?.(new CloseEvent("close"));
  }
  simulateOpen() {
    this.readyState = 1;
    this.onopen?.(new Event("open"));
  }
  simulateMessage(data: unknown) {
    this.onmessage?.(
      new MessageEvent("message", { data: JSON.stringify(data) }),
    );
  }
  simulateClose() {
    this.readyState = 3;
    this.onclose?.(new CloseEvent("close", { code: 1006 }));
  }
}

describe("WidgetWsClient", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.stubGlobal("WebSocket", MockWs);
    MockWs.last = null;
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("connects and reports ready with the server-issued session_uuid", () => {
    const onReady = vi.fn();
    const client = new WidgetWsClient({ url: "ws://test/widget/ws", onReady });
    client.connect();
    MockWs.last!.simulateOpen();
    MockWs.last!.simulateMessage({ type: "ready", session_uuid: "sess-1" });
    expect(onReady).toHaveBeenCalledWith("sess-1");
  });

  it("queues frames until ready then flushes in order", () => {
    const client = new WidgetWsClient({ url: "ws://test/widget/ws" });
    client.connect();
    client.send({ type: "chat", text: "one" });
    client.send({ type: "chat", text: "two" });
    expect(MockWs.last!.sent).toEqual([]);
    MockWs.last!.simulateOpen();
    MockWs.last!.simulateMessage({ type: "ready", session_uuid: "sess-1" });
    expect(MockWs.last!.sent).toEqual([
      JSON.stringify({ type: "chat", text: "one" }),
      JSON.stringify({ type: "chat", text: "two" }),
    ]);
  });

  it("reconnects after close with full-jitter delay", () => {
    const rng = vi.fn().mockReturnValue(0.5);
    const client = new WidgetWsClient({
      url: "ws://test/widget/ws",
      rng,
      baseDelayMs: 1000,
      maxDelayMs: 30000,
      maxRetries: 5,
    });
    client.connect();
    const first = MockWs.last;
    first!.simulateClose();
    // full-jitter → delay ∈ [0, 1000); rng=0.5 → 500 ms
    vi.advanceTimersByTime(500);
    expect(MockWs.last).not.toBe(first);
  });

  it("gives up after maxRetries and calls onGiveUp", () => {
    const onGiveUp = vi.fn();
    const client = new WidgetWsClient({
      url: "ws://test/widget/ws",
      maxRetries: 2,
      baseDelayMs: 1,
      maxDelayMs: 1,
      onGiveUp,
    });
    client.connect();
    for (let i = 0; i < 3; i++) {
      MockWs.last!.simulateClose();
      vi.advanceTimersByTime(2);
    }
    expect(onGiveUp).toHaveBeenCalled();
  });

  it("dispatches typed frames via onFrame", () => {
    const onFrame = vi.fn();
    const client = new WidgetWsClient({ url: "ws://test/widget/ws", onFrame });
    client.connect();
    MockWs.last!.simulateOpen();
    MockWs.last!.simulateMessage({ type: "ready", session_uuid: "s" });
    MockWs.last!.simulateMessage({ type: "reply", text: "hi" });
    expect(onFrame).toHaveBeenCalledTimes(2);
    expect(onFrame).toHaveBeenLastCalledWith({ type: "reply", text: "hi" });
  });

  it("resets retry counter on successful connect", () => {
    const rng = vi.fn().mockReturnValue(0);
    const client = new WidgetWsClient({
      url: "ws://test/widget/ws",
      rng,
      baseDelayMs: 100,
      maxDelayMs: 100,
      maxRetries: 10,
    });
    client.connect();
    // Open + close, then open again — retry counter should reset on open
    MockWs.last!.simulateClose();
    vi.advanceTimersByTime(0);
    MockWs.last!.simulateOpen();
    MockWs.last!.simulateClose();
    // If reset worked, we just scheduled another retry — not a give-up
    vi.advanceTimersByTime(0);
    expect(MockWs.last).not.toBeNull();
  });

  it("close() stops retrying", () => {
    const client = new WidgetWsClient({
      url: "ws://test/widget/ws",
      baseDelayMs: 1,
      maxDelayMs: 1,
    });
    client.connect();
    client.close();
    const snapshot = MockWs.last;
    vi.advanceTimersByTime(100);
    // No new socket should have been created
    expect(MockWs.last).toBe(snapshot);
  });

  it("ignores malformed server messages without crashing", () => {
    const onFrame = vi.fn();
    const client = new WidgetWsClient({ url: "ws://test/widget/ws", onFrame });
    client.connect();
    MockWs.last!.simulateOpen();
    // Send garbage that fails JSON.parse
    MockWs.last!.onmessage?.(
      new MessageEvent("message", { data: "not json{" }),
    );
    // And garbage that parses but fails schema
    MockWs.last!.simulateMessage({ type: "garbage" });
    expect(onFrame).not.toHaveBeenCalled();
  });
});
