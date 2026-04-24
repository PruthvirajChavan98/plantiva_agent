import type { Message as Msg } from "@/hooks/use-widget-ws";
import { cn } from "@/lib/cn";

export function Message({ message }: { message: Msg }) {
  if (message.role === "error") {
    return (
      <div
        role="alert"
        aria-live="assertive"
        data-testid="message-bubble"
        data-role="error"
        className="self-center rounded-md bg-[--color-plantiva-error-bg] px-3 py-1 text-xs text-[--color-plantiva-error]"
      >
        {message.text}
      </div>
    );
  }
  const isUser = message.role === "user";
  return (
    <div
      data-testid="message-bubble"
      data-role={message.role}
      className={cn(
        "max-w-[85%] rounded-[--radius-bubble] px-3 py-2 text-sm leading-snug",
        isUser
          ? "self-end bg-[--color-plantiva-user-bubble] text-[--color-plantiva-user-ink]"
          : "self-start border border-[--color-plantiva-agent-border] bg-[--color-plantiva-agent-bubble]",
      )}
    >
      {message.text}
    </div>
  );
}
