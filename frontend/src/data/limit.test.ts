import { describe, expect, it } from "vitest";
import { createLimiter } from "./limit";

function deferred() {
  let resolve: () => void = () => undefined;
  const promise = new Promise<void>((r) => {
    resolve = r;
  });
  return { promise, resolve };
}

describe("createLimiter", () => {
  it("never runs more than max tasks at once and starts the rest in order", async () => {
    const limit = createLimiter(2);
    const gates = [deferred(), deferred(), deferred(), deferred()];
    const started: number[] = [];
    let running = 0;
    let peak = 0;
    const all = gates.map((gate, i) =>
      limit(async () => {
        started.push(i);
        running += 1;
        peak = Math.max(peak, running);
        await gate.promise;
        running -= 1;
        return i;
      }),
    );
    await Promise.resolve();
    expect(started).toEqual([0, 1]);
    gates[1]?.resolve();
    await new Promise((r) => setTimeout(r, 0));
    expect(started).toEqual([0, 1, 2]);
    for (const g of gates) g.resolve();
    expect(await Promise.all(all)).toEqual([0, 1, 2, 3]);
    expect(started).toEqual([0, 1, 2, 3]);
    expect(peak).toBe(2);
  });

  it("hands a freed slot to the next waiter, so a caller arriving meanwhile cannot overtake", async () => {
    // Task A's slot is freed in one job; the waiter it wakes resumes in a later one. Task B's own
    // continuation runs in between and asks for a slot: it must queue, not run beside them.
    const limit = createLimiter(2);
    const gateA = deferred();
    const gateB = deferred();
    const tick = () => new Promise((r) => setTimeout(r, 0));
    let running = 0;
    let peak = 0;
    const enter = () => {
      running += 1;
      peak = Math.max(peak, running);
    };
    const short = async () => {
      enter();
      await tick();
      running -= 1;
    };
    let late: Promise<void> | undefined;
    // A returns the gate itself, so the limiter's release for A is queued as soon as it opens.
    const a = limit(() => {
      enter();
      void gateA.promise.then(() => {
        running -= 1;
      });
      return gateA.promise;
    });
    // B wakes after A's release and asks for a slot while it is still running.
    const b = limit(async () => {
      enter();
      await gateB.promise;
      late = limit(short);
      await tick();
      running -= 1;
    });
    const waiter = limit(short);
    await Promise.resolve();
    gateA.resolve();
    gateB.resolve();
    await Promise.all([a, b, waiter]);
    await late;
    expect(peak).toBe(2);
  });

  it("frees its slot when a task fails", async () => {
    const limit = createLimiter(1);
    await expect(limit(() => Promise.reject(new Error("boom")))).rejects.toThrow("boom");
    expect(await limit(() => Promise.resolve("next"))).toBe("next");
  });

  it("refuses a nonsensical limit", () => {
    expect(() => createLimiter(0)).toThrow();
    expect(() => createLimiter(1.5)).toThrow();
  });
});
