import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import ts from "typescript";
const source = await readFile(new URL("../src/lib/availability-series.ts", import.meta.url), "utf8");
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
});
const { expandSeries, overlayUnavailable } = await import("data:text/javascript;base64," + Buffer.from(outputText).toString("base64"));
const base = { first:"2026-12-07",last:"2026-12-14",weekdays:[1],start:"22:00",end:"02:00",available:true };
const result = expandSeries(base, []);
assert.equal(result.length,2);
assert.equal(result[0].start,"2026-12-07T22:00:00.000Z");
assert.equal(result[0].end,"2026-12-08T02:00:00.000Z");
assert.equal(result[1].end,"2026-12-15T02:00:00.000Z");
assert.equal(expandSeries({...base,weekdays:[1,1]},[]).length,2);
assert.equal(expandSeries({...base,available:false},[])[0].available,false);
assert.throws(()=>expandSeries(base,[result[0]]),/overlap/);
assert.equal(expandSeries(base,[{start:"2026-12-07T21:00Z",end:"2026-12-07T22:00Z",available:false}]).length,2);
for(const change of [{first:"2026-02-30"},{last:"2027-12-01"},{last:"2026-12-06"},{weekdays:[]},{weekdays:[7]},{start:"24:00"},{start:"02:00"},{end:"03:90"}]) {
  assert.throws(()=>expandSeries({...base,...change},[]),/invalid/);
}
assert.throws(()=>expandSeries({...base,first:"2026-12-08",last:"2026-12-08"},[]),/empty/);
const existing=Array.from({length:99},(_,i)=>({start:new Date(Date.UTC(2026,0,1,i)).toISOString(),end:new Date(Date.UTC(2026,0,1,i+1)).toISOString(),available:false}));
assert.throws(()=>expandSeries(base,existing),/limit/);
const snapshot=JSON.stringify(existing);
assert.equal(expandSeries({...base,last:"2026-12-07"},existing).length,1);
assert.equal(JSON.stringify(existing),snapshot);
console.log("Availability series checks passed: overnight intervals, bounds, overlap, adjacency and capacity.");


const iso = (s) => new Date(s).toISOString();
const record = (start,end,available=true) => ({start:iso(start),end:iso(end),available});
const old = [record("2026-12-07T22:00Z","2026-12-08T02:00Z"),record("2026-12-14T22:00Z","2026-12-15T02:00Z")];
const oldSnapshot=JSON.stringify(old);
const split=overlayUnavailable("2026-12-07T23:00Z","2026-12-08T00:00Z",old);
assert.deepEqual(split,[
  record("2026-12-07T22:00Z","2026-12-07T23:00Z"),
  record("2026-12-07T23:00Z","2026-12-08T00:00Z",false),
  record("2026-12-08T00:00Z","2026-12-08T02:00Z"),
  old[1],
]);
assert.equal(JSON.stringify(old),oldSnapshot);
assert.deepEqual(overlayUnavailable("2026-12-07T23:00Z","2026-12-08T00:00Z",split),split);
assert.deepEqual(overlayUnavailable("2026-12-07T21:00Z","2026-12-15T03:00Z",old),[record("2026-12-07T21:00Z","2026-12-15T03:00Z",false)]);
assert.equal(overlayUnavailable("2026-12-08T02:00Z","2026-12-08T04:00Z",old).length,3);
assert.equal(overlayUnavailable("2026-12-01T02:00Z","2026-12-01T04:00Z",[]).length,1);
assert.throws(()=>overlayUnavailable("2026-12-08T02:00Z","2026-12-08T02:00Z",old),/invalid/);
assert.throws(()=>overlayUnavailable("bad","2026-12-08T02:00Z",old),/invalid/);
assert.throws(()=>overlayUnavailable("2026-12-08T02:00Z","2026-12-08T04:00Z",[old[0],old[0]]),/invalid/);
assert.throws(()=>overlayUnavailable("2026-12-08T02:00Z","2026-12-08T04:00Z",Array.from({length:100},(_,i)=>record(new Date(Date.UTC(2026,0,i+1)),new Date(Date.UTC(2026,0,i+2))))),/limit/);
console.log("Date-specific absence checks passed: split, preserve, repeat, replace, adjacency, empty, invalid and capacity.");
