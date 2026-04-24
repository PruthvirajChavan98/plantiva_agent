import { useState, type KeyboardEvent } from "react";
import { Send } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { MicButton } from "@/components/MicButton";

export type ComposerProps = {
  onSend: (text: string) => void;
  onRecordBlob: (blob: Blob, mime: string) => void;
  micSupported: boolean;
  disabled?: boolean;
};

export function Composer({
  onSend,
  onRecordBlob,
  micSupported,
  disabled,
}: ComposerProps) {
  const [value, setValue] = useState("");

  const submit = () => {
    const trimmed = value.trim();
    if (!trimmed) return;
    onSend(trimmed);
    setValue("");
  };

  const onKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      submit();
    }
  };

  return (
    <div className="flex gap-1.5 border-t border-[--color-plantiva-agent-border] bg-white p-2.5">
      <Input
        aria-label="Message"
        placeholder="Type a message…"
        value={value}
        onChange={(e) => {
          setValue(e.target.value);
        }}
        onKeyDown={onKeyDown}
        disabled={disabled}
      />
      {micSupported ? <MicButton onRecordBlob={onRecordBlob} /> : null}
      <Button
        size="icon"
        aria-label="Send message"
        onClick={submit}
        disabled={disabled ?? value.trim().length === 0}
      >
        <Send aria-hidden />
      </Button>
    </div>
  );
}
