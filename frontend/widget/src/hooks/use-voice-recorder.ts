import { useCallback, useRef, useState } from "react";

/**
 * Feature-detect the MediaRecorder + getUserMedia combination. Older
 * Safari and in-app webviews lack `MediaRecorder`; the UI uses this
 * flag to hide the mic button instead of surfacing a broken feature.
 */
function detectMicSupport(): boolean {
  if (typeof navigator === "undefined") return false;
  if (typeof MediaRecorder === "undefined") return false;
  // `navigator.mediaDevices` is typed non-nullable by the DOM lib but
  // is actually undefined in older Safari + some in-app webviews, so
  // probe via indexed access to keep the check honest at runtime.
  const md = (navigator as unknown as Record<string, unknown>).mediaDevices as
    | MediaDevices
    | undefined;
  if (!md) return false;
  return typeof md.getUserMedia === "function";
}

export const MIC_SUPPORTED = detectMicSupport();

export type UseVoiceRecorderReturn = {
  recording: boolean;
  start: () => Promise<void>;
  stop: () => void;
};

/**
 * Wrap `MediaRecorder` in a React hook that:
 *   - Prefers `audio/webm` (Chrome, Firefox), falls back to `audio/mp4`
 *     (Safari 14.1+) then browser default.
 *   - Stops all audio tracks on `stop()` so the browser mic indicator
 *     turns off immediately.
 *   - Calls `onBlob(blob, mime)` exactly once per recording.
 */
export function useVoiceRecorder(
  onBlob: (blob: Blob, mime: string) => void,
): UseVoiceRecorderReturn {
  const recorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const [recording, setRecording] = useState(false);

  const start = useCallback(async () => {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const mime = MediaRecorder.isTypeSupported("audio/webm")
      ? "audio/webm"
      : MediaRecorder.isTypeSupported("audio/mp4")
        ? "audio/mp4"
        : "";
    const recorder = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined);
    chunksRef.current = [];
    recorder.ondataavailable = (e) => {
      if (e.data.size > 0) chunksRef.current.push(e.data);
    };
    recorder.onstop = () => {
      const finalMime = recorder.mimeType || "audio/webm";
      const blob = new Blob(chunksRef.current, { type: finalMime });
      stream.getTracks().forEach((t) => {
        t.stop();
      });
      onBlob(blob, finalMime);
      setRecording(false);
    };
    recorderRef.current = recorder;
    recorder.start();
    setRecording(true);
  }, [onBlob]);

  const stop = useCallback(() => {
    if (recorderRef.current && recorderRef.current.state !== "inactive") {
      recorderRef.current.stop();
    }
  }, []);

  return { recording, start, stop };
}
