import { useEffect, useState } from "react";
import type { Counts, Insights, Monetization, Stats as StatsData } from "../api/types";
import { useServices, errorMessage } from "../services";
import { go } from "../router";
import { Button, Notice } from "../components/ui";
import { Icon } from "../components/Icon";
import { PlatformMark } from "../components/PlatformMark";
import { PLATFORM_NAME, compactNumber, domainOf, percent, progress, shortDate } from "../lib/format";

function Tile({ label, counts }: { label: string; counts: Counts }) {
  return (
    <div className="tile">
      <span className="tile-label">{label}</span>
      <strong className="tile-value">{compactNumber(counts.views)}</strong>
      <span className="tile-unit">views</span>
      <span className="tile-small">
        {compactNumber(counts.likes)} likes, {compactNumber(counts.comments)} comments, {compactNumber(counts.shares)} shares
      </span>
    </div>
  );
}

/** Hand-drawn area chart of daily views; an area stays readable at any width, unlike 90 thin bars. */
export function DailyChart({ daily }: { daily: StatsData["daily"] }) {
  const W = 720;
  const H = 180;
  const max = Math.max(1, ...daily.map((d) => d.views));
  const total = daily.reduce((s, d) => s + d.views, 0);
  if (daily.length === 0) return null;
  const step = W / Math.max(1, daily.length - 1);
  const pts = daily.map((d, i) => [i * step, H - 4 - (d.views / max) * (H - 12)] as const);
  const line = pts.map(([x, y], i) => `${i ? "L" : "M"}${x.toFixed(1)} ${y.toFixed(1)}`).join(" ");
  return (
    <figure className="chart">
      <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img" aria-label={`${compactNumber(total)} views in the last ${daily.length} days`}>
        {[0.25, 0.5, 0.75].map((f) => (
          <line key={f} x1="0" x2={W} y1={H - H * f} y2={H - H * f} className="chart-grid" />
        ))}
        <path d={`${line} L${W} ${H} L0 ${H} Z`} className="chart-area" />
        <path d={line} className="chart-line" />
      </svg>
      <figcaption className="chart-axis">
        <span>{shortDate(daily[0].date)}</span>
        <span>Best day: {compactNumber(max)} views</span>
        <span>{shortDate(daily[daily.length - 1].date)}</span>
      </figcaption>
    </figure>
  );
}

const STATUS_LABEL: Record<Monetization["status"], string> = {
  eligible: "You qualify",
  in_progress: "On the way",
  invite_only: "Invite only",
  not_connected: "Not connected",
};

function MonetizationCard({ m }: { m: Monetization }) {
  return (
    <li className="money-card">
      <div className="money-head">
        <PlatformMark platform={m.platform} size={32} />
        <div className="money-title">
          <strong>{m.program}</strong>
          <span className="muted small">{PLATFORM_NAME[m.platform]}</span>
        </div>
        <span className={`chip chip-money-${m.status}`}>{STATUS_LABEL[m.status]}</span>
      </div>
      {m.requirements.length > 0 && (
        <ul className="req-list">
          {m.requirements.map((r) => (
            <li key={r.label} className={`req ${r.met ? "is-met" : ""}`}>
              <div className="req-line">
                <span>{r.label}</span>
                <span className="req-nums">
                  {r.current === null ? "Unknown" : compactNumber(r.current)} of {compactNumber(r.target)} {r.unit}
                </span>
              </div>
              <span className="bar" aria-hidden>
                <span style={{ transform: `scaleX(${progress(r.current, r.target)})` }} />
              </span>
            </li>
          ))}
        </ul>
      )}
      {m.estimate && <p className="money-estimate">{m.estimate}</p>}
      {m.note && <p className="muted small">{m.note}</p>}
      <a className="money-source" href={m.sourceUrl} target="_blank" rel="noreferrer">
        Rules from {domainOf(m.sourceUrl)}, checked {shortDate(m.checkedAt)}
      </a>
    </li>
  );
}

