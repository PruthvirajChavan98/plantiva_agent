import { useEffect, useRef } from "react";
import type { Message as Msg } from "@/hooks/use-widget-ws";
import { Message } from "@/components/Message";

export function MessageList({ messages }: { messages: readonly Msg[] }) {
  const ref = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!ref.current) return;
    ref.current.scrollTop = ref.current.scrollHeight;
  }, [messages]);

  return (
    <div
      ref={ref}
      role="log"
      aria-live="polite"
      aria-relevant="additions"
      className="flex flex-1 flex-col gap-2.5 overflow-y-auto bg-neutral-50 p-4"
    >
      {messages.map((m) => (
        <Message key={m.id} message={m} />
      ))}
    </div>
  );
}
