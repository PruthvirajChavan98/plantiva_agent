import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  AUTH_FAILED_EVENT,
  StaffApiError,
  getCustomerDetail,
  listCustomers,
  listOrdersByDate,
  probeCredentials,
  updateOrderStatus,
} from "@/lib/api";
import { saveStaffCredentials } from "@/lib/auth";

function mockFetch(response: Response) {
  const spy = vi.spyOn(globalThis, "fetch").mockResolvedValue(response);
  return spy;
}

function okEnvelope(body: unknown): Response {
  return new Response(JSON.stringify({ ok: true, data: body }), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });
}

function errEnvelope(message: string): Response {
  return new Response(JSON.stringify({ ok: false, error: message }), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });
}

beforeEach(() => {
  sessionStorage.clear();
  saveStaffCredentials("alice", "pw");
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("api client", () => {
  it("sends Basic auth header from sessionStorage", async () => {
    const spy = mockFetch(okEnvelope({ date: "2026-04-21", orders: [] }));
    await listOrdersByDate({ date: "2026-04-21" });
    const init = spy.mock.calls[0][1] as RequestInit;
    const headers = init.headers as Headers;
    expect(headers.get("Authorization")).toBe(`Basic ${btoa("alice:pw")}`);
  });

  it("throws StaffApiError on business envelope error", async () => {
    mockFetch(errEnvelope("unknown status"));
    await expect(
      listOrdersByDate({ date: "2026-04-21", statuses: "bogus" }),
    ).rejects.toBeInstanceOf(StaffApiError);
  });

  it("dispatches auth-failed event on 401 and clears session", async () => {
    mockFetch(new Response("", { status: 401 }));
    const listener = vi.fn();
    window.addEventListener(AUTH_FAILED_EVENT, listener);
    await expect(listOrdersByDate({ date: "2026-04-21" })).rejects.toMatchObject({
      status: 401,
    });
    expect(listener).toHaveBeenCalledOnce();
    expect(sessionStorage.getItem("plantiva_staff_basic_b64")).toBeNull();
    window.removeEventListener(AUTH_FAILED_EVENT, listener);
  });

  it("PATCHes order status with JSON body", async () => {
    const spy = mockFetch(
      okEnvelope({
        order_id: "PLT-00001",
        status: "packed",
        previous_status: "confirmed",
      }),
    );
    const result = await updateOrderStatus("PLT-00001", "packed");
    const init = spy.mock.calls[0][1] as RequestInit;
    expect(init.method).toBe("PATCH");
    expect(init.body).toBe(JSON.stringify({ status: "packed" }));
    expect(result.status).toBe("packed");
  });

  it("sanitises unknown sort key before sending", async () => {
    const spy = mockFetch(okEnvelope({ total: 0, page: 1, page_size: 50, rows: [] }));
    await listCustomers({ sort: "DROP TABLE customers" });
    const url = spy.mock.calls[0][0] as string;
    // Unknown sort key → dropped at the client allow-list before the
    // request ever hits the server. Backend would reject too.
    expect(url).not.toContain("DROP");
    expect(url).not.toContain("sort=");
  });

  it("probeCredentials throws on 401", async () => {
    mockFetch(new Response("", { status: 401 }));
    await expect(probeCredentials("alice", "wrong")).rejects.toMatchObject({
      status: 401,
    });
  });

  it("probeCredentials succeeds on 200", async () => {
    mockFetch(okEnvelope({ date: "1970-01-01", orders: [] }));
    await expect(probeCredentials("alice", "pw")).resolves.toBeUndefined();
  });

  it("getCustomerDetail uses UUID in path", async () => {
    const spy = mockFetch(
      okEnvelope({
        id: "abc",
        phone: "+91",
        name: null,
        order_count: 0,
        lifetime_value: "0.00",
        first_order_at: null,
        last_order_at: null,
        crm_status: "new",
        crm_recomputed_at: null,
        acquisition_channel: null,
        preferred_products: [],
        orders: [],
      }),
    );
    await getCustomerDetail("abc-123");
    expect(spy.mock.calls[0][0]).toBe("/staff/customers/abc-123");
  });
});
