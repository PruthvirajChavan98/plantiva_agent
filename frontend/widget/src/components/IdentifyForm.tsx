import { useId, useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

const E164 = /^\+?[1-9]\d{6,14}$/;

export function IdentifyForm({
  onIdentify,
}: {
  onIdentify: (phone: string) => void;
}) {
  const inputId = useId();
  const errorId = useId();
  const [value, setValue] = useState("");
  const [error, setError] = useState<string | null>(null);

  const submit = () => {
    const trimmed = value.trim();
    if (!E164.test(trimmed)) {
      setError("Enter a valid phone number (e.g. +919876543210)");
      return;
    }
    setError(null);
    onIdentify(trimmed);
    setValue("");
  };

  return (
    <div className="border-t border-[--color-plantiva-agent-border] bg-white p-2.5">
      <label className="text-xs text-neutral-600" htmlFor={inputId}>
        Phone (optional)
      </label>
      <div className="mt-1 flex gap-1.5">
        <Input
          id={inputId}
          type="tel"
          inputMode="tel"
          aria-invalid={error !== null}
          aria-describedby={error ? errorId : undefined}
          placeholder="+91…"
          value={value}
          onChange={(e) => {
            setValue(e.target.value);
          }}
        />
        <Button size="sm" onClick={submit}>
          Save
        </Button>
      </div>
      {error ? (
        <p
          id={errorId}
          role="alert"
          className="mt-1 text-xs text-[--color-plantiva-error]"
        >
          {error}
        </p>
      ) : null}
    </div>
  );
}