export function Stats() {
  const { api } = useServices();
  const [stats, setStats] = useState<StatsData | null>(null);
  const [insights, setInsights] = useState<Insights | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.getStats().then(setStats, (e) => setError(errorMessage(e)));
    api.getInsights().then(setInsights, () => {});
  }, [api]);

  const head = (
    <div className="stats-head">
      <h1>Stats</h1>
      {stats?.updatedAt && <span className="muted small">Updated {shortDate(stats.updatedAt)}</span>}
    </div>
  );

  // One section for every state, so the heading stays mounted and its entrance plays once.
  if (!stats) {
    return (
      <section className="stats" aria-busy={!error}>
        {head}
        {error ? (
          <Notice>{error}</Notice>
        ) : (
          <div className="tiles">
            {[0, 1, 2].map((i) => <div key={i} className="tile skeleton tile-skel" />)}
          </div>
        )}
      </section>
    );
  }

  const anyConnected = stats.platforms.some((p) => p.connected);
  const nothingPosted = stats.videos.length === 0;

  return (
    <section className="stats">
      {head}

      {!anyConnected && (
        <div className="empty compact">
          <h2>Connect an account to see your numbers</h2>
          <p>Cutline reads views, likes, comments and followers from the accounts you connect.</p>
          <Button variant="primary" size="lg" icon="link" onClick={() => go({ name: "settings" })}>Connect accounts</Button>
        </div>
      )}

      {anyConnected && (
        <>
          <div className="tiles">
            <Tile label="This month" counts={stats.periods.thisMonth} />
            <Tile label="This year" counts={stats.periods.thisYear} />
            <Tile label="All time" counts={stats.periods.allTime} />
          </div>

          <div className="stats-section">
            <h2>Views per day</h2>
            {stats.daily.some((d) => d.views > 0) ? (
              <DailyChart daily={stats.daily} />
            ) : (
              <p className="muted">No views yet. Post a video and check back tomorrow.</p>
            )}
          </div>

          <div className="stats-section">
            <h2>Your accounts</h2>
            <ul className="plat-list">
              {stats.platforms.map((p) => (
                <li key={p.platform} className={`plat-row ${p.connected ? "" : "is-off"}`}>
                  <PlatformMark platform={p.platform} size={32} />
                  <strong>{PLATFORM_NAME[p.platform]}</strong>
                  {p.connected ? (
                    <>
                      <span className="plat-num"><b>{compactNumber(p.followers)}</b> followers</span>
                      <span className="plat-num"><b>{compactNumber(p.allTime.views)}</b> views</span>
                    </>
                  ) : (
                    <span className="muted small plat-off">Not connected</span>
                  )}
                </li>
              ))}
            </ul>
          </div>
        </>
      )}

      {(insights?.text || insights?.profileText) && (
        <div className="insight-card">
          <span className="insight-label">What Cutline learned from your best recent videos</span>
          {insights.profileText && <p className="insight-profile">{insights.profileText}</p>}
          {insights.text && <p>{insights.text}</p>}
          {insights.basedOn && insights.basedOn.length > 0 && (
            <span className="muted small">
              Learned from {insights.basedOn.join(", ")}. Your next videos are edited to match.
            </span>
          )}
        </div>
      )}

      {anyConnected && (
        <div className="stats-section">
          <h2>Your videos</h2>
          {nothingPosted ? (
            <p className="muted">Nothing posted yet. Open a finished video and choose "Post it".</p>
          ) : (
            <ul className="perf-list">
              {stats.videos.map((v, i) => (
                <li key={v.projectId}>
                  <a
                    className="perf-row"
                    href={`#/v/${v.projectId}`}
                    onClick={(e) => (e.preventDefault(), go({ name: "project", id: v.projectId }))}
                  >
                    <span className="perf-rank">{i + 1}</span>
                    <span className="perf-thumb">
                      {v.posterUrl ? <img src={v.posterUrl} alt="" loading="lazy" /> : <Icon name="film" />}
                    </span>
                    <span className="perf-main">
                      <strong>{v.title}</strong>
                      <span className="muted small">Posted {shortDate(v.publishedAt)}</span>
                      <span className="perf-plats">
                        {v.platforms.map((p) => (
                          <span key={p.platform} className="perf-plat" title={PLATFORM_NAME[p.platform]}>
                            <PlatformMark platform={p.platform} size={18} />
                            {compactNumber(p.counts.views)}
                          </span>
                        ))}
                      </span>
                    </span>
                    <span className="perf-nums">
                      <strong>{compactNumber(v.totals.views)}</strong>
                      <span className="muted small">views</span>
                      <span className="perf-eng">{percent(v.engagementRate)} engaged</span>
                    </span>
                  </a>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {stats.monetization.length > 0 && (
        <div className="stats-section">
          <h2>Getting paid</h2>
          <p className="muted">How close you are to each platform's money program, using its published rules.</p>
          <ul className="money-list">
            {stats.monetization.map((m) => (
              <MonetizationCard key={`${m.platform}-${m.program}`} m={m} />
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
