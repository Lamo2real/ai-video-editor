import type { StepProps } from "../ProjectFlow";
import { Button, Notice } from "../../components/ui";
import { ConnectResolve } from "../../components/ConnectResolve";
import { useActingAs } from "../../lib/actingAs";

export function ConnectStep({ project, goTo, resolve, linked }: StepProps) {
  const acting = useActingAs();
  const hasClips = project.clips.some((c) => c.status === "uploaded");
  return (
    <div className="step-panel">
      <div className="step-intro">
        <h2>{linked && !acting ? "DaVinci Resolve is connected" : "Connect DaVinci Resolve"}</h2>
        <p>
          Your video is edited in DaVinci Resolve Studio, on your own computer. Connect it once and Cutline does the
          editing there from then on.
        </p>
      </div>
      {acting ? (
        <Notice tone="info">This video is edited on {acting}'s computer. Only they can connect or disconnect it.</Notice>
      ) : (
        <ConnectResolve link={resolve} variant="step" />
      )}
      <div className="step-actions">
        {hasClips ? (
          <Button variant="primary" size="lg" disabled={!linked} onClick={() => goTo("make")}>Next: make my video</Button>
        ) : (
          <Button variant="primary" size="lg" onClick={() => goTo("clips")}>Next: add your clips</Button>
        )}
      </div>
    </div>
  );
}
