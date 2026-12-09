import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import ts from "typescript";

const source = await readFile(new URL("../src/lib/schedule-layout.ts", import.meta.url), "utf8");
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
});
const { layoutDays } = await import("data:text/javascript;base64," + Buffer.from(outputText).toString("base64"));
const visit = (id, start, end) => ({ id, start, end });
const rows = [
  visit("carry", "2026-12-07T23:00Z", "2026-12-08T02:00Z"),
  visit("night", "2026-12-08T23:00Z", "2026-12-09T03:00Z"),
  visit("early", "2026-12-08T01:00Z", "2026-12-08T04:00Z"),
  visit("adjacent", "2026-12-08T04:00Z", "2026-12-08T05:00Z"),
  visit("outside", "2026-12-07T20:00Z", "2026-12-08T00:00Z"),
  visit("whole", "2026-12-09T00:00Z", "2026-12-10T00:00Z"),
  visit("right", "2026-12-10T00:00Z", "2026-12-10T02:00Z"),
  visit("offset", "2026-12-08T14:00+02:00", "2026-12-08T15:00+02:00"),
];
const days = layoutDays(rows, "2026-12-08", 2);
const get = (day, id) => days[day].segments.find((s) => s.visit.id === id);
const close = (a,b) => assert.ok(Math.abs(a-b) < 1e-9, `${a} != ${b}`);
assert.equal(days.length, 2);
assert.equal(days[0].segments.length, 5);
assert.equal(days[1].segments.length, 2);
assert.equal(days[0].lanes, 2);
assert.equal(days[1].lanes, 2);
close(get(0,"carry").left, 0);
close(get(0,"carry").width, 2/24*100);
close(get(0,"night").left, 23/24*100);
close(get(0,"night").width, 1/24*100);
close(get(1,"night").left, 0);
close(get(1,"night").width, 3/24*100);
close(get(1,"whole").width, 100);
close(get(0,"offset").left, 50);
assert.notEqual(get(0,"carry").lane, get(0,"early").lane);
assert.equal(get(0,"adjacent").lane, 0);
assert.equal(get(0,"outside"), undefined);
assert.equal(get(1,"right"), undefined);
assert.deepEqual(layoutDays([...rows].reverse(), "2026-12-08", 2), days);
assert.equal(layoutDays([], "2026-12-08", 1)[0].lanes, 1);
for (const bad of ["2026-02-30", "invalid"]) assert.throws(() => layoutDays([], bad, 1));
for (const count of [0,32,1.5]) assert.throws(() => layoutDays([], "2026-12-08", count));
assert.throws(() => layoutDays([visit("bad","2026-12-08T08:00Z","2026-12-08T08:00Z")], "2026-12-08", 1));
for (const day of days) {
  for (const s of day.segments) {
    assert.ok(s.left >= 0 && s.width > 0 && s.left + s.width <= 100 + 1e-9);
    for (const other of day.segments) {
      if (other !== s && other.lane === s.lane) assert.ok(other.to <= s.from || s.to <= other.from);
    }
  }
}
console.log("Schedule layout checks passed: UTC, midnight, clipping, offsets, concurrent lanes, determinism and invalid intervals.");
