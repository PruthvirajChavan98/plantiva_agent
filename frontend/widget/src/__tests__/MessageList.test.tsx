import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { MessageList } from "@/components/MessageList";
import type { Message } from "@/hooks/use-widget-ws";

describe("MessageList", () => {
  it("exposes role=log for screen readers", () => {
    const msgs: Message[] = [{ role: "user", text: "hi", id: "1" }];
    render(<MessageList messages={msgs} />);
    expect(screen.getByRole("log")).toBeInTheDocument();
  });

  it("renders user and agent bubbles with distinct data-role", () => {
    const msgs: Message[] = [
      { role: "user", text: "a", id: "1" },
      { role: "agent", text: "b", id: "2" },
    ];
    render(<MessageList messages={msgs} />);
    const bubbles = screen.getAllByTestId("message-bubble");
    expect(bubbles).toHaveLength(2);
    expect(bubbles[0]).toHaveAttribute("data-role", "user");
    expect(bubbles[1]).toHaveAttribute("data-role", "agent");
  });

  it("renders an error bubble with role=alert", () => {
    const msgs: Message[] = [
      { role: "error", text: "rate limited", code: "rate_limited", id: "3" },
    ];
    render(<MessageList messages={msgs} />);
    expect(screen.getByRole("alert")).toHaveTextContent("rate limited");
  });
});
