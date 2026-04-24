import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { PlantivaWidget } from "@/components/PlantivaWidget";
import "@/styles/globals.css";

type HostConfig = { baseUrl: string; wsUrl: string };

function resolveHost(): HostConfig {
  const script = document.currentScript as HTMLScriptElement | null;
  const host = script?.dataset.plantivaHost ?? window.location.host;
  const isHttps = window.location.protocol === "https:";
  return {
    baseUrl: `${isHttps ? "https" : "http"}://${host}`,
    wsUrl: `${isHttps ? "wss" : "ws"}://${host}/widget/ws`,
  };
}

function mount(): void {
  let container = document.getElementById("plantiva-widget-root");
  if (!container) {
    container = document.createElement("div");
    container.id = "plantiva-widget-root";
    document.body.appendChild(container);
  }
  const { baseUrl, wsUrl } = resolveHost();
  createRoot(container).render(
    <StrictMode>
      <PlantivaWidget baseUrl={baseUrl} wsUrl={wsUrl} />
    </StrictMode>,
  );
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", mount);
} else {
  mount();
}
