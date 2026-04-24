import { afterEach, describe, expect, it, vi } from "vitest";
import {
  clearStaffCredentials,
  encodeBasic,
  getStaffAuthHeader,
  isAuthenticated,
  saveStaffCredentials,
} from "@/lib/auth";

afterEach(() => {
  sessionStorage.clear();
});

describe("auth storage", () => {
  it("returns null header before login", () => {
    expect(getStaffAuthHeader()).toBeNull();
    expect(isAuthenticated()).toBe(false);
  });

  it("encodes credentials as base64 Basic", () => {
    expect(encodeBasic("alice", "pw")).toBe(btoa("alice:pw"));
  });

  it("round-trips credentials via sessionStorage", () => {
    saveStaffCredentials("alice", "pw");
    expect(getStaffAuthHeader()).toBe(`Basic ${btoa("alice:pw")}`);
    expect(isAuthenticated()).toBe(true);
  });

  it("clearStaffCredentials removes the entry", () => {
    saveStaffCredentials("alice", "pw");
    clearStaffCredentials();
    expect(getStaffAuthHeader()).toBeNull();
  });

  it("fails closed when sessionStorage.setItem throws", () => {
    const spy = vi
      .spyOn(Storage.prototype, "setItem")
      .mockImplementation(() => {
        throw new Error("quota");
      });
    // should not throw — degraded to "no session"
    saveStaffCredentials("alice", "pw");
    expect(getStaffAuthHeader()).toBeNull();
    spy.mockRestore();
  });
});
