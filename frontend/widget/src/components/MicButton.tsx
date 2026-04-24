import { Mic, Square } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useVoiceRecorder } from "@/hooks/use-voice-recorder";

export function MicButton({
  onRecordBlob,
}: {
  onRecordBlob: (blob: Blob, mime: string) => void;
}) {
  const { recording, start, stop } = useVoiceRecorder(onRecordBlob);
  return (
    <Button
      variant={recording ? "danger" : "default"}
      size="icon"
      aria-label={recording ? "Stop recording" : "Record voice message"}
      aria-pressed={recording}
      onClick={() => {
        if (recording) {
          stop();
        } else {
          void start();
        }
      }}
    >
      {recording ? <Square aria-hidden /> : <Mic aria-hidden />}
    </Button>
  );
}
