import "fake-indexeddb/auto";
import { describe, expect, it } from "vitest";
import { IndexedDbOutboxStorage, cacheSchedule, clearCachedPhi, readCachedSchedule } from "../src/lib/storage";

describe("durable local isolation", () => {
  it("allocates unique monotonic sequence numbers under concurrent writers", async () => {
    const first = new IndexedDbOutboxStorage();
    const second = new IndexedDbOutboxStorage();
    const numbers = await Promise.all(Array.from({ length: 20 }, (_, i) =>
      (i % 2 ? first : second).nextSequence()));
    expect(new Set(numbers).size).toBe(20);
    const ordered = [...numbers].sort((a, b) => a - b);
    expect(ordered).toEqual(Array.from({ length: 20 }, (_, i) => ordered[0]! + i));
    expect(await first.nextSequence()).toBe(ordered[19]! + 1);
  });

  it("does not expose cached care details to a different account or link legacy cache data", async () => {
    await cacheSchedule([{ id: "synthetic-a" }], "account-a");
    expect(await readCachedSchedule("account-b")).toBeNull();
    expect((await readCachedSchedule("account-a"))?.payload).toEqual([{ id: "synthetic-a" }]);
    await cacheSchedule([{ id: "legacy" }]);
    expect(await readCachedSchedule("account-a")).toBeNull();
    await clearCachedPhi();
    expect(await readCachedSchedule()).toBeNull();
  });
});
