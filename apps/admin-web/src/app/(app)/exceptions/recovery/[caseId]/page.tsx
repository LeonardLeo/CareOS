import { randomUUID } from "node:crypto";
import Link from "next/link";
import { RecoveryForm } from "@/components/RecoveryForm";
import { Card, ErrorNote, SeverityBadge } from "@/components/ui";
import { api } from "@/lib/api";
import { translatorFor } from "@/lib/i18n";
import { getLocale } from "@/lib/locale";
import { getSession } from "@/lib/session";

export const dynamic = "force-dynamic";

const reasons = {
  account_unavailable: "recoveryAccount",
  unlinked_evidence: "recoveryUnlinked",
  delivery_refused: "recoveryRefused",
  other: "recoveryOther",
} as const;

const eventLabels = {
  preservation_requested: "recoveryPreservation",
  external_artifact_registered: "recoveryArtifact",
  external_transfer_recorded: "recoveryTransfer",
  investigation_note: "recoveryInvestigation",
} as const;
const dispositions = {
  external_followup: "recoveryExternalFollowup",
  evidence_unavailable: "recoveryUnavailable",
  duplicate_report: "recoveryDuplicate",
  referred_for_correction: "recoveryCorrection",
} as const;

export default async function RecoveryCasePage({ params, searchParams }: {
  params: Promise<{ caseId: string }>;
  searchParams: Promise<{ event_error?: string }>;
}) {
  const session = await getSession();
  if (!session) return null;
  const t = translatorFor(await getLocale());
  const { caseId } = await params;
  const { event_error } = await searchParams;
  try {
    const item = await api.offlineRecovery(session.token, caseId);
    const report = item.report;
    const canWrite = !item.resolved_at && ["owner_admin", "scheduler", "clinical_supervisor"].includes(session.role);
    const fields = [
      [t("recoveryReference"), report.office_reference],
      [t("recoveryReason"), t(reasons[report.reason])],
      [t("recoveryVisit"), report.visit_id ?? t("recoveryUnknown")],
      [t("recoveryDeviceReference"), report.device_action_reference ?? t("recoveryUnknown")],
      [t("recoveryRecordedBy"), item.recorded_by_user_id],
      [t("recoveryRecordedAt"), new Date(item.recorded_at).toISOString()],
    ];
    return (
      <>
        <header className="page-header">
          <div><h1 className="page-title">{t("recoveryTitle")}</h1><p className="page-subtitle">{t("recoveryNotice")}</p></div>
          <Link href="/exceptions/recovery" className="button button--secondary">{t("recoveryHistory")}</Link>
        </header>
        <Card title={t("recoveryOpen")}>
          <dl className="assignment-summary">
            {fields.map(([label, value]) => <div key={label} style={{ minWidth: 0, overflowWrap: "anywhere" }}><dt className="muted small">{label}</dt><dd>{value}</dd></div>)}
          </dl>
          <p className="muted small">{t("recoveryNote")}</p>
          <p style={{ overflowWrap: "anywhere", whiteSpace: "pre-wrap" }}>{report.note}</p>
        </Card>
        <Card title={t("recoveryTimeline")}>
          <p className="muted small">{t("recoveryCustodyNotice")}</p>
          {event_error && <ErrorNote title={t("recoveryEventError")} />}
          {item.events.length === 0 && <p className="muted">{t("recoveryNoEvents")}</p>}
          {item.events_truncated && <p className="muted small">{t("recoveryTruncated")}</p>}
          {item.events.map(({event, sequence, recorded_at, recorded_by_user_id}) => (
            <div key={event.event_reference} className="suggestion">
              <div className="suggestion__name">#{sequence} · {t(eventLabels[event.kind])}</div>
              <p className="small muted">{new Date(recorded_at).toISOString()} · {recorded_by_user_id}</p>
              <p style={{overflowWrap: "anywhere", whiteSpace: "pre-wrap"}}>{event.note}</p>
              {event.artifact_reference && <dl className="assignment-summary" style={{overflowWrap:"anywhere"}}>
                <div><dt>{t("recoveryArtifactRef")}</dt><dd>{event.artifact_reference}</dd></div>
                <div><dt>{t("recoveryDigest")}</dt><dd>{event.sha256}</dd></div>
                <div><dt>{t("recoveryCustodian")}</dt><dd>{event.custodian_reference}</dd></div>
                {event.previous_custodian_reference && <div><dt>{t("recoveryPreviousCustodian")}</dt><dd>{event.previous_custodian_reference}</dd></div>}
              </dl>}
            </div>
          ))}
          {canWrite && <RecoveryForm action="/api/exceptions/recovery/event" errorMessage={t("recoveryEventError")} busyMessage={t("recoverySubmitting")}>
            <input type="hidden" name="case_id" value={caseId} />
            <input type="hidden" name="event_reference" value={randomUUID()} />
            <label htmlFor="event-kind" className="field__label">{t("recoveryEventKind")}</label>
            <select id="event-kind" name="kind" className="field__input">
              {Object.entries(eventLabels).map(([value, key]) => <option key={value} value={value}>{t(key)}</option>)}
            </select>
            <label htmlFor="event-note" className="field__label">{t("recoveryNote")}</label>
            <textarea id="event-note" name="note" required maxLength={1000} rows={3} className="field__input" />
            <p className="muted small">{t("recoveryNoteHelp")}</p>
            <label htmlFor="artifact-ref" className="field__label">{t("recoveryArtifactRef")}</label>
            <input id="artifact-ref" name="artifact_reference" maxLength={80} className="field__input" />
            <label htmlFor="artifact-digest" className="field__label">{t("recoveryDigest")}</label>
            <input id="artifact-digest" name="sha256" minLength={64} maxLength={64} className="field__input" />
            <label htmlFor="custodian-ref" className="field__label">{t("recoveryCustodian")}</label>
            <input id="custodian-ref" name="custodian_reference" maxLength={80} className="field__input" />
            <label htmlFor="previous-custodian" className="field__label">{t("recoveryPreviousCustodian")}</label>
            <input id="previous-custodian" name="previous_custodian_reference" maxLength={80} className="field__input" />
            <button type="submit" className="button button--secondary">{t("recoveryEventAdd")}</button>
          </RecoveryForm>}
        </Card>
        <Card title={t("resolutionNote")}>
          {item.resolved_at ? <>
            <SeverityBadge severity="neutral">{t("resolved")}</SeverityBadge>
            <p>{t("recoveryClosed")}</p>
            <p>{t("recoveryDisposition")}: {item.disposition ? t(dispositions[item.disposition]) : t("recoveryLegacyClosure")}</p>
            <p style={{ overflowWrap: "anywhere" }}>{item.resolution_note}</p>
          </> : ["owner_admin", "scheduler", "clinical_supervisor"].includes(session.role) ? (
            <form method="post" action="/api/exceptions/resolve" className="stack">
              <input type="hidden" name="exception_id" value={caseId} />
              <label className="field__label" htmlFor="recovery-disposition">{t("recoveryDisposition")}</label>
              <select id="recovery-disposition" name="recovery_disposition" required className="field__input">
                <option value="">—</option>
                {Object.entries(dispositions).map(([value, key]) => <option key={value} value={value}>{t(key)}</option>)}
              </select>
              <label className="field__label" htmlFor="recovery-outcome">{t("recoveryOutcome")}</label>
              <textarea className="field__input" id="recovery-outcome" name="note" required rows={4} maxLength={2000} />
              <p className="muted small">{t("recoveryCloseNotice")}</p>
              <button type="submit" className="button">{t("recoveryClose")}</button>
            </form>
          ) : <p>{t("offlineReviewReadOnly")}</p>}
        </Card>
      </>
    );
  } catch {
    return <ErrorNote title={t("couldNotLoadExceptions")} />;
  }
}
