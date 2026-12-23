import { useEffect, useRef, useState } from "react";
import type { StepProps } from "../ProjectFlow";
import { useServices, errorMessage } from "../../services";
import { Button, Notice } from "../../components/ui";
import { Progress } from "./Progress";
import { Player, useRenderUrl } from "./Review";

type Take = { blob: Blob; url: string; type: string };

function pickMime() {
  const options = ["audio/webm;codecs=opus", "audio/mp4", "audio/webm"];
  return options.find((m) => typeof MediaRecorder !== "undefined" && MediaRecorder.isTypeSupported(m)) ?? "";
}

export function Voiceover(props: StepProps) {
  const { project, setProject, goTo } = props;
  const url = useRenderUrl(project);
  const { api } = useServices();
  const video = useRef<HTMLVideoElement>(null);
  const recorder = useRef<MediaRecorder | null>(null);
  const [recording, setRecording] = useState(false);
  const [take, setTake] = useState<Take | null>(null);
  const [busy, setBusy] = useState(false);
  const [adding, setAdding] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const supported = typeof MediaRecorder !== "undefined" && Boolean(navigator.mediaDevices?.getUserMedia);

  useEffect(() => () => {
    if (take) URL.revokeObjectURL(take.url);
  }, [take]);

  async function start() {
    setError(null);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
      const mime = pickMime();
      const rec = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined);
      const chunks: Blob[] = [];
      rec.ondataavailable = (e) => e.data.size && chunks.push(e.data);
      rec.onstop = () => {
        stream.getTracks().forEach((t) => t.stop());
        const type = rec.mimeType || "audio/webm";
        const blob = new Blob(chunks, { type });
        setTake({ blob, url: URL.createObjectURL(blob), type });
        setRecording(false);
        video.current?.pause();
      };
      recorder.current = rec;
      if (video.current) {
        video.current.currentTime = 0;
        video.current.muted = true;
        video.current.onended = () => rec.state === "recording" && rec.stop();
        await video.current.play().catch(() => {});
      }
      rec.start();
      setRecording(true);
    } catch {
      setError("Cutline could not use your microphone. Allow microphone access in your browser settings and try again.");
    }
  }

  const stop = () => recorder.current?.state === "recording" && recorder.current.stop();

  async function upload() {
    if (!take) return;
    setBusy(true);
    setError(null);
    try {
      const contentType = take.type.split(";")[0];
      const { uploadUrl } = await api.startVoiceover(project.id, contentType);
      await api.upload(uploadUrl, take.blob, contentType, () => {});
      const p = await api.completeVoiceover(project.id);
      setAdding(true);
      setProject(p);
      setTake(null);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    setBusy(true);
    setError(null);
    try {
      setAdding(false);
      setProject(await api.deleteVoiceover(project.id));
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  if (project.status === "processing") {
    return (
      <div className="step-panel">
        <div className="step-intro"><h2>Updating your video</h2><p>Cutline cleans up your recording. DaVinci Resolve puts it in the video.</p></div>
        <Progress {...props} kind={adding ? "voiceover" : undefined} />
      </div>
    );
  }

  return (
    <div className="review">
      <div className="review-player">
        <Player src={url} videoRef={video} muted={recording} />
        {recording && <p className="rec-badge" role="status"><span className="rec-dot" /> Recording</p>}
      </div>
      <div className="review-editor">
        <div className="step-intro">
          <h2>Add a voiceover</h2>
          <p>
            This step is optional. Press record and talk while your video plays. Recording stops when the video ends.
          </p>
        </div>
        {error && <Notice>{error}</Notice>}
        {!supported && <Notice tone="info">This browser cannot record audio. Try Chrome, Edge or Safari.</Notice>}

        {project.voiceover && !take && (
          <Notice tone="info">Your voiceover is in the video. Record again to replace it, or remove it.</Notice>
        )}

        {take && !recording && (
          <div className="take">
            <span className="field-label">Listen to your recording</span>
            <audio src={take.url} controls />
          </div>
        )}

        <div className="step-actions">
          {recording ? (
            <Button variant="danger" size="lg" icon="stop" onClick={stop}>Stop recording</Button>
          ) : take ? (
            <>
              <Button variant="primary" size="lg" busy={busy} onClick={upload}>Use this recording</Button>
              <Button variant="ghost" icon="redo" onClick={() => setTake(null)}>Record again</Button>
            </>
          ) : (
            <>
              <Button variant="primary" size="lg" icon="mic" disabled={!supported} onClick={start}>
                {project.voiceover ? "Record a new voiceover" : "Start recording"}
              </Button>
              {project.voiceover && (
                <Button variant="ghost" icon="trash" busy={busy} onClick={remove}>Remove voiceover</Button>
              )}
              <Button variant="ghost" onClick={() => goTo("done")}>
                {project.voiceover ? "Next: finish" : "Skip, no voiceover"}
              </Button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
