import { useState, type SyntheticEvent } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { probeCredentials, StaffApiError } from "@/lib/api";
import { saveStaffCredentials } from "@/lib/auth";

export interface LoginFormProps {
  onAuthenticated: () => void;
}

export function LoginForm({ onAuthenticated }: LoginFormProps) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(event: SyntheticEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    if (!username.trim() || !password) return;
    setError(null);
    setSubmitting(true);
    try {
      await probeCredentials(username, password);
      saveStaffCredentials(username, password);
      onAuthenticated();
    } catch (err) {
      const message =
        err instanceof StaffApiError && err.status === 401
          ? "Invalid username or password."
          : "Could not reach the server. Please try again.";
      setError(message);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="mx-auto mt-24 w-full max-w-sm rounded-[--radius-panel] border border-[--color-plantiva-border] bg-white p-8 shadow-[--shadow-panel]">
      <h1 className="text-lg font-semibold text-[--color-plantiva-ink]">
        Plantiva — Staff sign-in
      </h1>
      <p className="mt-1 text-sm text-[--color-plantiva-ink-muted]">
        Your session ends when you close the tab.
      </p>
      <form
        className="mt-6 flex flex-col gap-3"
        onSubmit={(e) => {
          void handleSubmit(e);
        }}
      >
        <label
          htmlFor="staff-username"
          className="flex flex-col gap-1 text-xs text-[--color-plantiva-ink-muted]"
        >
          Username
          <Input
            id="staff-username"
            autoComplete="username"
            value={username}
            onChange={(e) => {
              setUsername(e.target.value);
            }}
            disabled={submitting}
            required
          />
        </label>
        <label
          htmlFor="staff-password"
          className="flex flex-col gap-1 text-xs text-[--color-plantiva-ink-muted]"
        >
          Password
          <Input
            id="staff-password"
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => {
              setPassword(e.target.value);
            }}
            disabled={submitting}
            required
          />
        </label>
        {error !== null ? (
          <p role="alert" className="text-sm text-[--color-plantiva-danger]">
            {error}
          </p>
        ) : null}
        <Button
          type="submit"
          disabled={submitting || !username.trim() || !password}
          className="mt-2"
        >
          {submitting ? "Signing in…" : "Sign in"}
        </Button>
      </form>
    </main>
  );
}
