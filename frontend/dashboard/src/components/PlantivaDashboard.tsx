import { useCallback, useEffect, useState } from "react";
import {
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from "@/components/ui/tabs";
import { Button } from "@/components/ui/button";
import { LoginForm } from "@/components/LoginForm";
import { OpsTab } from "@/components/OpsTab";
import { CustomersTab } from "@/components/CustomersTab";
import { AUTH_FAILED_EVENT } from "@/lib/api";
import { clearStaffCredentials, isAuthenticated } from "@/lib/auth";

type TabValue = "ops" | "customers";

function readTabFromURL(): TabValue {
  if (typeof window === "undefined") return "ops";
  const value = new URLSearchParams(window.location.search).get("tab");
  return value === "customers" ? "customers" : "ops";
}

function writeTabToURL(tab: TabValue): void {
  if (typeof window === "undefined") return;
  const url = new URL(window.location.href);
  url.searchParams.set("tab", tab);
  window.history.replaceState(null, "", url.toString());
}

export function PlantivaDashboard() {
  const [authenticated, setAuthenticated] = useState<boolean>(() =>
    isAuthenticated(),
  );
  const [tab, setTab] = useState<TabValue>(() => readTabFromURL());

  // React to 401 dispatched by the API client.
  useEffect(() => {
    function onAuthFail() {
      setAuthenticated(false);
    }
    window.addEventListener(AUTH_FAILED_EVENT, onAuthFail);
    return () => {
      window.removeEventListener(AUTH_FAILED_EVENT, onAuthFail);
    };
  }, []);

  const handleTabChange = useCallback((next: string) => {
    const value = next === "customers" ? "customers" : "ops";
    setTab(value);
    writeTabToURL(value);
  }, []);

  const handleSignOut = useCallback(() => {
    clearStaffCredentials();
    setAuthenticated(false);
  }, []);

  if (!authenticated) {
    return <LoginForm onAuthenticated={() => { setAuthenticated(true); }} />;
  }

  return (
    <div className="mx-auto flex min-h-screen max-w-6xl flex-col gap-6 p-6">
      <header className="flex items-center justify-between">
        <h1 className="text-lg font-semibold text-[--color-plantiva-ink]">
          Plantiva — Staff
        </h1>
        <Button variant="ghost" size="sm" onClick={handleSignOut}>
          Sign out
        </Button>
      </header>
      <Tabs value={tab} onValueChange={handleTabChange}>
        <TabsList aria-label="Dashboard sections">
          <TabsTrigger value="ops">Operations</TabsTrigger>
          <TabsTrigger value="customers">Customers</TabsTrigger>
        </TabsList>
        <TabsContent value="ops">
          <OpsTab />
        </TabsContent>
        <TabsContent value="customers">
          <CustomersTab />
        </TabsContent>
      </Tabs>
    </div>
  );
}
