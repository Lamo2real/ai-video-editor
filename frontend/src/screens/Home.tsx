import { useEffect, useState } from "react";
import type { Project } from "../api/types";
import { useServices, errorMessage } from "../services";
import { go } from "../router";
import { Button, Notice, StatusChip } from "../components/ui";
import { Icon } from "../components/Icon";
import { useActingAs } from "../lib/actingAs";

function defaultTitle() {
  const d = new Date();
  return `Video from ${d.toLocaleDateString(undefined, { day: "numeric", month: "short" })}`;
}

function when(iso: string) {
  const d = new Date(iso);
  const days = Math.floor((Date.now() - d.getTime()) / 86400000);
  if (days < 1) return "Today";
  if (days === 1) return "Yesterday";
  if (days < 7) return `${days} days ago`;
  return d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}

export function Home() {
  const acting = useActingAs();
  const { api } = useServices();
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);

  useEffect(() => {
    api.listProjects().then(setProjects, (e) => setError(errorMessage(e)));
  }, [api]);

  async function create() {
    setCreating(true);
    setError(null);
    try {
      const p = await api.createProject(defaultTitle());
      go({ name: "project", id: p.id });
    } catch (e) {
      setError(errorMessage(e));
      setCreating(false);
    }
  }

  return (
    <section className="home">
      <div className="home-head">
        <h1>{acting ? `${acting}'s videos` : "Your videos"}</h1>
        {projects?.length !== 0 && (
          <Button variant="primary" size="lg" icon="plus" onClick={create} busy={creating}>
            New video
          </Button>
        )}
      </div>
      {error && <Notice>{error}</Notice>}

      {projects === null && !error && (
        <ul className="video-grid" aria-busy="true" aria-label="Loading your videos">
          {[0, 1, 2].map((i) => (
            <li key={i} className="video-card skeleton" />
          ))}
        </ul>
      )}

      {projects?.length === 0 && (
        <div className="empty">
          <div className="empty-art" aria-hidden>
            <span /><span /><span />
          </div>
          <h2>Make your first video</h2>
          <p>
            Add the clips you filmed on your phone, in the order you filmed them. The AI picks the best moments,
            and DaVinci Resolve on your computer cuts them and adds zooms, sounds and captions.
          </p>
          <Button variant="primary" size="lg" icon="plus" onClick={create} busy={creating}>
            New video
          </Button>
        </div>
      )}

      {projects && projects.length > 0 && (
        <ul className="video-grid">
          {projects.map((p) => (
            <li key={p.id}>
              <a className="video-card" href={`#/v/${p.id}`}>
                <div className="video-thumb">
                  {p.render?.posterUrl ? (
                    <img src={p.render.posterUrl} alt="" loading="lazy" />
                  ) : (
                    <Icon name="film" size={28} />
                  )}
                </div>
                <div className="video-meta">
                  <strong>{p.title}</strong>
                  <span className="muted">{when(p.updatedAt)}</span>
                  <StatusChip status={p.status} />
                </div>
              </a>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
