import { randomUUID } from "node:crypto";
import Link from "next/link";
import { CorrectionRequestForm } from "@/components/CorrectionRequestForm";
import { RecoveryEventForm } from "@/components/RecoveryEventForm";
import { RecoveryAssociationPanel } from "@/components/RecoveryAssociationPanel";
import { AssociationSafetyPanel } from "@/components/AssociationSafetyPanel";
import { RecoveryIntegrityPanel } from "@/components/RecoveryIntegrityPanel";
import { Card, ErrorNote, InfoNote, SeverityBadge } from "@/components/ui";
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
    const [item, integrity] = await Promise.all([
      api.offlineRecovery(session.token, caseId),
      api.recoveryIntegrity(session.token, caseId).catch(() => null),
    ]);
    const report = item.report;
    const held = item.association_hold?.status === "pending" || item.association_hold?.status === "withdrawn";
    const canWrite = !item.resolved_at && ["owner_admin", "scheduler", "clinical_supervisor"].includes(session.role);
    const fields = [
      [t("recoveryReference"), report.office_reference],
      [t("recoveryReason"), t(reasons[report.reason])],
      [t("associationOriginal"), report.visit_id ?? t("recoveryUnknown")],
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
        {held && <AssociationSafetyPanel item={item} t={t} role={session.role} userId={session.userId} />}
        <Card title={t("recoveryOriginalReport")}>
          <dl className="assignment-summary">
            {fields.map(([label, value]) => <div key={label} style={{ minWidth: 0, overflowWrap: "anywhere" }}><dt className="muted small">{label}</dt><dd>{value}</dd></div>)}
          </dl>
          {item.effective_visit_id && <Link className="button button--secondary" href={`/exceptions/reconciliation/${item.effective_visit_id}`}>{t("reconciliationTitle")}</Link>}
          <p className="muted small">{t("recoveryNote")}</p>
          <p style={{ overflowWrap: "anywhere", whiteSpace: "pre-wrap" }}>{report.note}</p>
        </Card>
        {!report.visit_id && <RecoveryAssociationPanel item={item} t={t} role={session.role} userId={session.userId} />}
        {!held && (item.effective_visit_id || item.association_hold) && <AssociationSafetyPanel item={item} t={t} role={session.role} userId={session.userId} />}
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
          {canWrite && <RecoveryEventForm caseId={caseId} eventReference={randomUUID()} labels={{
            type: t("recoveryEventKind"), preservation: t("recoveryPreservation"),
            registration: t("recoveryArtifact"), transfer: t("recoveryTransfer"),
            investigation: t("recoveryInvestigation"), note: t("recoveryNote"),
            noteHelp: t("recoveryNoteHelp"), artifact: t("recoveryArtifactRef"),
            digest: t("recoveryDigest"), custodian: t("recoveryCustodian"),
            previous: t("recoveryPreviousCustodian"), submit: t("recoveryEventAdd"),
            error: t("recoveryEventError"), busy: t("recoverySubmitting"),
          }} />}
        </Card>
        {integrity ? <RecoveryIntegrityPanel view={integrity} caseId={caseId} closed={!!item.resolved_at} t={t} role={session.role} userId={session.userId} /> : <ErrorNote title={t("integrityUnavailable")} />}
        <Card title={t("resolutionNote")}>
          {item.resolved_at ? <>
            <SeverityBadge severity="neutral">{t("resolved")}</SeverityBadge>
            <p>{t("recoveryClosed")}</p>
            <p>{t("recoveryDisposition")}: {item.disposition ? t(dispositions[item.disposition]) : t("recoveryLegacyClosure")}</p>
            <p style={{ overflowWrap: "anywhere" }}>{item.resolution_note}</p>
            {item.correction_case_id ? <Link className="button button--secondary" href={`/exceptions/correction/${item.correction_case_id}`}>{t("correctionOpen")}</Link> : item.disposition === "referred_for_correction" && item.effective_visit_id && ["owner_admin", "scheduler", "clinical_supervisor"].includes(session.role) ? <CorrectionRequestForm sourceId={caseId} t={t} /> : null}
          </> : item.association_hold?.status === "pending" ? <InfoNote title={t("holdClosureBlocked")} /> : item.association && !item.association.decision ? <InfoNote title={t("associationClosed")} /> : ["owner_admin", "scheduler", "clinical_supervisor"].includes(session.role) ? (
            <form method="post" action="/api/exceptions/resolve" className="stack">
              <input type="hidden" name="exception_id" value={caseId} />
              <label className="field__label" htmlFor="recovery-disposition">{t("recoveryDisposition")}</label>
              <select id="recovery-disposition" name="recovery_disposition" required className="field__input">
                <option value="">—</option>
                {Object.entries(dispositions).map(([value, key]) => <option key={value} value={value} disabled={value === "referred_for_correction" && (!integrity || integrity.referral_blocked || item.association_hold?.status === "withdrawn")}>{t(key)}</option>)}
              </select>
              <label className="field__label" htmlFor="recovery-outcome">{t("recoveryOutcome")}</label>
              <textarea className="field__input" id="recovery-outcome" name="note" required rows={4} maxLength={2000} />
              {(!integrity || integrity.referral_blocked) && <InfoNote title={t("integrityReferralBlocked")} />}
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
