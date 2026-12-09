import Link from "next/link";
import { Card, ErrorNote, InfoNote, SeverityBadge } from "@/components/ui";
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
  const locale = await getLocale();
  const t = translatorFor(locale);
  const {caseId} = await params;
  try {
    const item = await api.correctionCase(session.token, caseId);
    const baseline = item.baseline;
    const clockFormat = new Intl.DateTimeFormat(locale === "es" ? "es-ES" : "en-GB", {
      dateStyle: "medium", timeStyle: "medium", timeZone: "UTC",
    });
    const fmt = (value: string | null) => value ? clockFormat.format(new Date(value)) + " UTC" : t("correctionNotRecorded");
    const minutes = (start: string | null, end: string | null) => {
      if (!start || !end) return t("correctionNotRecorded");
      return new Intl.NumberFormat(locale === "es" ? "es-ES" : "en-GB", { maximumFractionDigits: 2 }).format((Date.parse(end) - Date.parse(start)) / 60000);
    };
    const fields = [
      [t("offlineReviewVisit"), baseline.visit_id],
      [t("correctionAssignedCaregiver"), baseline.caregiver_id ?? "—"],
      [t("correctionServerEpoch"), String(baseline.assignment_epoch)],
      [t("correctionVisitStatus"), baseline.visit_status],
      [t("correctionScheduledStart"), fmt(baseline.scheduled_start)],
      [t("correctionScheduledEnd"), fmt(baseline.scheduled_end)],
      [t("correctionTransmission"), baseline.transmission_status ?? t("correctionNoEVV")],
    ];
    const current = item.review_status !== "superseded";
    const held = item.association_safety_status === "pending" || item.association_safety_status === "withdrawn";
    const canReplace = current && !held && ["owner_admin", "clinical_supervisor"].includes(session.role);
    const canReview = current && !item.decision && item.requested_by_user_id !== session.userId && ["owner_admin", "clinical_supervisor"].includes(session.role);
    return <>
      <header className="page-header">
        <div><h1 className="page-title">{t("correctionTitle")}</h1><p className="page-subtitle">{t("correctionNotice")}</p></div>
        <Link href="/exceptions/correction" className="button button--secondary">{t("correctionRegister")}</Link>
      </header>
      {held && <InfoNote title={t("holdCorrectionBlocked")} />}
      <Card title={t("correctionRevision") + " " + item.revision}>
        <SeverityBadge severity={current ? "neutral" : "warning"}>{t(current ? "correctionCurrent" : "correctionSuperseded")}</SeverityBadge>
        <div className="suggestion__actions">
          {item.previous_case_id && <Link className="button button--secondary" href={`/exceptions/correction/${item.previous_case_id}`}>{t("correctionPrevious")}</Link>}
          {item.superseded_by_case_id && <Link className="button button--secondary" href={`/exceptions/correction/${item.superseded_by_case_id}`}>{t("correctionReplacement")}</Link>}
          <Link className="button button--secondary" href={`/exceptions/correction?status=all&reference=${item.source_case_id}`}>{t("correctionSourceHistory")}</Link>
          <Link className="button button--secondary" href={`/exceptions/reconciliation/${baseline.visit_id}`}>{t("reconciliationTitle")}</Link>
        </div>
        {item.supersession_reason && <p style={{whiteSpace:"pre-wrap", overflowWrap:"anywhere"}}>{t("correctionSupersessionReason")}: {item.supersession_reason}</p>}
      </Card>
      <Card title={t("correctionTimeComparison")}>
        <div style={{display:"grid", gridTemplateColumns:"minmax(0, 1fr) minmax(0, 1fr)", gap:"var(--space-4)"}}>
          <div style={{minWidth:0}}>
            <h3 className="small muted">{t("correctionRecordedTime")}</h3>
            <dl className="stack">
              <div><dt className="small muted">{t("correctionClockIn")}</dt><dd style={{overflowWrap:"anywhere", fontWeight:600}}>{fmt(baseline.clock_in_time)}</dd></div>
              <div><dt className="small muted">{t("correctionClockOut")}</dt><dd style={{overflowWrap:"anywhere", fontWeight:600}}>{fmt(baseline.clock_out_time)}</dd></div>
              <div><dt className="small muted">{t("correctionDuration")}</dt><dd>{minutes(baseline.clock_in_time, baseline.clock_out_time)}</dd></div>
            </dl>
          </div>
          <div style={{minWidth:0}}>
            <h3 className="small muted">{t("correctionProposedTime")}</h3>
            <dl className="stack">
              <div><dt className="small muted">{t("correctionClockIn")}</dt><dd style={{overflowWrap:"anywhere", fontWeight:600}}>{fmt(item.proposal.proposed_clock_in)}</dd></div>
              <div><dt className="small muted">{t("correctionClockOut")}</dt><dd style={{overflowWrap:"anywhere", fontWeight:600}}>{fmt(item.proposal.proposed_clock_out)}</dd></div>
              <div><dt className="small muted">{t("correctionDuration")}</dt><dd>{minutes(item.proposal.proposed_clock_in, item.proposal.proposed_clock_out)}</dd></div>
            </dl>
          </div>
        </div>
        <p className="small muted">{t("correctionDurationNotice")}</p>
      </Card>
      <details open className="stack">
      <summary>{t("correctionReviewMetadata")}</summary>
      <div style={{display:"grid", gridTemplateColumns:"repeat(auto-fit, minmax(min(100%, 360px), 1fr))", gap:"var(--space-4)", alignItems:"start"}}>
      <Card title={t("correctionBaseline")}>
        <dl className="assignment-summary">
          {fields.map(([label, value]) => <div key={label} style={{minWidth: 0, overflowWrap: "anywhere"}}><dt className="muted small">{label}</dt><dd>{value}</dd></div>)}
        </dl>
      </Card>
      <Card title={t("correctionProposed")}>
        <dl className="assignment-summary">
          {[[t("correctionSource"), item.source_case_id], [t("correctionRequester"), item.requested_by_user_id], [t("recoveryRecordedAt"), fmt(item.requested_at)]].map(([label,value]) => <div key={label} style={{minWidth:0, overflowWrap:"anywhere"}}><dt className="muted small">{label}</dt><dd>{value}</dd></div>)}
        </dl>
        <Link className="button button--secondary" href={`/exceptions/${item.source_kind === "recovery" ? "recovery" : "offline"}/${item.source_case_id}`}>{t("correctionSource")}</Link>
        <p className="small muted">{t("correctionIdentityNotice")}</p>
        <p className="small muted">{t("correctionReason")}</p>
        <p style={{whiteSpace:"pre-wrap", overflowWrap:"anywhere"}}>{item.proposal.reason}</p>
      </Card>
      </div>
      </details>
      <Card title={t("correctionDecision")}>
        {item.decision ? <>
          {!current && <InfoNote title={t("correctionHistorical")} />}
          <SeverityBadge severity="neutral">{t(item.decision.outcome === "rejected" ? "correctionReject" : "correctionEndorse")}</SeverityBadge>
          <p>{t("correctionReviewer")}: {item.decided_by_user_id} · {fmt(item.decided_at)}</p>
          <p style={{whiteSpace:"pre-wrap", overflowWrap:"anywhere"}}>{item.decision.note}</p>
          <p className="muted small">{t("correctionNotice")}</p>
        </> : !current ? <p>{t("correctionSuperseded")}</p> : <>
          <SeverityBadge severity="warning">{t("correctionPending")}</SeverityBadge>
          {canReview ? <RecoveryForm action="/api/exceptions/correction/decision" destination="correction" errorMessage={t("correctionError")} busyMessage={t("recoverySubmitting")}>
            <input type="hidden" name="case_id" value={caseId} />
            <label htmlFor="decision" className="field__label">{t("correctionDecision")}</label>
            <select id="decision" name="outcome" required className="field__input"><option value="">—</option><option value="endorsed_for_external_review" disabled={held}>{t("correctionEndorse")}</option><option value="rejected">{t("correctionReject")}</option></select>
            <label htmlFor="decision-note" className="field__label">{t("correctionDecisionNote")}</label>
            <textarea id="decision-note" name="note" required maxLength={1000} rows={4} className="field__input" />
            <label><input type="checkbox" name="review_only_acknowledged" value="yes" required /> {t("correctionConfirm")}</label>
            <button className="button" type="submit">{t("correctionSubmitDecision")}</button>
          </RecoveryForm> : <p>{t(item.requested_by_user_id === session.userId ? "correctionSelfReview" : "correctionReadOnly")}</p>}
        </>}
      </Card>
      {canReplace && <Card title={t("correctionSupersede")}><CorrectionRequestForm sourceId={item.source_case_id} replace={item} t={t} /></Card>}
    </>;
  } catch {
    return <ErrorNote title={t("couldNotLoadExceptions")} />;
  }
}
