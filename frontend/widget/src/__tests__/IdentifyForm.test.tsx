import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { IdentifyForm } from "@/components/IdentifyForm";

describe("IdentifyForm", () => {
  it("accepts a valid E.164 phone", async () => {
    const onIdentify = vi.fn();
    render(<IdentifyForm onIdentify={onIdentify} />);
    await userEvent.type(
      screen.getByRole("textbox", { name: /phone/i }),
      "+919876543210",
    );
    await userEvent.click(screen.getByRole("button", { name: /save/i }));
    expect(onIdentify).toHaveBeenCalledWith("+919876543210");
  });

  it("shows an accessible alert on bad phone and does not submit", async () => {
    const onIdentify = vi.fn();
    render(<IdentifyForm onIdentify={onIdentify} />);
    await userEvent.type(
      screen.getByRole("textbox", { name: /phone/i }),
      "abc",
    );
    await userEvent.click(screen.getByRole("button", { name: /save/i }));
    expect(onIdentify).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent(/valid phone/i);
  });

  it("sets aria-invalid on the input when error is shown", async () => {
    render(<IdentifyForm onIdentify={() => {}} />);
    await userEvent.type(
      screen.getByRole("textbox", { name: /phone/i }),
      "abc",
    );
    await userEvent.click(screen.getByRole("button", { name: /save/i }));
    expect(screen.getByRole("textbox", { name: /phone/i })).toHaveAttribute(
      "aria-invalid",
      "true",
    );
  });
});
