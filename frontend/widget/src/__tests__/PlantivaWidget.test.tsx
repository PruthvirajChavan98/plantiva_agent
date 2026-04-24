import { describe, expect, it, vi, beforeEach, afterEach } from "vitest";
import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { PlantivaWidget } from "@/components/PlantivaWidget";

class MockWs {
  static instance: MockWs | null = null;
  onopen: ((e: Event) => void) | null = null;
  onmessage: ((e: MessageEvent) => void) | null = null;
  onclose: ((e: CloseEvent) => void) | null = null;
  readyState = 0;
  constructor() {
    MockWs.instance = this;
  }
  send() {}
  close() {}
}

describe("PlantivaWidget", () => {
  beforeEach(() => {
    vi.stubGlobal("WebSocket", MockWs);
    MockWs.instance = null;
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("renders the toggle button initially (panel closed)", () => {
    render(<PlantivaWidget baseUrl="http://t" wsUrl="ws://t/widget/ws" />);
    expect(
      screen.getByRole("button", { name: /chat with plantiva/i }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("opens and closes the panel via toggle + close button", async () => {
    render(<PlantivaWidget baseUrl="http://t" wsUrl="ws://t/widget/ws" />);
    await userEvent.click(screen.getByRole("button", { name: /chat with plantiva/i }));
    const dialog = screen.getByRole("dialog", { name: /plantiva chat/i });
    expect(dialog).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /close chat/i }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("renders the connection status inside the panel after ready", async () => {
    render(<PlantivaWidget baseUrl="http://t" wsUrl="ws://t/widget/ws" />);
    await userEvent.click(screen.getByRole("button", { name: /chat with plantiva/i }));
    act(() => {
      MockWs.instance!.readyState = 1;
      MockWs.instance!.onopen?.(new Event("open"));
      MockWs.instance!.onmessage?.(
        new MessageEvent("message", {
          data: JSON.stringify({ type: "ready", session_uuid: "s" }),
        }),
      );
    });
    expect(screen.getByTestId("connection-status")).toHaveTextContent("Online");
  });
});
