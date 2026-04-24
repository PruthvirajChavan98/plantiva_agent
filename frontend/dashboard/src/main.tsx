import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { PlantivaDashboard } from "@/components/PlantivaDashboard";
import "@/styles/globals.css";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      // Auth failures surface through StaffApiError → the API client
      // clears the session and dispatches AUTH_FAILED_EVENT. Retrying
      // on 401 would just burn cycles and re-trigger the redirect.
      retry: (failureCount, error) => {
        if (
          error instanceof Error &&
          error.name === "StaffApiError" &&
          "status" in error &&
          (error as { status: number }).status === 401
        ) {
          return false;
        }
        return failureCount < 1;
      },
      staleTime: 5_000,
      refetchOnWindowFocus: true,
    },
  },
});

function mount() {
  const container = document.getElementById("plantiva-dashboard-root");
  if (!container) return;
  createRoot(container).render(
    <StrictMode>
      <QueryClientProvider client={queryClient}>
        <PlantivaDashboard />
      </QueryClientProvider>
    </StrictMode>,
  );
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", mount);
} else {
  mount();
}
