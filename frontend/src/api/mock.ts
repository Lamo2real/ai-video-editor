import { actingAs } from "../lib/actingAs";
// In-memory backend for VITE_MOCK=1, so the whole flow can be clicked through without AWS.
import type {
  Api,
  AppUser,
  Caption,
  Clip,
  Connection,
  Counts,
  Edl,
  Models,
  Platform,
  Project,
  ResolveConnection,
  Segment,
  Stats,
} from "./types";
import { PLATFORMS } from "./types";
import { ApiError } from "./client";

const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
const uid = () => Math.random().toString(36).slice(2, 10);
const now = () => new Date().toISOString();

const SAMPLE_WORDS = [
  ["These", "are", "the", "NON-NEGOTIABLE", "items"],
  ["in", "my", "apartment"],
  ["Soft", "LIGHTING", "instead", "of", "bright", "overheads"],
  ["It", "changes", "THE", "WHOLE", "MOOD"],
];

export function createMockApi(): Api {
  // One store per account, so the owner opening someone's videos sees theirs.
  const stores = new Map<string, Map<string, Project>>();
  const bag = () => {
    const who = actingAs() ?? "";
    if (!stores.has(who)) stores.set(who, new Map());
    return stores.get(who)!;
  };
  const models: Models = {
    selected: "global.anthropic.claude-opus-5-6",
    default: "global.anthropic.claude-opus-5-6",
    fallback: "global.openai.gpt-6.3-astra",
    models: [
      {
        id: "global.anthropic.claude-opus-5-6",
        name: "Claude Opus 5.6",
        maker: "Anthropic",
        note: "Careful, detailed edits. Follows your description closely.",
        available: true,
      },
      {
        id: "global.openai.gpt-6.3-astra",
        name: "GPT-6.3 Astra",
        maker: "OpenAI",
        note: "OpenAI's flagship. Sees your frames and plans the whole edit.",
        available: true,
      },
    ],
  };
  const OWNER = "owner@example.com";
  const people = new Map<string, AppUser>([
    [
      OWNER,
      {
        email: OWNER,
        name: "Alex Owner",
        role: "owner",
        status: "active",
        since: "2026-11-02T09:00:00Z",
        emailed: true,
      },
    ],
    [
      "sam.berg@example.com",
      {
        email: "sam.berg@example.com",
        name: "Sam Berg",
        role: "user",
        status: "active",
        since: "2026-11-20T14:12:00Z",
        emailed: true,
      },
    ],
    [
      "noor.ali@example.com",
      {
        email: "noor.ali@example.com",
        name: "Noor Ali",
        role: "user",
        status: "invited",
        since: "2026-12-15T08:30:00Z",
        emailed: true,
      },
    ],
    [
      "lea.k@example.com",
      {
        email: "lea.k@example.com",
        name: "Lea Kim",
        role: "user",
        status: "expired",
        since: "2026-12-01T10:00:00Z",
        emailed: true,
      },
    ],
  ]);
  const person = (email: string) => {
    const u = people.get(email.toLowerCase());
    if (!u) throw new ApiError("That person is not on the list.", 404);
    if (u.role === "owner")
      throw new ApiError("The owner account cannot be changed.", 400);
    return u;
  };
  const blobs = new Map<string, string>(); // upload key -> object URL
  const pendingRef = new Map<string, string>(); // project id -> example video file name
  const clone = <T>(v: T): T => structuredClone(v);

  function get(id: string) {
    const p = bag().get(id);
    if (!p) throw new ApiError("This video no longer exists.", 404);
    return p;
  }
  function touch(p: Project) {
    p.updatedAt = now();
    p.clips.sort((a, b) => a.order - b.order);
    return clone(p);
  }

  function buildEdl(p: Project): Edl {
    const segments: Segment[] = [];
    for (const clip of p.clips.filter((c) => c.status === "uploaded")) {
      const dur = clip.duration ?? 6;
      if (dur >= 8) {
        // Long take: one timelapse, like the real planner does for a slow process.
        segments.push({
          id: uid(),
          clipId: clip.id,
          in: 0,
          out: Math.round(Math.min(dur, 16) * 100) / 100,
          speed: 8,
          transition: segments.length ? "whip" : "cut",
          zoom: { from: 1, to: 1.06, x: 0.5, y: 0.5 },
          sfx: segments.length ? "whoosh" : null,
        });
        continue;
      }
      for (let t = 0; t + 0.6 < dur && segments.length < 14; t += 1.7) {
        segments.push({
          id: uid(),
          clipId: clip.id,
          in: Math.round(t * 100) / 100,
          out: Math.round(Math.min(dur, t + 1.6) * 100) / 100,
          zoom: {
            from: 1,
            to: segments.length % 3 === 2 ? 1.25 : 1.08,
            x: 0.5,
            y: 0.45,
          },
          sfx:
            segments.length === 0
              ? null
              : segments.length % 3 === 2
                ? "pop"
                : "whoosh",
          transition:
            segments.length > 0 && t === 0 && segments.length % 2 === 0
              ? "whip"
              : "cut",
        });
      }
    }
    let t = 0;
    const captions: Caption[] = SAMPLE_WORDS.map((ws, i) => {
      const start = t;
      const words = ws.map((w, j) => ({
        text: w,
        start: Math.round((start + j * 0.3) * 100) / 100,
        end: Math.round((start + j * 0.3 + 0.3) * 100) / 100,
        emphasis: w === w.toUpperCase() && w.length > 1,
      }));
      t = start + ws.length * 0.3 + 0.2;
      return {
        start,
        end: Math.round(t * 100) / 100,
        position: i === 0 ? "upper" : "lower",
        words,
      };
    });
    return {
      version: 1,
      width: 1080,
      height: 1920,
      fps: 30,
      segments,
      captions,
      audio: { originalGain: 1, voiceoverGain: 1, sfxGain: 0.7 },
    };
  }

  // ---- DaVinci Resolve -----------------------------------------------------------------------------
  const NO_RESOLVE: ResolveConnection = {
    status: "not_connected",
    machine: null,
    os: null,
    resolveVersion: null,
    problem: null,
    connectedAt: null,
    lastSeenAt: null,
  };
  let resolve = { ...NO_RESOLVE };
  let pairing = 0;
  /**
   * Demo data: localStorage "cutline.fakeResolve" shows a state. "connected" starts connected; "offline" and
   * "needs_attention" apply while connected; "expired" gives codes that run out after 4 seconds and never pair.
   */
  const fake = () => localStorage.getItem("cutline.fakeResolve");
  const link = () => {
    resolve = {
      status: "connected",
      machine: "Studio Mac",
      os: "mac",
      resolveVersion: "20.3",
      problem: null,
      connectedAt: now(),
      lastSeenAt: now(),
    };
  };
  if (fake() === "connected") link();
  const resolveNow = (): ResolveConnection => {
    if (resolve.status === "not_connected") return { ...resolve };
    if (fake() === "offline")
      return { ...resolve, status: "offline", lastSeenAt: new Date(Date.now() - 7 * 60000).toISOString() };
    if (fake() === "needs_attention")
      return {
        ...resolve,
        status: "needs_attention",
        problem:
          'Open DaVinci Resolve Studio. Then set "External scripting using" to Local in Preferences > System > General.',
      };
    return { ...resolve, lastSeenAt: now() };
  };
  const ownOnly = () => {
    if (actingAs())
      throw new ApiError(
        "Switch back to your own account to do this. Posting and connected accounts belong to the person themselves.",
        403,
      );
  };
  const needResolve = () => {
    if (!actingAs() && resolve.status === "not_connected")
      throw new ApiError("Connect DaVinci Resolve first.", 409);
  };

  const TAIL: Project["stage"][] = ["waiting", "building", "rendering", "uploading", "checking"];
  const runs = new Map<string, number>(); // project id -> number of its latest run, so a cancelled run stops

  /** Walks a project through the processing stages, like the real pipeline and the person's computer. */
  async function process(
    id: string,
    stages: Project["stage"][],
    after: (p: Project) => void,
    onStage: (p: Project, stage: Project["stage"]) => void = () => {},
  ) {
    const p = get(id);
    const run = (runs.get(id) ?? 0) + 1;
    runs.set(id, run);
    const stopped = () => runs.get(id) !== run;
    p.status = "processing";
    p.error = null;
    for (const stage of [...stages, ...TAIL]) {
      p.stage = stage;
      p.progress = null;
      p.updatedAt = now();
      onStage(p, stage);
      if (stage === "building" || stage === "rendering" || stage === "uploading") {
        for (let i = 0; i <= 10; i++) {
          p.progress = i * 10;
          await wait(stage === "rendering" ? 450 : 220);
          if (stopped()) return;
        }
      } else {
        await wait(2000);
        while (stage === "waiting" && !stopped() && !actingAs() && resolveNow().status !== "connected") await wait(500);
      }
      if (stopped()) return;
    }
    after(p);
    const first = p.clips.find((c) => c.url);
    p.render = {
      url: first?.url ?? "",
      downloadUrl: first?.url ?? "",
      posterUrl: "",
      duration: p.edl
        ? p.edl.segments.reduce((s, g) => s + g.out - g.in, 0)
        : 0,
      renderedAt: now(),
    };
    p.status = "ready";
    p.stage = null;
    p.progress = null;
    p.updatedAt = now();
  }

  // ---- Phase 2 -------------------------------------------------------------------------------------
  const ACCOUNT: Record<Platform, string> = {
    youtube: "Cutline Demo",
    instagram: "@cutline.demo",
    facebook: "Cutline Demo",
    tiktok: "@cutlinedemo",
  };
  const NOTES: Partial<Record<Platform, string>> = {
    tiktok:
      "Videos go to your TikTok inbox as drafts. Open TikTok to post them.",
    instagram:
      "Needs an Instagram Professional account linked to a Facebook Page.",
  };
  const connections = new Map<Platform, Connection>(
    PLATFORMS.map((platform) => [
      platform,
      {
        platform,
        accountName: null,
        connectedAt: null,
        note: NOTES[platform] ?? null,
        status:
          platform === "youtube"
            ? "connected"
            : platform === "facebook"
              ? "needs_setup"
              : "not_connected",
      } as Connection,
    ]),
  );
  const yt = connections.get("youtube")!;
  yt.accountName = ACCOUNT.youtube;
  yt.connectedAt = new Date(Date.now() - 20 * 86400000).toISOString();
  const listConn = () => PLATFORMS.map((p) => clone(connections.get(p)!));

  function setConnected(platform: Platform, on: boolean) {
    const c = connections.get(platform)!;
    if (c.status === "needs_setup") return;
    c.status = on ? "connected" : "not_connected";
    c.accountName = on ? ACCOUNT[platform] : null;
    c.connectedAt = on ? now() : null;
  }

  async function runPublish(id: string, platforms: Platform[]) {
    const p = get(id);
    await wait(1500);
    for (const pub of p.publications!)
      if (platforms.includes(pub.platform)) pub.status = "publishing";
    for (const platform of platforms) {
      await wait(1800);
      const pub = p.publications!.find((x) => x.platform === platform)!;
      if (platform === "tiktok") {
        pub.status = "sent_to_drafts";
      } else {
        pub.status = "published";
        pub.url = `https://example.com/${platform}/${uid()}`;
        pub.publishedAt = now();
        pub.stats = { views: 0, likes: 0, comments: 0, shares: 0 };
      }
      p.updatedAt = now();
    }
  }

  function counts(views: number, rate = 0.06): Counts {
    return {
      views,
      likes: Math.round(views * rate),
      comments: Math.round(views * rate * 0.12),
      shares: Math.round(views * rate * 0.2),
    };
  }

  function buildStats(): Stats {
    const connected = PLATFORMS.filter(
      (p) => connections.get(p)!.status === "connected",
    );
    const daily = Array.from({ length: 90 }, (_, i) => {
      const d = new Date(Date.now() - (89 - i) * 86400000);
      const wave =
        600 + 450 * Math.sin(i / 6) + i * 28 + (i % 17 === 0 ? 3200 : 0);
      return {
        date: d.toISOString().slice(0, 10),
        views: connected.length ? Math.max(0, Math.round(wave)) : 0,
      };
    });
    const sum = (n: number) => daily.slice(-n).reduce((s, d) => s + d.views, 0);
    const followers: Record<Platform, number> = {
      youtube: 812,
      instagram: 2310,
      facebook: 140,
      tiktok: 6450,
    };
    const posted = [...bag().values()].filter((p) =>
      p.publications?.some((x) => x.status === "published"),
    );
    const demoVideos = [
      { title: "5 apartment essentials", views: 48200, rate: 0.081 },
      { title: "Desk setup tour", views: 21900, rate: 0.064 },
      { title: "Morning coffee routine", views: 9300, rate: 0.052 },
    ];
    const videos = [
      ...posted.map((p) => ({
        title: p.title,
        id: p.id,
        poster: p.render?.posterUrl ?? "",
        views: 120,
        rate: 0.05,
      })),
      ...demoVideos.map((v, i) => ({ ...v, id: `demo${i}`, poster: "" })),
    ]
      .map((v, i) => {
        const per = connected.map((platform, j) => ({
          platform,
          url: `https://example.com/${platform}/${v.id}`,
          counts: counts(Math.round(v.views / (j + 1.6)), v.rate),
        }));
        const totals = per.reduce<Counts>(
          (t, x) => ({
            views: t.views + x.counts.views,
            likes: t.likes + x.counts.likes,
            comments: t.comments + x.counts.comments,
            shares: t.shares + x.counts.shares,
          }),
          { views: 0, likes: 0, comments: 0, shares: 0 },
        );
        return {
          projectId: v.id,
          title: v.title,
          posterUrl: v.poster,
          publishedAt: new Date(
            Date.now() - (i + 1) * 9 * 86400000,
          ).toISOString(),
          totals,
          engagementRate: totals.views
            ? (totals.likes + totals.comments + totals.shares) / totals.views
            : 0,
          platforms: per,
        };
      })
      .sort((a, b) => b.totals.views - a.totals.views);
    const all = sum(90) * 3;
    const isOn = (p: Platform) => connections.get(p)!.status === "connected";
    return {
      updatedAt: connected.length
        ? new Date(Date.now() - 3 * 3600000).toISOString()
        : null,
      periods: {
        thisMonth: counts(sum(14)),
        thisYear: counts(sum(90)),
        allTime: counts(all),
      },
      platforms: PLATFORMS.map((platform) => ({
        platform,
        connected: isOn(platform),
        followers: isOn(platform) ? followers[platform] : null,
        allTime: counts(
          isOn(platform) ? Math.round(all / Math.max(1, connected.length)) : 0,
        ),
      })),
      daily,
      videos: connected.length ? videos : [],
      monetization: [
        {
          platform: "youtube",
          program: "YouTube Partner Program (Shorts)",
          status: isOn("youtube") ? "in_progress" : "not_connected",
          requirements: [
            {
              label: "Subscribers",
              current: isOn("youtube") ? 812 : null,
              target: 1000,
              unit: "subscribers",
              met: false,
            },
            {
              label: "Shorts views, last 90 days",
              current: isOn("youtube") ? 2_400_000 : null,
              target: 10_000_000,
              unit: "views",
              met: false,
            },
          ],
          estimate: isOn("youtube")
            ? "About 7 months at your current pace"
            : null,
          note: "A lower tier for fan funding opens at 500 subscribers and 3 million Shorts views in 90 days.",
          sourceUrl: "https://support.google.com/youtube/answer/72851",
          checkedAt: "2026-12-14",
        },
        {
          platform: "tiktok",
          program: "Creator Rewards Program",
          status: isOn("tiktok") ? "in_progress" : "not_connected",
          requirements: [
            {
              label: "Followers",
              current: isOn("tiktok") ? 6450 : null,
              target: 10000,
              unit: "followers",
              met: false,
            },
            {
              label: "Views, last 30 days",
              current: isOn("tiktok") ? 141_000 : null,
              target: 100_000,
              unit: "views",
              met: true,
            },
          ],
          estimate: isOn("tiktok")
            ? "About 3 months at your current pace"
            : null,
          note: "Only videos longer than 1 minute earn money.",
          sourceUrl: "https://www.tiktok.com/creator-academy",
          checkedAt: "2026-12-14",
        },
        {
          platform: "instagram",
          program: "Gifts on Reels",
          status: isOn("instagram") ? "eligible" : "not_connected",
          requirements: [
            {
              label: "Followers",
              current: isOn("instagram") ? 2310 : null,
              target: 500,
              unit: "followers",
              met: isOn("instagram"),
            },
          ],
          estimate: null,
          note: "Subscriptions open at 10,000 followers.",
          sourceUrl: "https://help.instagram.com/",
          checkedAt: "2026-12-14",
        },
        {
          platform: "facebook",
          program: "Content Monetization",
          status: "invite_only",
          requirements: [],
          estimate: null,
          note: "Meta invites creators. There is no follower number to reach. Keep posting original Reels.",
          sourceUrl: "https://www.facebook.com/business/help",
          checkedAt: "2026-12-14",
        },
      ],
    };
  }

  return {
    async getResolve() {
      ownOnly();
      await wait(150);
      return resolveNow();
    },
    async pairResolve() {
      ownOnly();
      await wait(400);
      const abc = "ABCDEFGHJKMNPQRSTUVWXYZ23456789";
      const raw = Array.from({ length: 8 }, () => abc[Math.floor(Math.random() * abc.length)]).join("");
      const expires = fake() === "expired";
      window.clearTimeout(pairing);
      // Nobody runs the command in a demo: the computer "answers" by itself after a few seconds.
      if (!expires) pairing = window.setTimeout(link, 6000);
      return {
        code: `${raw.slice(0, 4)}-${raw.slice(4)}`,
        expiresAt: new Date(Date.now() + (expires ? 4000 : 600000)).toISOString(),
      };
    },
    async disconnectResolve() {
      ownOnly();
      await wait(250);
      window.clearTimeout(pairing);
      resolve = { ...NO_RESOLVE };
      return resolveNow();
    },
    async listConnections() {
      if (actingAs())
        throw new ApiError(
          "Switch back to your own account to do this. Posting and connected accounts belong to the person themselves.",
          403,
        );
      await wait(200);
      return listConn();
    },
    async startConnection(platform) {
      if (actingAs())
        throw new ApiError(
          "Switch back to your own account to do this. Posting and connected accounts belong to the person themselves.",
          403,
        );
      await wait(300);
      const c = connections.get(platform)!;
      if (c.status === "needs_setup")
        throw new ApiError("This platform is not set up yet.", 400);
      // Mock "login": pretend the user approved, then come straight back to Settings.
      setConnected(platform, true);
      if (platform === "instagram" || platform === "facebook")
        setConnected(platform === "instagram" ? "facebook" : "instagram", true);
      return {
        authorizeUrl: `${location.pathname}#/settings?connected=${platform}`,
      };
    },
    async disconnect(platform) {
      if (actingAs())
        throw new ApiError(
          "Switch back to your own account to do this. Posting and connected accounts belong to the person themselves.",
          403,
        );
      await wait(250);
      setConnected(platform, false);
      return listConn();
    },
    async publish(id, platforms, caption) {
      if (actingAs())
        throw new ApiError(
          "Switch back to your own account to do this. Posting and connected accounts belong to the person themselves.",
          403,
        );
      const p = get(id);
      if (!p.render) throw new ApiError("Make the video first.", 400);
      if (!platforms.length)
        throw new ApiError("Pick at least one account.", 400);
      p.suggestedCaption = caption;
      const others = (p.publications ?? []).filter(
        (x) => !platforms.includes(x.platform),
      );
      p.publications = [
        ...others,
        ...platforms.map((platform) => ({
          platform,
          status: "queued" as const,
          url: null,
          error: null,
          publishedAt: null,
          stats: null,
        })),
      ];
      void runPublish(id, platforms);
      await wait(150);
      return touch(p);
    },
    async getStats() {
      await wait(400);
      return buildStats();
    },
    async getMe() {
      return { email: OWNER, role: "owner" as const };
    },
    async listUsers() {
      await wait(200);
      return [...people.values()].map(clone);
    },
    async addUser(raw, rawName) {
      await wait(450);
      const email = raw.trim().toLowerCase();
      const name = rawName.trim().replace(/\s+/g, " ");
      if (!name) throw new ApiError("Type their name.", 400);
      if (!/^[^@\s]+@[^@\s]+\.[^@\s]{2,}$/.test(email))
        throw new ApiError("That is not a valid email address.", 400);
      if (people.has(email))
        throw new ApiError("That person is already on the list.", 400);
      const u: AppUser = {
        email,
        name,
        role: "user",
        status: "invited",
        since: now(),
        emailed: true,
      };
      people.set(email, u);
      return clone(u);
    },
    async renameUser(email, rawName) {
      await wait(250);
      const u = people.get(email.toLowerCase());
      if (!u) throw new ApiError("That person is not on the list.", 404);
      const name = rawName.trim().replace(/\s+/g, " ");
      if (!name) throw new ApiError("Type their name.", 400);
      u.name = name;
      return clone(u);
    },
    async resendInvite(email) {
      await wait(450);
      const u = person(email);
      if (u.status === "active" || u.status === "disabled")
        throw new ApiError(
          "They already have their account, so there is no invite to send.",
          400,
        );
      Object.assign(u, { status: "invited", since: now(), emailed: true });
      return clone(u);
    },
    async setUserEnabled(email, enabled) {
      await wait(250);
      const u = person(email);
      if (u.status === "invited" || u.status === "expired")
        throw new ApiError("That person has not signed up yet.", 404);
      u.status = enabled ? "active" : "disabled";
      return clone(u);
    },
    async removeUser(email) {
      await wait(250);
      person(email);
      people.delete(email.toLowerCase());
    },
    async getInsights() {
      await wait(200);
      return {
        text: "Your best videos open with the finished result in the first second, keep shots near 1.5 seconds, and put the product name on screen in big letters. Videos with a punch-in on the main point kept people watching 20% longer.",
        updatedAt: new Date(Date.now() - 2 * 86400000).toISOString(),
        profileText:
          "Your best 3 edits use about 16 shots of 1.4 s, 22 s in total; zoom on 38% of shots; a sound on 25%; joins: 80% cuts, 15% whips, 5% zoom throughs; 1 timelapse.",
        basedOn: ["Kitchen reveal", "Morning routine", "Desk setup"],
      };
    },
    async getModels() {
      await wait(200);
      return clone(models);
    },
    async selectModel(id) {
      if (actingAs())
        throw new ApiError(
          "Switch back to your own account to do this. Posting and connected accounts belong to the person themselves.",
          403,
        );
      await wait(200);
      if (!models.models.some((m) => m.id === id))
        throw new ApiError("Choose one of the listed models.", 400);
      models.selected = id;
      return clone(models);
    },
    async listProjects() {
      await wait(250);
      return [...bag().values()]
        .sort((a, b) => b.createdAt.localeCompare(a.createdAt))
        .map(clone);
    },
    async createProject(title) {
      await wait(200);
      const p: Project = {
        id: uid(),
        title,
        status: "draft",
        stage: null,
        error: null,
        createdAt: now(),
        updatedAt: now(),
        clips: [],
        edl: null,
        render: null,
        voiceover: null,
        suggestedCaption: null,
        publications: [],
        progress: null,
        ops: [],
        messages: [],
        warnings: [],
      };
      bag().set(p.id, p);
      return clone(p);
    },
    async getProject(id) {
      await wait(120);
      return clone(get(id));
    },
    async renameProject(id, title) {
      const p = get(id);
      p.title = title;
      return touch(p);
    },
    async deleteProject(id) {
      await wait(300);
      runs.set(id, (runs.get(id) ?? 0) + 1); // stops the video if it is being made
      bag().delete(id);
    },
    async setBrief(id, brief) {
      await wait(300);
      if (brief.length > 1500)
        throw new ApiError("Keep the description under 1500 characters.", 400);
      const p = get(id);
      p.brief = brief.trim();
      return touch(p);
    },
    async startReference(id, file) {
      await wait(150);
      if (!/^video\//.test(file.type || "video/mp4"))
        throw new ApiError("The example has to be a video, like MOV or MP4.", 400);
      pendingRef.set(id, file.name);
      return { uploadUrl: `mock://${id}/reference` };
    },
    async completeReference(id, duration) {
      const p = get(id);
      p.reference = {
        filename: pendingRef.get(id) ?? "Example video",
        url: blobs.get(`mock://${id}/reference`) ?? "",
        duration: duration ?? null,
        averageShot: null,
      };
      return touch(p);
    },
    async deleteReference(id) {
      await wait(150);
      const p = get(id);
      p.reference = null;
      return touch(p);
    },
    async addClip(id, file) {
      const p = get(id);
      const clip: Clip = {
        id: uid(),
        filename: file.name,
        order: p.clips.length,
        status: "pending",
        duration: null,
        url: null,
      };
      p.clips.push(clip);
      return { clip: clone(clip), uploadUrl: `mock://${id}/${clip.id}` };
    },
    async upload(url, file, _type, onProgress) {
      for (let i = 1; i <= 10; i++) {
        await wait(120);
        onProgress(i / 10);
      }
      blobs.set(url, URL.createObjectURL(file));
    },
    async completeClip(id, clipId) {
      const p = get(id);
      const clip = p.clips.find((c) => c.id === clipId);
      if (!clip) throw new ApiError("That clip is gone.", 404);
      clip.status = "uploaded";
      clip.url = blobs.get(`mock://${id}/${clipId}`) ?? null;
      clip.duration = 5 + Math.round(Math.random() * 6);
      return touch(p);
    },
    async reorderClips(id, clipIds) {
      const p = get(id);
      clipIds.forEach((cid, i) => {
        const c = p.clips.find((x) => x.id === cid);
        if (c) c.order = i;
      });
      return touch(p);
    },
    async deleteClip(id, clipId) {
      const p = get(id);
      p.clips = p.clips.filter((c) => c.id !== clipId);
      p.clips.forEach((c, i) => (c.order = i));
      return touch(p);
    },
    async generate(id) {
      const p = get(id);
      if (!p.clips.some((c) => c.status === "uploaded"))
        throw new ApiError("Add at least one clip first.", 400);
      needResolve();
      void process(id, ["transcribing", "planning"], (q) => {
        q.edl = buildEdl(q);
        q.planModel =
          models.models.find((m) => m.id === models.selected)?.name ?? null;
        q.userEdited = false;
        q.ops = [];
        q.warnings = [];
        q.suggestedCaption =
          "The 5 things I would never live without in my apartment. Number 3 changed everything.\n\n#apartment #homesetup #minimalism";
      });
      await wait(50);
      return clone(get(id));
    },
    async saveEdl(id, edl) {
      const p = get(id);
      p.edl = clone(edl);
      p.userEdited = true;
      return touch(p);
    },
    async render(id) {
      needResolve();
      void process(id, [], () => {});
      await wait(50);
      return clone(get(id));
    },
    async startVoiceover(id) {
      return { uploadUrl: `mock://${id}/voiceover` };
    },
    async completeVoiceover(id) {
      needResolve();
      const url = blobs.get(`mock://${id}/voiceover`) ?? "";
      void process(
        id,
        ["voiceover"],
        (q) => (q.voiceover = { url }),
      );
      await wait(50);
      return clone(get(id));
    },
    async deleteVoiceover(id) {
      if (resolve.status === "not_connected" && !actingAs()) {
        get(id).voiceover = null;
        return touch(get(id));
      }
      void process(id, [], (q) => (q.voiceover = null));
      await wait(50);
      return clone(get(id));
    },
    async prompt(id, raw) {
      const p = get(id);
      const text = raw.trim();
      if (!text || text.length > 2000) throw new ApiError("Write what to change, in up to 2000 characters.", 400);
      if (!p.edl || p.status === "processing") throw new ApiError("Wait until your video is ready.", 409);
      needResolve();
      const say = (role: "user" | "assistant", words: string, model: string | null) =>
        (p.messages = [...(p.messages ?? []), { id: uid(), role, text: words, at: now(), model }].slice(-40));
      say("user", text, null);
      const model = models.models.find((m) => m.id === models.selected)?.name ?? null;
      void process(
        id,
        ["planning"],
        (q) => {
          q.planModel = model;
          // Demo data: ask for something with "stabilize" to see a warning.
          q.warnings = /stabili[sz]e/i.test(text)
            ? ["DaVinci Resolve could not stabilize shot 2, because the shot is too short."]
            : [];
        },
        (q, stage) => {
          if (stage !== "waiting") return;
          q.edl!.segments.forEach((s) => (s.zoom = { ...s.zoom, to: Math.min(1.4, s.zoom.to + 0.06) }));
          q.ops = [...(q.ops ?? []), { do: "item", shot: "all", call: "SetCDL", args: [] }];
          say("assistant", "Done. I warmed up the colors in every shot and pushed in a little closer. Your captions and sounds are the same.", model);
        },
      );
      await wait(50);
      return clone(p);
    },
    async cancel(id) {
      await wait(200);
      const p = get(id);
      runs.set(id, (runs.get(id) ?? 0) + 1);
      p.status = p.render ? "ready" : "draft";
      p.stage = null;
      p.progress = null;
      return touch(p);
    },
  };
}
