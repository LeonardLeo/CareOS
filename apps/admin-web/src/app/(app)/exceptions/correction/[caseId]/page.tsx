import Link from "next/link";
import { Card, ErrorNote, SeverityBadge } from "@/components/ui";
import { RecoveryForm } from "@/components/RecoveryForm";
import { CorrectionRequestForm } from "@/components/CorrectionRequestForm";
import { api } from "@/lib/api";
import { translatorFor } from "@/lib/i18n";
import { getLocale } from "@/lib/locale";
import { getSession } from "@/lib/session";

export const dynamic = "force-dynamic";

export default async function CorrectionCasePage({ params }: { params: Promise<{caseId: string}> }) {
  const session = await getSession();
  if (!session) return null;
  const t = translatorFor(await getLocale());
  const {caseId} = await params;
  try {
    const item = await api.correctionCase(session.token, caseId);
    const baseline = item.baseline;
    const fmt = (value: string | null) => value ? new Date(value).toISOString() : "—";
    const fields = [
      [t("offlineReviewVisit"), baseline.visit_id],
      [t("correctionAssignedCaregiver"), baseline.caregiver_id ?? "—"],
      [t("offlineReviewEpoch"), String(baseline.assignment_epoch)],
      [t("correctionVisitStatus"), baseline.visit_status],
      [t("correctionScheduledStart"), fmt(baseline.scheduled_start)],
      [t("correctionScheduledEnd"), fmt(baseline.scheduled_end)],
      [t("correctionAcceptedIn"), fmt(baseline.clock_in_time)],
      [t("correctionAcceptedOut"), fmt(baseline.clock_out_time)],
      [t("correctionTransmission"), baseline.transmission_status ?? t("correctionNoEVV")],
    ];
    const current = item.review_status !== "superseded";
    const canReplace = current && ["owner_admin", "clinical_supervisor"].includes(session.role);
    const canReview = current && !item.decision && item.requested_by_user_id !== session.userId && ["owner_admin", "clinical_supervisor"].includes(session.role);
    return <>
      <header className="page-header">
        <div><h1 className="page-title">{t("correctionTitle")}</h1><p className="page-subtitle">{t("correctionNotice")}</p></div>
        <Link href="/exceptions/correction" className="button button--secondary">{t("correctionRegister")}</Link>
      </header>
      <Card title={t("correctionRevision") + " " + item.revision}>
        <SeverityBadge severity={current ? "neutral" : "warning"}>{t(current ? "correctionCurrent" : "correctionSuperseded")}</SeverityBadge>
        <div className="suggestion__actions">
          {item.previous_case_id && <Link className="button button--secondary" href={`/exceptions/correction/${item.previous_case_id}`}>{t("correctionPrevious")}</Link>}
          {item.superseded_by_case_id && <Link className="button button--secondary" href={`/exceptions/correction/${item.superseded_by_case_id}`}>{t("correctionReplacement")}</Link>}
          <Link className="button button--secondary" href={`/exceptions/correction?status=all&reference=${item.source_case_id}`}>{t("correctionSourceHistory")}</Link>
        </div>
        {item.supersession_reason && <p style={{whiteSpace:"pre-wrap", overflowWrap:"anywhere"}}>{t("correctionSupersessionReason")}: {item.supersession_reason}</p>}
      </Card>
      <div style={{display:"grid", gridTemplateColumns:"repeat(auto-fit, minmax(min(100%, 360px), 1fr))", gap:"var(--space-4)", alignItems:"start"}}>
      <Card title={t("correctionBaseline")}>
        <dl className="assignment-summary">
          {fields.map(([label, value]) => <div key={label} style={{minWidth: 0, overflowWrap: "anywhere"}}><dt className="muted small">{label}</dt><dd>{value}</dd></div>)}
        </dl>
      </Card>
      <Card title={t("correctionProposed")}>
        <dl className="assignment-summary">
          {[[t("correctionIn"), fmt(item.proposal.proposed_clock_in)], [t("correctionOut"), fmt(item.proposal.proposed_clock_out)], [t("correctionSource"), item.source_case_id], [t("correctionRequester"), item.requested_by_user_id], [t("recoveryRecordedAt"), fmt(item.requested_at)]].map(([label,value]) => <div key={label} style={{minWidth:0, overflowWrap:"anywhere"}}><dt className="muted small">{label}</dt><dd>{value}</dd></div>)}
        </dl>
        <Link className="button button--secondary" href={`/exceptions/${item.source_kind === "recovery" ? "recovery" : "offline"}/${item.source_case_id}`}>{t("correctionSource")}</Link>
        <p className="small muted">{t("correctionIdentityNotice")}</p>
        <p className="small muted">{t("correctionReason")}</p>
        <p style={{whiteSpace:"pre-wrap", overflowWrap:"anywhere"}}>{item.proposal.reason}</p>
      </Card>
      </div>
      <Card title={t("correctionDecision")}>
        {item.decision ? <>
          {!current && <p className="notice">{t("correctionHistorical")}</p>}
          <SeverityBadge severity="neutral">{t(item.decision.outcome === "rejected" ? "correctionReject" : "correctionEndorse")}</SeverityBadge>
          <p>{t("correctionReviewer")}: {item.decided_by_user_id} · {fmt(item.decided_at)}</p>
          <p style={{whiteSpace:"pre-wrap", overflowWrap:"anywhere"}}>{item.decision.note}</p>
          <p className="muted small">{t("correctionNotice")}</p>
        </> : !current ? <p>{t("correctionSuperseded")}</p> : <>
          <SeverityBadge severity="warning">{t("correctionPending")}</SeverityBadge>
          {canReview ? <RecoveryForm action="/api/exceptions/correction/decision" destination="correction" errorMessage={t("correctionError")} busyMessage={t("recoverySubmitting")}>
            <input type="hidden" name="case_id" value={caseId} />
            <label htmlFor="decision" className="field__label">{t("correctionDecision")}</label>
            <select id="decision" name="outcome" required className="field__input"><option value="">—</option><option value="endorsed_for_external_review">{t("correctionEndorse")}</option><option value="rejected">{t("correctionReject")}</option></select>
            <label htmlFor="decision-note" className="field__label">{t("correctionDecisionNote")}</label>
            <textarea id="decision-note" name="note" required maxLength={1000} rows={4} className="field__input" />
            <label><input type="checkbox" name="review_only_acknowledged" value="yes" required /> {t("correctionConfirm")}</label>
            <button className="button" type="submit">{t("correctionSubmitDecision")}</button>
          </RecoveryForm> : <p>{t("correctionSelfReview")}</p>}
        </>}
      </Card>
      {canReplace && <Card title={t("correctionSupersede")}><CorrectionRequestForm sourceId={item.source_case_id} replace={item} t={t} /></Card>}
    </>;
  } catch {
    return <ErrorNote title={t("couldNotLoadExceptions")} />;
  }
}
