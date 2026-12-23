import { describe, expect, it } from "vitest";
import { pressScale, pressesWithKey, ringScale, rippleCircle } from "./pressFx";

const box = { left: 100, top: 50, width: 200, height: 40 };

describe("rippleCircle", () => {
  it("covers the control from the middle and from a corner", () => {
    const mid = rippleCircle(box, 200, 70);
    expect(mid.size / 2).toBe(Math.ceil(Math.hypot(100, 20)));
    expect(mid.left + mid.size / 2).toBe(100);
    const corner = rippleCircle(box, 100, 50);
    expect(corner.size / 2).toBe(Math.ceil(Math.hypot(200, 40)));
  });
  it("keeps the centre inside when the point is outside", () => {
    const c = rippleCircle(box, 0, 500);
    expect(c.left + c.size / 2).toBe(0);
    expect(c.top + c.size / 2).toBe(40);
  });
});

describe("press and ring size", () => {
  it("sinks small and wide controls by a few pixels", () => {
    expect(pressScale(40, 40)).toBe(0.9);
    expect(pressScale(200, 52)).toBeCloseTo(0.965);
    expect(700 * (1 - pressScale(700, 60))).toBeLessThan(8);
    expect(pressScale(0, 0)).toBeGreaterThan(0.8);
  });
  it("grows the ring by the same distance on every side", () => {
    const [sx, sy] = ringScale(200, 50, 10);
    expect(200 * (sx - 1)).toBeCloseTo(20);
    expect(50 * (sy - 1)).toBeCloseTo(20);
  });
});

describe("pressesWithKey", () => {
  it("reacts only where the key really presses something", () => {
    expect(pressesWithKey("Enter", "A")).toBe(true);
    expect(pressesWithKey(" ", "A")).toBe(false);
    expect(pressesWithKey(" ", "BUTTON")).toBe(true);
    expect(pressesWithKey(" ", "INPUT", "checkbox")).toBe(true);
    expect(pressesWithKey(" ", "INPUT", "text")).toBe(false);
    expect(pressesWithKey("Enter", "TEXTAREA")).toBe(false);
    expect(pressesWithKey("a", "BUTTON")).toBe(false);
  });
});
