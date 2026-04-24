import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Composer } from "@/components/Composer";

describe("Composer", () => {
  it("submits on Enter and clears input", async () => {
    const onSend = vi.fn();
    render(
      <Composer
        onSend={onSend}
        onRecordBlob={() => {}}
        micSupported={false}
      />,
    );
    const input = screen.getByRole("textbox", { name: /message/i });
    await userEvent.type(input, "hi{Enter}");
    expect(onSend).toHaveBeenCalledWith("hi");
    expect(input).toHaveValue("");
  });

  it("does not submit empty input", async () => {
    const onSend = vi.fn();
    render(
      <Composer
        onSend={onSend}
        onRecordBlob={() => {}}
        micSupported={false}
      />,
    );
    await userEvent.type(
      screen.getByRole("textbox", { name: /message/i }),
      "{Enter}",
    );
    expect(onSend).not.toHaveBeenCalled();
  });

  it("omits the mic button when micSupported=false", () => {
    render(
      <Composer
        onSend={() => {}}
        onRecordBlob={() => {}}
        micSupported={false}
      />,
    );
    expect(
      screen.queryByRole("button", { name: /record/i }),
    ).not.toBeInTheDocument();
  });

  it("disables send button when input is empty", () => {
    render(
      <Composer
        onSend={() => {}}
        onRecordBlob={() => {}}
        micSupported={false}
      />,
    );
    expect(screen.getByRole("button", { name: /send/i })).toBeDisabled();
  });
});
