import Link from "next/link";
import { Card, ErrorNote, InfoNote, SeverityBadge } from "@/components/ui";
import { api } from "@/lib/api";
import { translatorFor } from "@/lib/i18n";
import { getLocale } from "@/lib/locale";
import { getSession } from "@/lib/session";

export const dynamic = "force-dynamic";
const statuses = {
  pending: "correctionPending", endorsed_for_external_review: "correctionEndorse",
  rejected: "correctionReject", superseded: "correctionSuperseded",
} as const;
const dispositions = {
  external_followup: "recoveryExternalFollowup", evidence_unavailable: "recoveryUnavailable",
  duplicate_report: "recoveryDuplicate", referred_for_correction: "recoveryCorrection",
} as const;

export default async function HistoricalReconciliation({params}: {
  params: Promise<{visitId:string; decisionId:string}>;
}) {
  const session = await getSession();
  if (!session) return null;
  const locale = await getLocale();
  const t = translatorFor(locale);
  const {visitId, decisionId} = await params;
  const root = `/exceptions/reconciliation/${visitId}`;
  const time = new Intl.DateTimeFormat(locale === "es" ? "es-ES" : "en-GB", {
    dateStyle: "medium", timeStyle: "medium", timeZone: "UTC",
  });
  const fmt = (value: string | null) => value ? time.format(new Date(value)) + " UTC" : t("correctionNotRecorded");
  try {
    const item = await api.reconciliationHistoricalRecord(session.token, visitId, decisionId);
    const snapshot = item.snapshot;
    const selected = item.decision.selected_case_id;
    return <>
      <header className="page-header">
        <div><h1 className="page-title">{t("reconciliationHistoricalSnapshot")}</h1><p className="page-subtitle">{t("reconciliationDecisionSequence")} {item.sequence} · {fmt(item.recorded_at)}</p></div>
        <Link className="button button--secondary" href={root + "/history"}>{t("reconciliationHistory")}</Link>
      </header>
      <InfoNote title={t("reconciliationHistoryNotice")} />
      <Card title={t("reconciliationDecide")}>
        <SeverityBadge severity="neutral">{t(item.outcome === "selected_for_external_review" ? "reconciliationSelected" : "reconciliationNoCandidate")}</SeverityBadge>
        <p className="small muted" style={{overflowWrap:"anywhere"}}>{t("reconciliationReviewRole")}: {item.recorded_by_user_id}</p>
        <p style={{whiteSpace:"pre-wrap",overflowWrap:"anywhere"}}>{item.decision.rationale}</p>
        {selected && <p style={{overflowWrap:"anywhere"}}>{t("reconciliationHistoricalCandidate")}: <Link href={`/exceptions/correction/${selected}`}>{selected}</Link></p>}
      </Card>
      <Card title={t("reconciliationAccepted")}>
        <dl className="assignment-summary">
          <div><dt>{t("correctionClockIn")}</dt><dd>{fmt(snapshot.baseline.clock_in_time)}</dd></div>
          <div><dt>{t("correctionClockOut")}</dt><dd>{fmt(snapshot.baseline.clock_out_time)}</dd></div>
          <div><dt>{t("correctionServerEpoch")}</dt><dd>{snapshot.baseline.assignment_epoch}</dd></div>
          <div><dt>{t("correctionTransmission")}</dt><dd>{snapshot.baseline.transmission_status ?? t("correctionNoEVV")}</dd></div>
        </dl>
      </Card>
      <Card title={t("reconciliationHistoricalSources")}>
        <p className="small muted">{t("reconciliationPairs")}: {snapshot.distinct_candidate_times}</p>
        {snapshot.sources.map(source=><div className="suggestion" key={source.source_case_id}>
          <div className="suggestion__head"><strong>{t(source.source_kind === "recovery" ? "reconciliationRecovery" : "reconciliationDispute")}</strong><SeverityBadge severity="neutral">{source.closed ? t("resolved") : t("reconciliationSourceOpen")}</SeverityBadge></div>
          <p style={{overflowWrap:"anywhere"}}><Link href={`/exceptions/${source.source_kind === "recovery" ? "recovery" : "offline"}/${source.source_case_id}`}>{source.source_case_id}</Link></p>
          {source.disposition && <p className="small muted">{t("recoveryDisposition")}: {t(dispositions[source.disposition])}</p>}
          {source.correction_case_id && source.review_status ? <>
            <p><Link href={`/exceptions/correction/${source.correction_case_id}`}>{t("correctionRevision")} {source.correction_revision}</Link> · {t(statuses[source.review_status])}</p>
            {source.correction_case_id === selected && <p><SeverityBadge severity="neutral">{t("reconciliationHistoricalCandidate")}</SeverityBadge></p>}
            <dl className="assignment-summary">
              <div><dt>{t("correctionClockIn")}</dt><dd>{fmt(source.proposed_clock_in)}</dd></div>
              <div><dt>{t("correctionClockOut")}</dt><dd>{fmt(source.proposed_clock_out)}</dd></div>
            </dl>
          </> : <p className="muted small">{t("reconciliationNoProposal")}</p>}
        </div>)}
        <details><summary>{t("reconciliationSnapshotID")}</summary><p style={{overflowWrap:"anywhere"}}>{snapshot.snapshot_token}</p></details>
      </Card>
    </>;
  } catch {
    return <ErrorNote title={t("couldNotLoadExceptions")} />;
  }
}
