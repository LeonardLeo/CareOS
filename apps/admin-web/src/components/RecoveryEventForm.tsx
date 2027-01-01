"use client";

import { useState } from "react";
import { RecoveryForm } from "./RecoveryForm";
import type { RecoveryEventKind } from "@/lib/api";

type Labels = {
  type: string; preservation: string; registration: string; transfer: string;
  investigation: string; note: string; noteHelp: string; artifact: string;
  digest: string; custodian: string; previous: string; submit: string;
  error: string; busy: string;
};

export function RecoveryEventForm({ caseId, eventReference, labels }: {
  caseId: string; eventReference: string; labels: Labels;
}) {
  const [kind, setKind] = useState<RecoveryEventKind>("preservation_requested");
  const custody = kind === "external_artifact_registered" || kind === "external_transfer_recorded";
  return <RecoveryForm action="/api/exceptions/recovery/event" errorMessage={labels.error} busyMessage={labels.busy}>
    <input type="hidden" name="case_id" value={caseId} />
    <input type="hidden" name="event_reference" value={eventReference} />
    <label htmlFor="event-kind" className="field__label">{labels.type}</label>
    <select id="event-kind" name="kind" value={kind} onChange={event => setKind(event.target.value as RecoveryEventKind)} className="field__input">
      <option value="preservation_requested">{labels.preservation}</option>
      <option value="external_artifact_registered">{labels.registration}</option>
      <option value="external_transfer_recorded">{labels.transfer}</option>
      <option value="investigation_note">{labels.investigation}</option>
    </select>
    <label htmlFor="event-note" className="field__label">{labels.note}</label>
    <textarea id="event-note" name="note" required maxLength={1000} rows={3} className="field__input" aria-describedby="event-note-help" />
    <p id="event-note-help" className="muted small">{labels.noteHelp}</p>
    {custody && <>
      <label htmlFor="artifact-ref" className="field__label">{labels.artifact}</label>
      <input id="artifact-ref" name="artifact_reference" required maxLength={80} className="field__input" />
      <label htmlFor="artifact-digest" className="field__label">{labels.digest}</label>
      <input id="artifact-digest" name="sha256" required minLength={64} maxLength={64} pattern="[a-fA-F0-9]{64}" className="field__input" />
      <label htmlFor="custodian-ref" className="field__label">{labels.custodian}</label>
      <input id="custodian-ref" name="custodian_reference" required maxLength={80} className="field__input" />
      {kind === "external_transfer_recorded" && <>
        <label htmlFor="previous-custodian" className="field__label">{labels.previous}</label>
        <input id="previous-custodian" name="previous_custodian_reference" required maxLength={80} className="field__input" />
      </>}
    </>}
    <button type="submit" className="button button--secondary">{labels.submit}</button>
  </RecoveryForm>;
}
