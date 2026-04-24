import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { PlantivaDashboard } from "@/components/PlantivaDashboard";
import { saveStaffCredentials } from "@/lib/auth";

function renderDashboard() {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={qc}>
      <PlantivaDashboard />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  sessionStorage.clear();
  // Route-aware mock: orders endpoints return an orders shape;
  // customers endpoints return a paginated customer list shape. A
  // single blanket response caused one of the two tabs to crash on
  // shape mismatch during the sign-out test's final re-render.
  vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
    const url = typeof input === "string" ? input : (input as Request).url;
    if (url.includes("/staff/customers")) {
      return Promise.resolve(
        new Response(
          JSON.stringify({
            ok: true,
            data: { total: 0, page: 1, page_size: 25, rows: [] },
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      );
    }
    return Promise.resolve(
      new Response(
        JSON.stringify({
          ok: true,
          data: { date: "2026-04-21", orders: [] },
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );
  });
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("PlantivaDashboard", () => {
  it("renders the login form when no session is stored", () => {
    renderDashboard();
    expect(screen.getByRole("heading", { name: /staff sign-in/i })).toBeInTheDocument();
  });

  it("renders the tabs when a session is stored", () => {
    saveStaffCredentials("alice", "pw");
    renderDashboard();
    expect(screen.getByRole("tab", { name: /operations/i })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /customers/i })).toBeInTheDocument();
  });

  it("switches to customers tab and syncs to URL", async () => {
    saveStaffCredentials("alice", "pw");
    renderDashboard();
    await userEvent.click(screen.getByRole("tab", { name: /customers/i }));
    expect(window.location.search).toContain("tab=customers");
  });

  it("signs out clears credentials and returns to login", async () => {
    saveStaffCredentials("alice", "pw");
    renderDashboard();
    await userEvent.click(screen.getByRole("button", { name: /sign out/i }));
    expect(screen.getByRole("heading", { name: /staff sign-in/i })).toBeInTheDocument();
    expect(sessionStorage.getItem("plantiva_staff_basic_b64")).toBeNull();
  });
});
