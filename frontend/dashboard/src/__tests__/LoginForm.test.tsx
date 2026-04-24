import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { LoginForm } from "@/components/LoginForm";

beforeEach(() => {
  sessionStorage.clear();
});
afterEach(() => {
  vi.restoreAllMocks();
});

function mockFetch(response: Response) {
  return vi.spyOn(globalThis, "fetch").mockResolvedValue(response);
}

describe("LoginForm", () => {
  it("calls onAuthenticated and persists credentials on 200", async () => {
    mockFetch(new Response("{}", { status: 200 }));
    const onAuth = vi.fn();
    render(<LoginForm onAuthenticated={onAuth} />);
    await userEvent.type(
      screen.getByLabelText(/username/i),
      "alice",
    );
    await userEvent.type(
      screen.getByLabelText(/password/i),
      "alice-pw",
    );
    await userEvent.click(screen.getByRole("button", { name: /sign in/i }));
    await waitFor(() => { expect(onAuth).toHaveBeenCalledOnce(); });
    expect(sessionStorage.getItem("plantiva_staff_basic_b64")).toBe(
      btoa("alice:alice-pw"),
    );
  });

  it("shows a visible error on 401", async () => {
    mockFetch(new Response("", { status: 401 }));
    const onAuth = vi.fn();
    render(<LoginForm onAuthenticated={onAuth} />);
    await userEvent.type(screen.getByLabelText(/username/i), "mallory");
    await userEvent.type(screen.getByLabelText(/password/i), "nope");
    await userEvent.click(screen.getByRole("button", { name: /sign in/i }));
    expect(
      await screen.findByRole("alert"),
    ).toHaveTextContent(/invalid username or password/i);
    expect(onAuth).not.toHaveBeenCalled();
    expect(sessionStorage.getItem("plantiva_staff_basic_b64")).toBeNull();
  });

  it("disables the submit button while empty", () => {
    render(<LoginForm onAuthenticated={vi.fn()} />);
    expect(
      screen.getByRole("button", { name: /sign in/i }),
    ).toBeDisabled();
  });
});
