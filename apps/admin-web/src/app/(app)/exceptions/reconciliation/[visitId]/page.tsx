import { randomUUID } from "node:crypto";
import Link from "next/link";
import { Card, ErrorNote, InfoNote, SeverityBadge } from "@/components/ui";
import { RecoveryForm } from "@/components/RecoveryForm";
import { api } from "@/lib/api";
import { translatorFor } from "@/lib/i18n";
import { getLocale } from "@/lib/locale";
import { getSession } from "@/lib/session";

export const dynamic = "force-dynamic";
const blockers = {
  open_source: "reconciliationSourceOpen",
  pending_association: "associationPending",
  association_safety_hold: "holdPending",
  recovery_integrity_blocked: "integrityReferralBlocked",
  missing_referred_proposal: "reconciliationMissingProposal",
  missing_recovery_disposition: "reconciliationMissingDisposition",
  pending_proposal: "reconciliationPending",
  stale_endorsement: "reconciliationStale",
  inconsistent_revision: "reconciliationInconsistent",
  source_limit_exceeded: "reconciliationLimit",
  no_linked_sources: "reconciliationNone",
} as const;
const dispositions = {
  external_followup: "recoveryExternalFollowup", evidence_unavailable: "recoveryUnavailable",
  duplicate_report: "recoveryDuplicate", referred_for_correction: "recoveryCorrection",
} as const;
const statuses = {
  pending: "correctionPending", endorsed_for_external_review: "correctionEndorse",
  rejected: "correctionReject", superseded: "correctionSuperseded",
} as const;
export default async function ReconciliationPage({params}: {params: Promise<{visitId: string}>}) {
  const session = await getSession();
  if (!session) return null;
  const locale = await getLocale();
  const t = translatorFor(locale);
  const {visitId} = await params;
  try {
    const item = await api.reconciliation(session.token, visitId);
    const time = new Intl.DateTimeFormat(locale === "es" ? "es-ES" : "en-GB", {
      dateStyle: "medium", timeStyle: "short", timeZone: "UTC",
    });
    const fmt = (value: string | null) => value ? time.format(new Date(value)) + " UTC" : t("correctionNotRecorded");
    const canReview = ["owner_admin","clinical_supervisor"].includes(session.role) && !item.sources.some(s => s.requested_by_user_id === session.userId);
    return <>
      <header className="page-header">
        <div><h1 className="page-title">{t("reconciliationTitle")}</h1><p className="page-subtitle">{t("reconciliationNotice")}</p></div>
        <div className="suggestion__actions"><Link className="button button--secondary" href="/exceptions/correction">{t("correctionRegister")}</Link><Link className="button button--secondary" href={`/exceptions/reconciliation/${visitId}/history`}>{t("reconciliationHistory")}</Link><Link className="button button--secondary" href={`/exceptions/impact/${visitId}`}>{t("impactTitle")}</Link></div>
      </header>
      <Card title={t("reconciliationAccepted")}>
        <dl className="assignment-summary">
          <div style={{minWidth:0,overflowWrap:"anywhere"}}><dt className="small muted">{t("offlineReviewVisit")}</dt><dd>{visitId}</dd></div>
          <div><dt className="small muted">{t("correctionClockIn")}</dt><dd>{fmt(item.baseline.clock_in_time)}</dd></div>
          <div><dt className="small muted">{t("correctionClockOut")}</dt><dd>{fmt(item.baseline.clock_out_time)}</dd></div>
          <div><dt className="small muted">{t("correctionTransmission")}</dt><dd>{item.baseline.transmission_status ?? t("correctionNoEVV")}</dd></div>
        </dl>
      </Card>
      <Card title={t("reconciliationLinked")}>
        <dl className="assignment-summary">
          <div><dt className="small muted">{t("reconciliationLinked")}</dt><dd>{item.sources.length}</dd></div>
          <div><dt className="small muted">{t("reconciliationPairs")}</dt><dd>{item.distinct_candidate_times}</dd></div>
          <div><dt className="small muted">{t("reconciliationBlockers")}</dt><dd>{item.blockers.length}</dd></div>
        </dl>
        {item.distinct_candidate_times > 1 ? <InfoNote title={t("reconciliationConflict")} /> : <p className="small muted">{t("reconciliationNoConflict")}</p>}
        <p className="small muted">{t("reconciliationUnlinkedWarning")}</p>
        {item.blockers.length > 0 ? <ul>{item.blockers.map(code => <li key={code}>{t(blockers[code as keyof typeof blockers] ?? "reconciliationUnknownBlocker")}</li>)}</ul> : <p>{t("reconciliationReady")}</p>}
        {item.sources.map(source => <div key={source.source_case_id} className="suggestion">
          <div className="suggestion__head">
            <Link className="suggestion__name" href={`/exceptions/${source.source_kind === "recovery" ? "recovery" : "offline"}/${source.source_case_id}`}>{t(source.source_kind === "recovery" ? "reconciliationRecovery" : "reconciliationDispute")}</Link>
            <SeverityBadge severity={source.closed ? "neutral" : "warning"}>{source.closed ? t("resolved") : t("reconciliationSourceOpen")}</SeverityBadge>
          </div>
          <p className="small muted" style={{overflowWrap:"anywhere"}}>{source.source_case_id}</p>
          {source.association_safety_status && <InfoNote title={t(source.association_safety_status === "withdrawn" ? "holdWithdrawn" : source.association_safety_status === "pending" ? "holdPending" : "holdUpheld")} />}
          {source.association_safety_status === "withdrawn" && source.correction_case_id && <Link href={`/exceptions/correction/${source.correction_case_id}`}>{t("holdHistoricalProposal")}</Link>}
          {source.disposition && <p className="small muted">{t("recoveryDisposition")}: {t(dispositions[source.disposition])}</p>}
          {source.correction_case_id && source.review_status ? <>
            <Link href={`/exceptions/correction/${source.correction_case_id}`}>{t("correctionRevision")} {source.correction_revision} · {t(statuses[source.review_status])}</Link>
            <dl style={{display:"grid",gridTemplateColumns:"repeat(2,minmax(0,1fr))",gap:"8px 16px",marginBlock:"8px"}}>
              <div style={{minWidth:0,overflowWrap:"anywhere"}}><dt className="small muted">{t("correctionClockIn")}</dt><dd style={{margin:0}}>{fmt(source.proposed_clock_in)}</dd></div>
              <div style={{minWidth:0,overflowWrap:"anywhere"}}><dt className="small muted">{t("correctionClockOut")}</dt><dd style={{margin:0}}>{fmt(source.proposed_clock_out)}</dd></div>
              <div style={{gridColumn:"1 / -1"}}><dt className="small muted">{t("correctionBaseline")}</dt><dd style={{margin:0}}>{t(source.baseline_current ? "reconciliationFresh" : "reconciliationOutdated")}</dd></div>
            </dl>
          </> : source.association_safety_status !== "withdrawn" && <p className="muted small">{t("reconciliationNoProposal")}</p>}
        </div>)}
      </Card>
      <Card title={t("reconciliationDecide")}>
        {item.latest_decision ? <>
          <SeverityBadge severity={item.latest_decision.current ? "neutral" : "warning"}>{t(item.latest_decision.current ? "reconciliationCurrent" : "reconciliationHistorical")}</SeverityBadge>
          <p>{t(item.latest_decision.decision.outcome === "selected_for_external_review" ? "reconciliationSelected" : "reconciliationNoCandidate")}</p>
          {item.latest_decision.decision.selected_case_id && <Link href={`/exceptions/correction/${item.latest_decision.decision.selected_case_id}`}>{t("correctionOpen")}</Link>}
          <p style={{whiteSpace:"pre-wrap",overflowWrap:"anywhere"}}>{item.latest_decision.decision.rationale}</p>
          <p className="small muted" style={{overflowWrap:"anywhere"}}>{fmt(item.latest_decision.recorded_at)} · {item.latest_decision.recorded_by_user_id}</p>
          <Link className="button button--secondary" href={`/exceptions/reconciliation/${visitId}/history/${item.latest_decision.decision_id}`}>{t("reconciliationInspectDecision")}</Link>
        </> : <p>{t("reconciliationNoDecision")}</p>}
        {!item.latest_decision?.current && item.blockers.length === 0 && (canReview ? <RecoveryForm action="/api/exceptions/reconciliation" destination="reconciliation" errorMessage={t("reconciliationError")} busyMessage={t("recoverySubmitting")}>
          <input type="hidden" name="visit_id" value={visitId} />
          <input type="hidden" name="snapshot_token" value={item.snapshot_token} />
          <input type="hidden" name="request_reference" value={randomUUID()} />
          <label htmlFor="candidate" className="field__label">{t("reconciliationCandidate")}</label>
          <select id="candidate" name="candidate" required className="field__input">
            <option value="">—</option>
            {item.sources.filter(s=>s.correction_case_id && item.eligible_case_ids.includes(s.correction_case_id)).map(s=><option key={s.correction_case_id} value={s.correction_case_id!}>{fmt(s.proposed_clock_in)} – {fmt(s.proposed_clock_out)} · {s.correction_case_id}</option>)}
            <option value="none">{t("reconciliationNoCandidate")}</option>
          </select>
          <label htmlFor="reconciliation-rationale" className="field__label">{t("reconciliationRationale")}</label>
          <textarea id="reconciliation-rationale" name="rationale" required maxLength={2000} rows={4} className="field__input" />
          <label><input type="checkbox" name="review_only_acknowledged" value="yes" required /> {t("reconciliationConfirm")}</label>
          <button type="submit" className="button">{t("reconciliationDecide")}</button>
        </RecoveryForm> : <p>{t("reconciliationReadOnly")}</p>)}
      </Card>
    </>;
  } catch {
    return <ErrorNote title={t("couldNotLoadExceptions")} />;
  }
}
