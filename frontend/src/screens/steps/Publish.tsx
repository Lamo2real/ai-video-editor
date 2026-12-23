import { useEffect, useState } from "react";
import type { StepProps } from "../ProjectFlow";
import type { Connection, Platform, Publication } from "../../api/types";
import { useServices, errorMessage } from "../../services";
import { go } from "../../router";
import { Button, Notice } from "../../components/ui";
import { Icon } from "../../components/Icon";
import { PlatformMark } from "../../components/PlatformMark";
import { PLATFORM_NAME, compactNumber } from "../../lib/format";
import { Player, useRenderUrl } from "./Review";

const MAX_CAPTION = 2200;

function PublicationRow({ pub }: { pub: Publication }) {
  const name = PLATFORM_NAME[pub.platform];
  let text: string;
  switch (pub.status) {
    case "queued":
      text = "Waiting to post";
      break;
    case "publishing":
      text = "Posting now";
      break;
    case "published":
      text = "Posted";
      break;
    case "sent_to_drafts":
      text = "Sent to your TikTok inbox: open TikTok to finish posting";
      break;
    default:
      text = pub.error ?? "Could not post. Try again.";
  }
  const working = pub.status === "queued" || pub.status === "publishing";
  return (
    <li className={`pub-row pub-${pub.status}`}>
      <PlatformMark platform={pub.platform} size={36} />
      <div className="pub-text">
        <strong>{name}</strong>
        <span className="pub-status">
          {working && <span className="spinner" aria-hidden />}
          {pub.status === "published" && <Icon name="check" size={16} />}
          {pub.status === "failed" && <Icon name="alert" size={16} />}
          <span>{text}</span>
        </span>
        {pub.stats && (
          <span className="muted small">
            {compactNumber(pub.stats.views)} views, {compactNumber(pub.stats.likes)} likes
          </span>
        )}
      </div>
      {pub.url && (
        <a className="btn btn-ghost btn-md" href={pub.url} target="_blank" rel="noreferrer">
          <Icon name="external" /> <span>Open</span>
        </a>
      )}
    </li>
  );
}

export function Publish({ project, setProject }: StepProps) {
  const { api } = useServices();
  const url = useRenderUrl(project);
  const [connections, setConnections] = useState<Connection[] | null>(null);
  const [caption, setCaption] = useState(project.suggestedCaption ?? "");
  const [picked, setPicked] = useState<Set<Platform>>(new Set());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const pubs = project.publications ?? [];
  const [showForm, setShowForm] = useState(pubs.length === 0);

  useEffect(() => {
    api.listConnections().then(
      (list) => {
        setConnections(list);
        setPicked(new Set(list.filter((c) => c.status === "connected").map((c) => c.platform)));
      },
      (e) => setError(errorMessage(e)),
    );
  }, [api]);

  // The AI caption may arrive after this screen opened.
  useEffect(() => {
    if (!caption && project.suggestedCaption) setCaption(project.suggestedCaption);
  }, [project.suggestedCaption]);

  const working = pubs.some((p) => p.status === "queued" || p.status === "publishing");
  const connectedCount = connections?.filter((c) => c.status === "connected").length ?? 0;

  function toggle(platform: Platform) {
    setPicked((s) => {
      const next = new Set(s);
      if (next.has(platform)) next.delete(platform);
      else next.add(platform);
      return next;
    });
  }

  async function post() {
    setBusy(true);
    setError(null);
    try {
      setProject(await api.publish(project.id, [...picked], caption.trim()));
      setShowForm(false);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="review">
      <div className="review-player">
        <Player src={url} />
      </div>
      <div className="review-editor">
        <div className="step-intro">
          <h2>Post it</h2>
          <p>Write what people see under the video, pick where it goes, and post. Cutline uploads it for you.</p>
        </div>
        {error && <Notice>{error}</Notice>}

        {pubs.length > 0 && (
          <div className="publish-status">
            <h3>{working ? "Posting your video" : "Where it is posted"}</h3>
            <ul className="pub-list">
              {pubs.map((p) => (
                <PublicationRow key={p.platform} pub={p} />
              ))}
            </ul>
            {!working && !showForm && (
              <div>
                <Button variant="ghost" icon="send" onClick={() => setShowForm(true)}>Post again</Button>
              </div>
            )}
          </div>
        )}

        {showForm && (
          <>
            <label className="field">
              <span className="field-label">Caption</span>
              <textarea
                className="caption-box"
                rows={5}
                value={caption}
                maxLength={MAX_CAPTION}
                placeholder="Say what the video is about. Add a few #hashtags at the end."
                onChange={(e) => setCaption(e.target.value)}
              />
              <span className="field-hint">
                {project.suggestedCaption ? "Written by Cutline from your video. Change anything you like." : `${caption.length} of ${MAX_CAPTION} characters`}
              </span>
            </label>

            <fieldset className="platform-picks">
              <legend className="field-label">Post to</legend>
              {connections === null && <div className="skeleton conn-skel wide" />}
              {connections?.map((c) =>
                c.status === "connected" ? (
                  <label key={c.platform} className={`pick ${picked.has(c.platform) ? "is-on" : ""}`}>
                    <input type="checkbox" checked={picked.has(c.platform)} onChange={() => toggle(c.platform)} />
                    <PlatformMark platform={c.platform} size={32} />
                    <span className="pick-text">
                      <strong>{PLATFORM_NAME[c.platform]}</strong>
                      {c.accountName && <span className="muted small">{c.accountName}</span>}
                      {c.platform === "tiktok" && c.note && <span className="muted small">{c.note}</span>}
                    </span>
                  </label>
                ) : (
                  <div key={c.platform} className="pick is-off">
                    <PlatformMark platform={c.platform} size={32} />
                    <span className="pick-text">
                      <strong>{PLATFORM_NAME[c.platform]}</strong>
                      <span className="muted small">{c.status === "needs_setup" ? "Not set up yet" : "Not connected"}</span>
                    </span>
                    {c.status === "not_connected" && (
                      <a className="link" href="#/settings" onClick={(e) => (e.preventDefault(), go({ name: "settings" }))}>
                        Connect in Settings
                      </a>
                    )}
                  </div>
                ),
              )}
            </fieldset>

            {connections !== null && connectedCount === 0 && (
              <Notice tone="info">Connect at least one account in Settings, then come back here to post.</Notice>
            )}

            <div className="step-actions">
              <Button
                variant="primary"
                size="lg"
                icon="send"
                busy={busy}
                disabled={picked.size === 0 || !project.render || working}
                onClick={post}
              >
                {picked.size > 1 && picked.size === connectedCount ? `Post to all ${connectedCount} accounts` : "Post now"}
              </Button>
              {picked.size > 0 && (
                <span className="muted small">
                  To {[...picked].map((p) => PLATFORM_NAME[p]).join(", ")}
                </span>
              )}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
