/**
 * The reaction of every button, link and tappable row to a press: a ripple of light from the touch point, a
 * springy press and release, and a sheen with a soft ring on primary actions. One listener on the document
 * does it all, so new buttons get it for free. Styles are under "Press effects" in styles.css.
 */

const HOSTS = 'button, a[href], [role="button"], summary, label.model-row, label.pick, label.switch';
const OFF = ':disabled, [aria-disabled="true"], [aria-busy="true"], .is-disabled, .is-busy';
const PRIMARY = ".btn-primary";

type Box = { left: number; top: number; width: number; height: number };

/** A circle around the touch point that is just big enough to cover the whole control. */
export function rippleCircle(box: Box, x: number, y: number) {
  const cx = Math.min(box.width, Math.max(0, x - box.left));
  const cy = Math.min(box.height, Math.max(0, y - box.top));
  const r = Math.ceil(Math.hypot(Math.max(cx, box.width - cx), Math.max(cy, box.height - cy)));
  return { left: cx - r, top: cy - r, size: r * 2 };
}

/** Every control sinks by about the same few pixels, whether it is a small icon or a full-width row. */
export function pressScale(width: number, height: number) {
  const longest = Math.max(width, height, 1);
  return Math.round((1 - Math.min(0.1, Math.max(0.006, 7 / longest))) * 1000) / 1000;
}

/** How far the ring around a primary button grows: the same distance on every side. */
export function ringScale(width: number, height: number, grow = 9) {
  return [1 + (grow * 2) / Math.max(1, width), 1 + (grow * 2) / Math.max(1, height)] as const;
}

/** Keys that press a control: Enter for buttons and links, Space for buttons and tick boxes. */
export function pressesWithKey(key: string, tag: string, type = "") {
  const box = tag === "INPUT" && (type === "checkbox" || type === "radio");
  if (key === " ") return tag === "BUTTON" || tag === "SUMMARY" || box;
  return key === "Enter" && (tag === "BUTTON" || tag === "A" || tag === "SUMMARY");
}

const SPRING = "cubic-bezier(0.34, 1.7, 0.5, 1)";
const OUT = "cubic-bezier(0.16, 1, 0.3, 1)";

function hostOf(target: EventTarget | null): HTMLElement | null {
  const host = target instanceof Element ? target.closest<HTMLElement>(HOSTS) : null;
  if (!host || host.matches(OFF) || host.querySelector(":scope > input:disabled")) return null;
  return host;
}

function part(className: string) {
  const el = document.createElement("span");
  el.className = className;
  el.setAttribute("aria-hidden", "true");
  return el;
}

/** Runs an animation, then calls `then`, also when it is cut short. */
function play(el: Element, frames: Keyframe[], options: KeyframeAnimationOptions, then?: () => void) {
  const a = el.animate(frames, options);
  if (then) a.finished.then(then, then);
  return a;
}

type Press = { host: HTMLElement; guard: HTMLElement | null; hold: Animation | null };

