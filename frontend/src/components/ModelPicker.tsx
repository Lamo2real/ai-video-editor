import { useCallback, useEffect, useState } from "react";
import type { Models } from "../api/types";
import { errorMessage, useServices } from "../services";
import { Button, Notice } from "./ui";

/** Which AI model edits this person's videos. */
export function ModelPicker() {
  const { api } = useServices();
  const [models, setModels] = useState<Models | null>(null);
  const [saving, setSaving] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);

  const load = useCallback(() => {
    setLoadFailed(false);
    api.getModels().then(setModels, () => setLoadFailed(true));
  }, [api]);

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

  const fallback =
    models?.models.find((m) => m.id === models.fallback)?.name ??
    "a backup model";
  const chosen = models?.models.find((m) => m.id === models.selected);

  return (
    <div className="settings-section" id="ai-editor">
      <div className="section-head">
        <h2>AI editor</h2>
        <p className="muted">
          The model that picks your shots, cut points, zooms and transitions. It
          applies to your next videos.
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
            ? [0, 1, 2].map((i) => (
                <div key={i} className="model-row">
                  <span className="skeleton conn-skel wide" />
                </div>
              ))
            : models.models.map((m) => {
                const on = m.id === models.selected;
                return (
                  <label
                    key={m.id}
                    className={`model-row ${on ? "is-on" : ""} ${m.available ? "" : "is-off"}`}
                  >
                    <input
                      type="radio"
                      name="ai-model"
                      value={m.id}
                      checked={on}
                      disabled={saving !== null}
                      onChange={() => void choose(m.id)}
                    />
                    <span className="model-dot" aria-hidden />
                    <span className="model-text">
                      <span className="model-name">
                        <strong>{m.name}</strong>
                        <span className="muted small">{m.maker}</span>
                        {m.id === models.default && (
                          <span className="model-tag">Default</span>
                        )}
                      </span>
                      <span className="muted small">{m.note}</span>
                      {!m.available && (
                        <span className="model-warn">
                          Not switched on in this app's AWS account yet. Videos
                          will use {fallback} until it is.
                        </span>
                      )}
                    </span>
                  </label>
                );
              })}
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
