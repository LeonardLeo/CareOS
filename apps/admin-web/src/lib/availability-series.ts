/** Expand a bounded weekly UTC pattern into explicit half-open availability intervals. */
import type { AvailabilityWindow } from "./api";

const DAY = 86_400_000;
export interface Series {
  first: string;
  last: string;
  weekdays: number[];
  start: string;
  end: string;
  available: boolean;
}

function date(value: string): number {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) throw new Error("invalid");
  const stamp = Date.parse(value + "T00:00:00Z");
  if (!Number.isFinite(stamp) || new Date(stamp).toISOString().slice(0, 10) !== value) throw new Error("invalid");
  return stamp;
}
function minutes(value: string): number {
  if (!/^([01]\d|2[0-3]):[0-5]\d$/.test(value)) throw new Error("invalid");
  return Number(value.slice(0, 2)) * 60 + Number(value.slice(3, 5));
}

export function expandSeries(series: Series, existing: AvailabilityWindow[]): AvailabilityWindow[] {
  const first = date(series.first), last = date(series.last);
  const start = minutes(series.start), end = minutes(series.end);
  const weekdays = new Set(series.weekdays);
  if (last < first || last - first > 89 * DAY || start === end ||
      weekdays.size === 0 || [...weekdays].some((day) => !Number.isInteger(day) || day < 0 || day > 6) ||
      typeof series.available !== "boolean") throw new Error("invalid");
  const generated: AvailabilityWindow[] = [];
  for (let day = first; day <= last; day += DAY) {
    if (!weekdays.has(new Date(day).getUTCDay())) continue;
    generated.push({
      start: new Date(day + start * 60_000).toISOString(),
      end: new Date(day + end * 60_000 + (end < start ? DAY : 0)).toISOString(),
      available: series.available,
    });
  }
  if (!generated.length) throw new Error("empty");
  if (existing.length + generated.length > 100) throw new Error("limit");
  const all = [...existing, ...generated].map((window) => ({
    from: Date.parse(window.start), to: Date.parse(window.end),
  })).sort((a,b) => a.from - b.from);
  if (all.some((window) => !Number.isFinite(window.from) || !Number.isFinite(window.to) || window.to <= window.from)) throw new Error("invalid");
  let previousEnd = -Infinity;
  for (const interval of all) {
    if (interval.from < previousEnd) throw new Error("overlap");
    previousEnd = interval.to;
  }
  return generated;
}
