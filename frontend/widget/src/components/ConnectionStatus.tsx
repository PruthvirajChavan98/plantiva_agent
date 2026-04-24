import type { WsStatus } from "@/hooks/use-widget-ws";

const COPY: Record<WsStatus, string> = {
  connecting: "Connecting…",
  ready: "Online",
  reconnecting: "Reconnecting…",
  gave_up: "Offline — refresh to retry",
};

export function ConnectionStatus({ status }: { status: WsStatus }) {
  return (
    <span
      aria-live="polite"
      className="text-xs opacity-80"
      data-testid="connection-status"
    >
      {COPY[status]}
    </span>
  );
}
