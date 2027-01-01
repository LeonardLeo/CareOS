/** UTC interval layout. Half-open intervals are clipped to each visible day. */

export interface Interval {
  id: string;
  start: string;
  end: string;
}

export interface Segment<T extends Interval> {
  visit: T;
  from: number;
  to: number;
  lane: number;
  left: number;
  width: number;
}

const DAY_MS = 86_400_000;

export function layoutDays<T extends Interval>(visits: T[], startDate: string, days: number) {
  const start = Date.parse(startDate + "T00:00:00Z");
  if (!Number.isFinite(start) || new Date(start).toISOString().slice(0, 10) !== startDate ||
      !Number.isInteger(days) || days < 1 || days > 31) {
    throw new Error("Invalid schedule window");
  }
  const parsed = visits.map((visit) => {
    const from = Date.parse(visit.start);
    const to = Date.parse(visit.end);
    if (!Number.isFinite(from) || !Number.isFinite(to) || to <= from) {
      throw new Error("Invalid visit interval");
    }
    return { visit, from, to };
  });
  return Array.from({ length: days }, (_, index) => {
    const dayStart = start + index * DAY_MS;
    const dayEnd = dayStart + DAY_MS;
    const segments = parsed
      .filter(({ from, to }) => from < dayEnd && to > dayStart)
      .map(({ visit, from, to }) => ({
        visit, from: Math.max(dayStart, from), to: Math.min(dayEnd, to),
      }))
      .sort((a, b) => a.from - b.from || a.to - b.to || a.visit.id.localeCompare(b.visit.id));
    const laneEnds: number[] = [];
    const placed: Segment<T>[] = segments.map((segment) => {
      let lane = laneEnds.findIndex((end) => end <= segment.from);
      if (lane === -1) lane = laneEnds.length;
      laneEnds[lane] = segment.to;
      return {
        ...segment,
        lane,
        left: (segment.from - dayStart) / DAY_MS * 100,
        width: (segment.to - segment.from) / DAY_MS * 100,
      };
    });
    return { date: new Date(dayStart), segments: placed, lanes: Math.max(1, laneEnds.length) };
  });
}
