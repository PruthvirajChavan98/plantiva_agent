import { describe, expect, it, beforeEach, vi } from "vitest";
import {
  getPersistedSession,
  persistSession,
  clearSession,
} from "@/lib/session";

describe("session persistence", () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
  });

  it("returns null when nothing is persisted", () => {
    expect(getPersistedSession()).toBeNull();
  });

  it("round-trips a session uuid via localStorage", () => {
    persistSession("abc-123");
    expect(getPersistedSession()).toBe("abc-123");
  });

  it("falls back to sessionStorage if localStorage.setItem throws", () => {
    const spy = vi
      .spyOn(Storage.prototype, "setItem")
      .mockImplementationOnce(() => {
        throw new Error("quota exceeded");
      });
    persistSession("def-456");
    spy.mockRestore();
    expect(sessionStorage.getItem("plantiva_session_uuid")).toBe("def-456");
  });

  it("falls back to sessionStorage for reads if localStorage is empty", () => {
    sessionStorage.setItem("plantiva_session_uuid", "from-session");
    expect(getPersistedSession()).toBe("from-session");
  });

  it("clearSession removes from both stores", () => {
    localStorage.setItem("plantiva_session_uuid", "x");
    sessionStorage.setItem("plantiva_session_uuid", "y");
    clearSession();
    expect(localStorage.getItem("plantiva_session_uuid")).toBeNull();
    expect(sessionStorage.getItem("plantiva_session_uuid")).toBeNull();
  });
});
