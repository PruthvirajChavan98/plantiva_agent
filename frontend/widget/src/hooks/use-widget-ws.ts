import { useCallback, useEffect, useRef, useState } from "react";
import { WidgetWsClient } from "@/lib/ws-client";
import type { WidgetInbound, WidgetOutbound } from "@/lib/protocol";

export type Message =
  | { role: "user"; text: string; id: string }
  | { role: "agent"; text: string; id: string }
  | { role: "error"; text: string; code?: string; id: string };

export type WsStatus = "connecting" | "ready" | "reconnecting" | "gave_up";

export type UseWidgetWsOptions = { url: string };

export type UseWidgetWsReturn = {
  status: WsStatus;
  sessionUuid: string | null;
  messages: Message[];
  send: (frame: WidgetInbound) => void;
  pushLocalUserMessage: (text: string) => void;
};

/**
 * React adapter around `WidgetWsClient`. Owns connection lifecycle:
 * opens on mount, closes on unmount. Exposes a simple command surface
 * (`send`, `pushLocalUserMessage`) plus a derived `status` the UI can
 * render without leaking protocol details.
 */
export function useWidgetWs(options: UseWidgetWsOptions): UseWidgetWsReturn {
  const [status, setStatus] = useState<WsStatus>("connecting");
  const [sessionUuid, setSessionUuid] = useState<string | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const clientRef = useRef<WidgetWsClient | null>(null);

  useEffect(() => {
    const client = new WidgetWsClient({
      url: options.url,
      onReady: (uuid) => {
        setSessionUuid(uuid);
        setStatus("ready");
      },
      onFrame: (frame: WidgetOutbound) => {
        if (frame.type === "reply") {
          setMessages((m) => [
            ...m,
            { role: "agent", text: frame.text, id: crypto.randomUUID() },
          ]);
        } else if (frame.type === "error") {
          setMessages((m) => [
            ...m,
            {
              role: "error",
              text: frame.text,
              code: frame.code,
              id: crypto.randomUUID(),
            },
          ]);
        }
      },
      onClose: () => {
        setStatus((s) => (s === "connecting" ? s : "reconnecting"));
      },
      onGiveUp: () => {
        setStatus("gave_up");
      },
    });
    clientRef.current = client;
    client.connect();
    return () => {
      client.close();
    };
  }, [options.url]);

  const send = useCallback((frame: WidgetInbound) => {
    clientRef.current?.send(frame);
  }, []);

  const pushLocalUserMessage = useCallback((text: string) => {
    setMessages((m) => [
      ...m,
      { role: "user", text, id: crypto.randomUUID() },
    ]);
  }, []);

  return { status, sessionUuid, messages, send, pushLocalUserMessage };
}
