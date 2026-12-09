"use client";

import { useState } from "react";
import type { AvailabilityWindow } from "@/lib/api";
import { expandSeries, type Series } from "@/lib/availability-series";
import { translatorFor, type Locale } from "@/lib/i18n";

export function AvailabilitySeriesForm({ caregiverId, windows, locale }: {
  caregiverId: string;
  windows: AvailabilityWindow[];
  locale: Locale;
}) {
  const t = translatorFor(locale);
  const [series, setSeries] = useState<Series>({
    first: "", last: "", weekdays: [], start: "09:00", end: "17:00", available: true,
  });
  const update = <K extends keyof Series,>(key: K, value: Series[K]) =>
    setSeries((previous) => ({ ...previous, [key]: value }));
  let generated: AvailabilityWindow[] = [];
  let problem: string | undefined;
  if (series.first && series.last && series.weekdays.length) {
    try { generated = expandSeries(series, windows); }
    catch (error) {
      problem = error instanceof Error && error.message === "overlap" ? t("seriesOverlap")
        : error instanceof Error && error.message === "limit" ? t("availabilityLimit")
        : t("seriesInvalid");
    }
  }
  const firstInterval = generated[0];
  const lastInterval = generated.at(-1);
  const ready = Boolean(firstInterval && lastInterval && !problem);
  return (
    <form method="post" action="/api/availability" className="stack">
      <input type="hidden" name="caregiver" value={caregiverId} />
      <input type="hidden" name="expected" value={JSON.stringify(windows)} />
      <input type="hidden" name="operation" value="series" />
      <div className="grid-2">
        <div className="field">
          <label className="field__label" htmlFor="series-first">{t("seriesFirst")}</label>
          <input className="field__input" type="date" id="series-first" name="first" value={series.first} required onChange={(e) => update("first", e.target.value)} />
        </div>
        <div className="field">
          <label className="field__label" htmlFor="series-last">{t("seriesLast")}</label>
          <input className="field__input" type="date" id="series-last" name="last" min={series.first || undefined} value={series.last} required onChange={(e) => update("last", e.target.value)} />
        </div>
      </div>
      <fieldset className="series-weekdays">
        <legend className="field__label">{t("seriesWeekdays")}</legend>
        {[1, 2, 3, 4, 5, 6, 0].map((day) => {
          const label = new Intl.DateTimeFormat(locale, { weekday: "short", timeZone: "UTC" }).format(new Date(Date.UTC(2026, 0, 4 + day)));
          return (
            <label key={day} className="series-day">
              <input type="checkbox" name="weekday" value={day} checked={series.weekdays.includes(day)} onChange={(e) => update("weekdays", e.target.checked ? [...series.weekdays, day] : series.weekdays.filter((d) => d !== day))} />
              <span>{label}</span>
            </label>
          );
        })}
      </fieldset>
      <div className="grid-2">
        <div className="field">
          <label className="field__label" htmlFor="series-start">{t("availabilityStart")}</label>
          <input className="field__input" type="time" id="series-start" name="start" required value={series.start} onChange={(e) => update("start", e.target.value)} />
        </div>
        <div className="field">
          <label className="field__label" htmlFor="series-end">{t("availabilityEnd")}</label>
          <input className="field__input" type="time" id="series-end" name="end" required value={series.end} onChange={(e) => update("end", e.target.value)} />
        </div>
      </div>
      <div className="field">
        <label className="field__label" htmlFor="series-available">{t("colStatus")}</label>
        <select className="field__input" id="series-available" name="available" value={String(series.available)} onChange={(e) => update("available", e.target.value === "true")}>
          <option value="true">{t("availabilityAvailable")}</option>
          <option value="false">{t("availabilityUnavailable")}</option>
        </select>
      </div>
      <p className="muted small">{t("seriesOvernight")}</p>
      {problem && <p role="alert" className="error-note">{problem}</p>}
      <div className="series-preview" aria-live="polite">
        {ready && firstInterval && lastInterval ? <>
          <strong>{t("seriesPreviewCount", { count: generated.length })}</strong>
          <span className="small">{t("seriesPreviewRange", { first: firstInterval.start.slice(0, 16).replace("T", " "), last: lastInterval.end.slice(0, 16).replace("T", " ") })}</span>
        </> : <span className="muted small">{t("seriesPreviewEmpty")}</span>}
      </div>
      <button className="button" type="submit" disabled={!ready}>{t("seriesSave")}</button>
    </form>
  );
}