export function startPressFx(doc: Document = document): () => void {
  if (typeof Element.prototype.animate !== "function") return () => {};
  const calm = window.matchMedia("(prefers-reduced-motion: reduce)");
  let press: Press | null = null;

  function layerIn(host: HTMLElement) {
    // The layer is placed against its control. React never sees this attribute, so it stays put.
    if (getComputedStyle(host).position === "static") host.dataset.fx = "";
    const layer = part("fx-layer");
    host.append(layer);
    return layer;
  }

  function down(host: HTMLElement, x: number, y: number, byPointer: boolean) {
    up(false);
    const layer = layerIn(host);
    if (calm.matches) {
      layer.classList.add("fx-tint");
      play(layer, [{ opacity: 1 }, { opacity: 0 }], { duration: 180, easing: "ease-out" }, () => layer.remove());
      return;
    }

    const c = rippleCircle(host.getBoundingClientRect(), x, y);
    const wave = part("fx-wave");
    Object.assign(wave.style, { left: `${c.left}px`, top: `${c.top}px`, width: `${c.size}px`, height: `${c.size}px` });
    layer.append(wave);
    play(
      wave,
      [
        { transform: "scale(0.08)", opacity: 1 },
        { transform: "scale(0.8)", opacity: 0.8, offset: 0.5 },
        { transform: "scale(1)", opacity: 0 },
      ],
      { duration: 620, easing: OUT },
      () => layer.remove(),
    );

    let guard: HTMLElement | null = null;
    if (byPointer) {
      // The control shrinks a little, so a press on its very edge could end just outside it and be lost.
      // This invisible margin keeps the release on the control.
      guard = part("fx-guard");
      host.append(guard);
    }
    const hold = host.animate([{ scale: 1 }, { scale: pressScale(host.offsetWidth, host.offsetHeight) }], {
      duration: 110,
      easing: OUT,
      fill: "forwards",
    });
    press = { host, guard, hold };
  }

  function up(landed: boolean) {
    if (!press) return;
    const { host, guard, hold } = press;
    press = null;
    // The click comes right after the release: keep the margin until it has been delivered.
    if (guard) setTimeout(() => guard.remove(), 60);
    const from = getComputedStyle(host).scale;
    hold?.cancel();
    if (!host.isConnected) return;
    host.animate([{ scale: from === "none" ? 1 : from }, { scale: 1 }], { duration: 420, easing: SPRING });
    if (landed && host.matches(PRIMARY)) shine(host);
  }

  function shine(host: HTMLElement) {
    const layer = layerIn(host);
    const sheen = part("fx-sheen");
    layer.append(sheen);
    play(
      sheen,
      [{ transform: "translateX(-120%) skewX(-18deg)" }, { transform: "translateX(320%) skewX(-18deg)" }],
      { duration: 560, easing: "cubic-bezier(0.3, 0.1, 0.3, 1)" },
      () => layer.remove(),
    );
    const ring = part("fx-ring");
    host.append(ring);
    const [sx, sy] = ringScale(host.offsetWidth, host.offsetHeight);
    play(
      ring,
      [
        { transform: "scale(1)", opacity: 0.55 },
        { transform: `scale(${sx}, ${sy})`, opacity: 0 },
      ],
      { duration: 520, easing: OUT },
      () => ring.remove(),
    );
  }

  const onPointerDown = (e: PointerEvent) => {
    if (e.button !== 0 || !e.isPrimary) return;
    const host = hostOf(e.target);
    if (host) down(host, e.clientX, e.clientY, true);
  };
  const onPointerUp = (e: PointerEvent) => {
    if (!press) return;
    // A finger keeps its first target, so look at what is under it now.
    const under = doc.elementFromPoint(e.clientX, e.clientY);
    up(Boolean(under && press.host.contains(under)));
  };
  const onKeyDown = (e: KeyboardEvent) => {
    if (e.repeat || e.ctrlKey || e.metaKey || e.altKey || !(e.target instanceof Element)) return;
    if (!pressesWithKey(e.key, e.target.tagName, e.target.getAttribute("type") ?? "")) return;
    const host = hostOf(e.target);
    if (!host) return;
    const b = host.getBoundingClientRect();
    down(host, b.left + b.width / 2, b.top + b.height / 2, false);
  };
  const onKeyUp = () => up(true);
  const letGo = () => up(false);

  const opts = { capture: true, passive: true };
  doc.addEventListener("pointerdown", onPointerDown, opts);
  doc.addEventListener("pointerup", onPointerUp, opts);
  doc.addEventListener("pointercancel", letGo, opts);
  doc.addEventListener("dragstart", letGo, opts);
  doc.addEventListener("keydown", onKeyDown, opts);
  doc.addEventListener("keyup", onKeyUp, opts);
  window.addEventListener("blur", letGo);
  return () => {
    letGo();
    doc.removeEventListener("pointerdown", onPointerDown, opts);
    doc.removeEventListener("pointerup", onPointerUp, opts);
    doc.removeEventListener("pointercancel", letGo, opts);
    doc.removeEventListener("dragstart", letGo, opts);
    doc.removeEventListener("keydown", onKeyDown, opts);
    doc.removeEventListener("keyup", onKeyUp, opts);
    window.removeEventListener("blur", letGo);
  };
}
