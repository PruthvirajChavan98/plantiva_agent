import { describe, expect, it } from "vitest";
import {
  isReadyFrame,
  isReplyFrame,
  isAckFrame,
  isErrorFrame,
  parseOutbound,
} from "@/lib/protocol";

describe("protocol.parseOutbound", () => {
  it("parses ready frame", () => {
    const frame = parseOutbound({ type: "ready", session_uuid: "abc-123" });
    expect(isReadyFrame(frame)).toBe(true);
    if (isReadyFrame(frame)) expect(frame.session_uuid).toBe("abc-123");
  });

  it("parses reply frame", () => {
    const frame = parseOutbound({ type: "reply", text: "hi" });
    expect(isReplyFrame(frame)).toBe(true);
    if (isReplyFrame(frame)) expect(frame.text).toBe("hi");
  });

  it("parses ack with optional detail", () => {
    const frame = parseOutbound({
      type: "ack",
      action: "identify",
      detail: "thread_migrated",
    });
    expect(isAckFrame(frame)).toBe(true);
    if (isAckFrame(frame)) {
      expect(frame.action).toBe("identify");
      expect(frame.detail).toBe("thread_migrated");
    }
  });

  it("parses ack without detail", () => {
    const frame = parseOutbound({ type: "ack", action: "identify" });
    expect(isAckFrame(frame)).toBe(true);
    if (isAckFrame(frame)) expect(frame.detail).toBeNull();
  });

  it("parses error frame", () => {
    const frame = parseOutbound({
      type: "error",
      code: "rate_limited",
      text: "slow down",
    });
    expect(isErrorFrame(frame)).toBe(true);
    if (isErrorFrame(frame)) {
      expect(frame.code).toBe("rate_limited");
      expect(frame.text).toBe("slow down");
    }
  });

  it("throws on unknown type", () => {
    expect(() => parseOutbound({ type: "garbage" })).toThrow(/unknown frame/);
  });

  it("throws on missing type", () => {
    expect(() => parseOutbound({})).toThrow(/missing type/);
  });

  it("throws on malformed ready payload", () => {
    expect(() => parseOutbound({ type: "ready" })).toThrow(/malformed/);
  });

  it("throws on malformed reply payload", () => {
    expect(() => parseOutbound({ type: "reply" })).toThrow(/malformed/);
  });

  it("throws on non-object input", () => {
    expect(() => parseOutbound(null)).toThrow(/missing type/);
    expect(() => parseOutbound("string")).toThrow(/missing type/);
  });
});
