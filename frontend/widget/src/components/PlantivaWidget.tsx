import { useCallback, useEffect, useState } from "react";
import { X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { ConnectionStatus } from "@/components/ConnectionStatus";
import { MessageList } from "@/components/MessageList";
import { Composer } from "@/components/Composer";
import { IdentifyForm } from "@/components/IdentifyForm";
import { useWidgetWs } from "@/hooks/use-widget-ws";
import { MIC_SUPPORTED } from "@/hooks/use-voice-recorder";
import { uploadAudio, AudioUploadError } from "@/lib/audio-client";

export type PlantivaWidgetProps = {
  baseUrl: string;
  wsUrl: string;
};

export function PlantivaWidget({ baseUrl, wsUrl }: PlantivaWidgetProps) {
  const [open, setOpen] = useState(false);
  const { status, sessionUuid, messages, send, pushLocalUserMessage } =
    useWidgetWs({ url: wsUrl });

  // Focus the panel when it opens (accessibility: screen-reader target).
  useEffect(() => {
    if (open) {
      const el = document.getElementById("plantiva-panel");
      el?.focus();
    }
  }, [open]);

  const handleSendText = useCallback(
    (text: string) => {
      pushLocalUserMessage(text);
      send({ type: "chat", text });
    },
    [pushLocalUserMessage, send],
  );

  const handleBlob = useCallback(
    async (blob: Blob, mime: string) => {
      if (!sessionUuid) return;
      try {
        const result = await uploadAudio({
          baseUrl,
          sessionUuid,
          blob,
          filename: `voice.${mime.includes("mp4") ? "mp4" : "webm"}`,
        });
        if (result.transcript) {
          pushLocalUserMessage(result.transcript);
          send({
            type: "audio_transcript",
            text: result.transcript,
            language: result.language,
          });
        } else {
          pushLocalUserMessage(
            "Sorry, I couldn't hear that clearly. Could you type instead?",
          );
        }
      } catch (err) {
        const status413 =
          err instanceof AudioUploadError ? err.status === 413 : false;
        pushLocalUserMessage(
          status413
            ? "That clip was too long; please keep it under 25 MB."
            : "Couldn't transcribe that audio. Please try again.",
        );
      }
    },
    [baseUrl, pushLocalUserMessage, send, sessionUuid],
  );

  return (
    <div className="plantiva-widget fixed right-6 bottom-6 z-[2147483600] flex flex-col gap-2">
      {!open && (
        <Button
          aria-expanded={open}
          aria-controls="plantiva-panel"
          onClick={() => {
            setOpen(true);
          }}
        >
          Chat with Plantiva
        </Button>
      )}
      {open && (
        <div
          id="plantiva-panel"
          role="dialog"
          aria-label="Plantiva chat"
          tabIndex={-1}
          className="flex min-h-[400px] w-[360px] max-w-[calc(100vw-2rem)] flex-col overflow-hidden rounded-[--radius-panel] bg-white shadow-[--shadow-panel] outline-none"
        >
          <header className="flex items-center justify-between bg-[--color-plantiva-primary] px-4 py-3 text-white">
            <div className="flex flex-col">
              <span className="font-bold">Plantiva</span>
              <ConnectionStatus status={status} />
            </div>
            <Button
              variant="ghost"
              size="icon"
              aria-label="Close chat"
              onClick={() => {
                setOpen(false);
              }}
              className="text-white hover:bg-white/10"
            >
              <X aria-hidden />
            </Button>
          </header>
          <MessageList messages={messages} />
          <IdentifyForm
            onIdentify={(phone) => {
              send({ type: "identify", phone });
            }}
          />
          <Composer
            onSend={handleSendText}
            onRecordBlob={(blob, mime) => {
              void handleBlob(blob, mime);
            }}
            micSupported={MIC_SUPPORTED}
            disabled={status !== "ready"}
          />
        </div>
      )}
    </div>
  );
}
