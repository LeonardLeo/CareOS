"use client";

import { useState } from "react";
import type { AvailabilityWindow } from "@/lib/api";
import { overlayUnavailable } from "@/lib/availability-series";
import { translatorFor, type Locale } from "@/lib/i18n";

export function AvailabilityLeaveForm({ caregiverId, windows, locale }: {
  caregiverId: string; windows: AvailabilityWindow[]; locale: Locale;
}) {
  const t = translatorFor(locale);
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  let preview: AvailabilityWindow[] | undefined;
  let problem: string | undefined;
  if (start && end) {
    try { preview = overlayUnavailable(start + ":00Z", end + ":00Z", windows); }
    catch (error) { problem = error instanceof Error && error.message === "limit" ? t("availabilityLimit") : t("leaveInvalid"); }
  }
  const affected = start && end && preview ? windows.filter((w) => Date.parse(w.start) < Date.parse(end + ":00Z") && Date.parse(w.end) > Date.parse(start + ":00Z")).length : 0;
  return (
    <form method="post" action="/api/availability" className="stack">
      <input type="hidden" name="caregiver" value={caregiverId} />
      <input type="hidden" name="expected" value={JSON.stringify(windows)} />
      <input type="hidden" name="operation" value="leave" />
      <div className="grid-2">
        <div className="field">
          <label className="field__label" htmlFor="leave-start">{t("leaveStart")}</label>
          <input className="field__input" type="datetime-local" id="leave-start" name="start" value={start} required onChange={(e) => { setStart(e.target.value); setConfirmed(false); }} />
        </div>
        <div className="field">
          <label className="field__label" htmlFor="leave-end">{t("leaveEnd")}</label>
          <input className="field__input" type="datetime-local" id="leave-end" name="end" value={end} required onChange={(e) => { setEnd(e.target.value); setConfirmed(false); }} />
        </div>
      </div>
      {problem && <p role="alert" className="error-note">{problem}</p>}
      {preview && <div className="series-preview" aria-live="polite">
        <strong>{t("leavePreview", { affected, total: preview.length })}</strong>
        <span className="small">{t("leavePreserved")}</span>
      </div>}
      <label className="handover-confirmation">
        <input type="checkbox" name="confirmed" value="yes" required checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} />
        <span>{t("leaveConfirm")}</span>
      </label>
      <button className="button" type="submit" disabled={!preview || !confirmed}>{t("leaveSave")}</button>
    </form>
  );
}
