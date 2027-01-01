/** Calendar dates belong to the selected plan, not the browser or server timezone. */
export function planDate(instant: Date, zone: string): string {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: zone, year: "numeric", month: "2-digit", day: "2-digit",
  }).formatToParts(instant);
  const part = (type: string) => parts.find(value => value.type === type)?.value;
  return [part("year"), part("month"), part("day")].join("-");
}

export function addCalendarDays(day: string, count: number): string {
  const date = new Date(day + "T00:00:00Z");
  date.setUTCDate(date.getUTCDate() + count);
  return date.toISOString().slice(0, 10);
}
