import { useEffect, useRef, useState } from "react";
import type { StepProps } from "../ProjectFlow";
import type { Project } from "../../api/types";
import { useServices, errorMessage } from "../../services";
import { Button, Notice } from "../../components/ui";
import { Icon } from "../../components/Icon";
import { useModels } from "../../components/ModelPicker";
import { useActingAs } from "../../lib/actingAs";
import { isSendKey } from "../../lib/draft";
import type { RunKind } from "../../lib/stages";
import { Progress } from "./Progress";

const MAX_PROMPT = 2000;

/** One tap fills the box with a request the person can still change. */
const IDEAS: { label: string; text: string }[] = [
  { label: "Faster cuts", text: "Make the cuts faster and give it more energy." },
  { label: "Warmer colors", text: "Give every shot warm, cinematic colors." },
  { label: "Stronger opening", text: "Open with the most exciting moment so people keep watching." },
  { label: "Steadier shots", text: "Stabilize the shaky shots." },
  { label: "Shorter", text: "Make the video shorter. Keep only the best parts." },
];

type Props = StepProps & {
  kind?: RunKind;
  /** Hand edits that are not saved yet. */
  dirty: boolean;
  canSave: boolean;
  saveDraft: () => Promise<Project>;
  dropDraft: () => void;
  onSent: () => void;
};

export function AskAi(props: Props) {
  const { project, setProject, linked, goTo, dirty, canSave, saveDraft, dropDraft, onSent, kind } = props;
  const { api } = useServices();
  const acting = useActingAs();
  const { chosen } = useModels(!acting);
  const [text, setText] = useState("");
  const [sending, setSending] = useState<string | null>(null);
  const [asking, setAsking] = useState(false); // unsaved hand edits: save or drop them first
  const [error, setError] = useState<string | null>(null);
  const box = useRef<HTMLTextAreaElement>(null);
  const log = useRef<HTMLDivElement>(null);
  const choice = useRef<HTMLDivElement>(null);

  const messages = project.messages ?? [];
  const warnings = project.warnings ?? [];
  const processing = project.status === "processing";
  const ready = text.trim().length > 0 && !processing && sending === null && linked;

  // Keep the newest message in view, inside the conversation only.
  useEffect(() => {
    log.current?.scrollTo({ top: log.current.scrollHeight });
  }, [messages.length, sending, processing]);

  useEffect(() => {
    if (asking) choice.current?.focus();
  }, [asking]);
  useEffect(() => {
    if (!dirty) setAsking(false);
  }, [dirty]);

  async function send(first?: () => Promise<unknown> | void) {
    const words = text.trim();
    setAsking(false);
    setError(null);
    setSending(words);
    try {
      await first?.();
      const p = await api.prompt(project.id, words);
      onSent();
      setProject(p);
      setText("");
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setSending(null);
      box.current?.focus();
    }
  }

  function submit() {
    if (!ready) return;
    if (dirty) setAsking(true);
    else void send();
  }

  function addIdea(idea: string) {
    setText((t) => (t.trim() ? `${t.trim()}\n${idea}` : idea).slice(0, MAX_PROMPT));
    box.current?.focus();
  }

  return (
    <div className="chat glass">
      <div ref={log} className="chat-log" role="log" aria-label="Conversation with the AI" tabIndex={0}>
        {messages.length === 0 && sending === null && (
          <div className="msg msg-assistant">
            <p>Tell me what to change, in your own words. I plan it and DaVinci Resolve makes it.</p>
          </div>
        )}
        {messages.map((m) => (
          <div key={m.id} className={`msg msg-${m.role}`}>
            <span className="sr-only">{m.role === "user" ? "You:" : "AI:"}</span>
            <p>{m.text}</p>
            {m.role === "assistant" && m.model && <span className="msg-model">{m.model}</span>}
          </div>
        ))}
        {sending !== null && (
          <div className="msg msg-user is-sending"><p>{sending}</p></div>
        )}
      </div>

      {processing && <Progress {...props} kind={kind} compact />}
      {!processing && warnings.length > 0 && (
        <div className="chat-warnings" role="status">
          <Icon name="alert" />
          <div>
            <strong>Not everything worked in DaVinci Resolve</strong>
            <ul>{warnings.map((w, i) => <li key={i}>{w}</li>)}</ul>
          </div>
        </div>
      )}
      {error && <Notice>{error}</Notice>}
      {!linked && !processing && (
        <Notice tone="alert">
          DaVinci Resolve is not connected.{" "}
          <button type="button" className="link" onClick={() => goTo("davinci")}>Connect it to change your video</button>
        </Notice>
      )}

      {asking && (
        <div ref={choice} tabIndex={-1} className="chat-choice" role="group" aria-labelledby="unsaved-title">
          <p id="unsaved-title">
            <strong>You have changes that aren't saved.</strong>{" "}
            {canSave
              ? "Save them so the AI builds on them, or drop them."
              : "They can't be saved yet, because a shot needs fixing. Fix it first, or drop your changes."}
          </p>
          <div className="chat-choice-actions">
            {canSave && <Button variant="primary" onClick={() => void send(saveDraft)}>Save and send</Button>}
            <Button variant="danger" onClick={() => void send(dropDraft)}>Drop them and send</Button>
            <Button variant="ghost" onClick={() => (setAsking(false), box.current?.focus())}>Not yet</Button>
          </div>
        </div>
      )}

      <div className="chat-compose">
        <div className="brief-ideas" role="group" aria-label="Start from an idea">
          {IDEAS.map((idea) => (
            <button key={idea.label} type="button" className="idea" onClick={() => addIdea(idea.text)}>
              <Icon name="plus" size={14} />
              {idea.label}
            </button>
          ))}
        </div>
        <label htmlFor="ask-ai" className="sr-only">What should change?</label>
        <textarea
          id="ask-ai"
          ref={box}
          className="brief-box"
          rows={2}
          maxLength={MAX_PROMPT}
          value={text}
          placeholder="What should change? For example: zoom in on the ball in every goal."
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (!isSendKey({ key: e.key, shiftKey: e.shiftKey, isComposing: e.nativeEvent.isComposing })) return;
            e.preventDefault();
            submit();
          }}
        />
        <div className="chat-foot">
          <span className="muted small">
            {processing
              ? "You can send the next change when this one is done."
              : chosen
                ? `${chosen.name} plans the change`
                : "The AI plans the change"}
          </span>
          <Button variant="primary" icon="send" busy={sending !== null} disabled={!ready} onClick={submit}>Send</Button>
        </div>
      </div>
    </div>
  );
}
