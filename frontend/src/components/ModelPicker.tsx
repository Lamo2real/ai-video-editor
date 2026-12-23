import { useCallback, useEffect, useId, useState } from "react";
import type { AiModel, Models } from "../api/types";
import { errorMessage, useServices } from "../services";
import { Button, Notice } from "./ui";

/** The list of AI models and this person's choice. */
export function useModels(enabled = true) {
  const { api } = useServices();
  const [models, setModels] = useState<Models | null>(null);
  const [saving, setSaving] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);

  const load = useCallback(() => {
    if (!enabled) return;
    setLoadFailed(false);
    api.getModels().then(setModels, () => setLoadFailed(true));
  }, [api, enabled]);

  useEffect(load, [load]);

  async function choose(id: string) {
    if (!models || id === models.selected) return;
    setSaving(id);
    setProblem(null);
    setModels({ ...models, selected: id });
    try {
      setModels(await api.selectModel(id));
    } catch (e) {
      setModels(models);
      setProblem(errorMessage(e));
    } finally {
      setSaving(null);
    }
  }

  return {
    models,
    saving,
    problem,
    loadFailed,
    load,
    choose,
    chosen: models?.models.find((m) => m.id === models.selected),
    fallback:
      models?.models.find((m) => m.id === models.fallback)?.name ??
      "a backup model",
  };
}

type ModelState = ReturnType<typeof useModels>;

function ModelRow({ m, name, state, compact }: { m: AiModel; name: string; state: ModelState; compact?: boolean }) {
  const on = m.id === state.models?.selected;
  return (
    <label
      className={`model-row ${on ? "is-on" : ""} ${m.available ? "" : "is-off"}`}
    >
      <input
        type="radio"
        name={name}
        value={m.id}
        checked={on}
        disabled={state.saving !== null}
        onChange={() => void state.choose(m.id)}
      />
      <span className="model-dot" aria-hidden />
      <span className="model-text">
        <span className="model-name">
          <strong>{m.name}</strong>
          <span className="muted small">{m.maker}</span>
          {!compact && m.id === state.models?.default && (
            <span className="model-tag">Default</span>
          )}
        </span>
        {!compact && <span className="muted small">{m.note}</span>}
        {!m.available && (
          <span className="model-warn">
            {compact
              ? `Not switched on yet. ${state.fallback} steps in.`
              : `Not switched on in this app's AWS account yet. Videos will use ${state.fallback} until it is.`}
          </span>
        )}
      </span>
    </label>
  );
}

/** The same choice in one small row, right where the video is made. */
export function ModelChoice() {
  const state = useModels();
  const name = useId();
  if (state.loadFailed) return null; // Videos still use the saved choice; Settings has the full list.
  return (
    <div className="model-choice">
      <span className="field-label" id={`${name}-label`}>AI editor</span>
      {state.problem && <Notice>{state.problem}</Notice>}
      <div className="model-list is-compact" role="radiogroup" aria-labelledby={`${name}-label`} aria-busy={state.models === null}>
        {state.models === null
          ? [0, 1].map((i) => (
              <div key={i} className="model-row">
                <span className="skeleton conn-skel" />
              </div>
            ))
          : state.models.models.map((m) => <ModelRow key={m.id} m={m} name={name} state={state} compact />)}
      </div>
    </div>
  );
}

/** Which AI model edits this person's videos. */
export function ModelPicker() {
  const state = useModels();
  const { models, problem, loadFailed, load, chosen } = state;

  return (
    <div className="settings-section" id="ai-editor">
      <div className="section-head">
        <h2>AI editor</h2>
        <p className="muted">
          The model that plans your edit and changes it when you ask. DaVinci
          Resolve then does the editing. It applies from your next video or
          change.
        </p>
      </div>
      {problem && <Notice>{problem}</Notice>}

      {loadFailed ? (
        <div className="model-list model-failed">
          <p className="muted">
            The list of models didn't load. Your videos still use your chosen
            model.
          </p>
          <Button type="button" onClick={load}>
            Try again
          </Button>
        </div>
      ) : (
        <div
          className="model-list"
          role="radiogroup"
          aria-label="AI editor model"
          aria-busy={models === null}
        >
          {models === null
            ? [0, 1].map((i) => (
                <div key={i} className="model-row">
                  <span className="skeleton conn-skel wide" />
                </div>
              ))
            : models.models.map((m) => <ModelRow key={m.id} m={m} name="ai-model" state={state} />)}
        </div>
      )}
      {chosen && !chosen.available && (
        <p className="muted small">
          You can keep this choice. The app owner can switch the model on in
          Amazon Bedrock, and Cutline starts using it right away.
        </p>
      )}
    </div>
  );
}
