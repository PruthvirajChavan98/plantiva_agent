import { describe, expect, it, vi, beforeEach, afterEach } from "vitest";
import { renderHook, act, waitFor } from "@testing-library/react";
import { useWidgetWs } from "@/hooks/use-widget-ws";

class MockWs {
  static instance: MockWs | null = null;
  onopen: ((e: Event) => void) | null = null;
  onmessage: ((e: MessageEvent) => void) | null = null;
  onclose: ((e: CloseEvent) => void) | null = null;
  onerror: ((e: Event) => void) | null = null;
  readyState = 0;
  sent: string[] = [];
  constructor(public url: string) {
    MockWs.instance = this;
  }
  send(data: string) {
    this.sent.push(data);
  }
  close() {
    this.readyState = 3;
    this.onclose?.(new CloseEvent("close"));
  }
}

describe("useWidgetWs", () => {
  beforeEach(() => {
    vi.stubGlobal("WebSocket", MockWs);
    MockWs.instance = null;
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("reports status=connecting before ready, ready after handshake", async () => {
    const { result } = renderHook(() =>
      useWidgetWs({ url: "ws://test/widget/ws" }),
    );
    expect(result.current.status).toBe("connecting");

    act(() => {
      MockWs.instance!.readyState = 1;
      MockWs.instance!.onopen?.(new Event("open"));
      MockWs.instance!.onmessage?.(
        new MessageEvent("message", {
          data: JSON.stringify({ type: "ready", session_uuid: "sess-1" }),
        }),
      );
    });
    await waitFor(() => {
      expect(result.current.status).toBe("ready");
    });
    expect(result.current.sessionUuid).toBe("sess-1");
  });

  it("appends agent messages when server emits replies", async () => {
    const { result } = renderHook(() =>
      useWidgetWs({ url: "ws://test/widget/ws" }),
    );

    act(() => {
      MockWs.instance!.readyState = 1;
      MockWs.instance!.onopen?.(new Event("open"));
      MockWs.instance!.onmessage?.(
        new MessageEvent("message", {
          data: JSON.stringify({ type: "ready", session_uuid: "s" }),
        }),
      );
      MockWs.instance!.onmessage?.(
        new MessageEvent("message", {
          data: JSON.stringify({ type: "reply", text: "hello" }),
        }),
      );
    });
    await waitFor(() => {
      expect(result.current.messages.at(-1)).toMatchObject({
        role: "agent",
        text: "hello",
      });
    });
  });

  it("surfaces server errors as error messages", async () => {
    const { result } = renderHook(() =>
      useWidgetWs({ url: "ws://test/widget/ws" }),
    );
    act(() => {
      MockWs.instance!.readyState = 1;
      MockWs.instance!.onopen?.(new Event("open"));
      MockWs.instance!.onmessage?.(
        new MessageEvent("message", {
          data: JSON.stringify({ type: "ready", session_uuid: "s" }),
        }),
      );
      MockWs.instance!.onmessage?.(
        new MessageEvent("message", {
          data: JSON.stringify({
            type: "error",
            code: "rate_limited",
            text: "slow down",
          }),
        }),
      );
    });
    await waitFor(() => {
      expect(result.current.messages.at(-1)).toMatchObject({
        role: "error",
        text: "slow down",
        code: "rate_limited",
      });
    });
  });

  it("pushLocalUserMessage appends to the message list", async () => {
    const { result } = renderHook(() =>
      useWidgetWs({ url: "ws://test/widget/ws" }),
    );
    act(() => {
      result.current.pushLocalUserMessage("hi there");
    });
    await waitFor(() => {
      expect(result.current.messages.at(-1)).toMatchObject({
        role: "user",
        text: "hi there",
      });
    });
  });
});
