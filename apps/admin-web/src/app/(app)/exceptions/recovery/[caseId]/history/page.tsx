import Link from "next/link";
import { Card, ErrorNote, InfoNote, SeverityBadge } from "@/components/ui";
import { api } from "@/lib/api";
import { translatorFor } from "@/lib/i18n";
import { getLocale } from "@/lib/locale";
import { getSession } from "@/lib/session";

export const dynamic = "force-dynamic";

export default async function RecoveryAuditHistory({params,searchParams}: {
  params: Promise<{caseId:string}>;
  searchParams: Promise<{kind?:string;before?:string}>;
}) {
  const session = await getSession();
  if (!session) return null;
  const locale = await getLocale();
  const t = translatorFor(locale);
  const {caseId} = await params;
  const query = await searchParams;
  const kind = query.kind === "integrity" ? "integrity" : query.kind === "hold" ? "hold" : "association";
  const before = query.before && /^[1-9][0-9]*$/.test(query.before) ? Number(query.before) : undefined;
  if (before !== undefined && !Number.isSafeInteger(before)) return <ErrorNote title={t("couldNotLoadExceptions")} />;
  const root = `/exceptions/recovery/${caseId}`;
  const time = new Intl.DateTimeFormat(locale === "es" ? "es-ES" : "en-GB", {dateStyle:"medium",timeStyle:"medium",timeZone:"UTC"});
  const fmt = (value:string) => time.format(new Date(value))+" UTC";
  try {
    const associations = kind === "association" ? await api.recoveryAssociationHistory(session.token,caseId,before) : null;
    const integrity = kind === "integrity" ? await api.recoveryIntegrityHistory(session.token,caseId,before) : null;
    const holds = kind === "hold" ? await api.associationHoldHistory(session.token,caseId,before) : null;
    const next = associations?.next_before_sequence ?? integrity?.next_before_sequence ?? holds?.next_before_sequence;
    return <>
      <header className="page-header">
        <div><h1 className="page-title">{t("recoveryAuditHistory")}</h1><p className="page-subtitle">{t("recoveryHistoryNotice")}</p></div>
        <Link className="button button--secondary" href={root}>{t("recoveryBackToReport")}</Link>
      </header>
      <div className="suggestion__actions">
        <Link className="button button--secondary" href={root+"/history?kind=association"} aria-current={kind==="association"?"page":undefined}>{t("associationHistory")}</Link>
        <Link className="button button--secondary" href={root+"/history?kind=integrity"} aria-current={kind==="integrity"?"page":undefined}>{t("integrityHistory")}</Link>
        <Link className="button button--secondary" href={root+"/history?kind=hold"} aria-current={kind==="hold"?"page":undefined}>{t("holdHistory")}</Link>
      </div>
      <Card title={t(kind==="association"?"associationHistory":kind==="hold"?"holdHistory":"integrityHistory")}>
        {associations && associations.items.length === 0 && <InfoNote title={t("recoveryHistoryEmpty")}/>}
        {associations?.items.map(item=><div className="suggestion" key={item.request_id}>
          <div className="suggestion__head"><strong>#{item.sequence}</strong><SeverityBadge severity={item.decision?"neutral":"warning"}>{t(item.decision?.outcome==="confirmed"?"associationConfirmed":item.decision?.outcome==="rejected"?"associationRejected":"associationPending")}</SeverityBadge></div>
          <p style={{overflowWrap:"anywhere"}}>{t("associationCandidate")}: {item.request.visit_id}</p>
          <p className="small muted">{fmt(item.candidate_scheduled_start)} – {fmt(item.candidate_scheduled_end)}</p>
          <p style={{overflowWrap:"anywhere",whiteSpace:"pre-wrap"}}>{item.request.rationale}</p>
          <p className="small muted" style={{overflowWrap:"anywhere"}}>{fmt(item.requested_at)} · {item.requested_by_user_id}</p>
          {item.decision && <><p style={{overflowWrap:"anywhere",whiteSpace:"pre-wrap"}}>{item.decision.rationale}</p><p className="small muted" style={{overflowWrap:"anywhere"}}>{t("associationDecisionBy")}: {item.decided_by_user_id} · {item.decided_at && fmt(item.decided_at)}</p></>}
        </div>)}
        {integrity && integrity.items.length===0 && <InfoNote title={t("recoveryHistoryEmpty")}/>}
        {integrity?.items.map(item=><div className="suggestion" key={item.observation_id}>
          <div className="suggestion__head"><strong>#{item.sequence} · {item.observation.artifact_reference}</strong><SeverityBadge severity={item.matches_reported_digest?"neutral":"warning"}>{t(item.matches_reported_digest?"integrityMatch":"integrityMismatch")}</SeverityBadge></div>
          <dl className="assignment-summary" style={{overflowWrap:"anywhere"}}>
            <div><dt>{t("integritySequence")}</dt><dd>{item.observation.custody_sequence}</dd></div>
            <div><dt>{t("recoveryDigest")}</dt><dd>{item.expected_sha256}</dd></div>
            <div><dt>{t("integrityObserved")}</dt><dd>{item.observation.observed_sha256}</dd></div>
          </dl>
          <p style={{overflowWrap:"anywhere",whiteSpace:"pre-wrap"}}>{item.observation.rationale}</p>
          <p className="small muted" style={{overflowWrap:"anywhere"}}>{fmt(item.recorded_at)} · {item.recorded_by_user_id}</p>
        </div>)}
        {holds && holds.items.length===0 && <InfoNote title={t("recoveryHistoryEmpty")}/>}
        {holds?.items.map(item=><div className="suggestion" key={item.hold_id}>
          <div className="suggestion__head"><strong>#{item.sequence}</strong><SeverityBadge severity={item.status==="upheld"?"neutral":"warning"}>{t(item.status==="withdrawn"?"holdWithdrawn":item.status==="upheld"?"holdUpheld":"holdPending")}</SeverityBadge></div>
          <p style={{overflowWrap:"anywhere"}}>{t("associationCandidate")}: {item.visit_id}</p>
          <p style={{overflowWrap:"anywhere",whiteSpace:"pre-wrap"}}>{item.request.rationale}</p>
          <p className="small muted" style={{overflowWrap:"anywhere"}}>{fmt(item.requested_at)} · {item.requested_by_user_id}</p>
          {item.decision && <><p style={{overflowWrap:"anywhere",whiteSpace:"pre-wrap"}}>{item.decision.rationale}</p><p className="small muted" style={{overflowWrap:"anywhere"}}>{fmt(item.decided_at!)} · {item.decided_by_user_id}</p></>}
        </div>)}
        <div className="suggestion__actions">
          {before && <Link className="button button--secondary" href={root+"/history?kind="+kind}>{t("reconciliationNewestDecisions")}</Link>}
          {next && <Link className="button button--secondary" href={root+"/history?kind="+kind+"&before="+next}>{t("reconciliationEarlierDecisions")}</Link>}
        </div>
      </Card>
    </>;
  } catch {
    return <ErrorNote title={t("couldNotLoadExceptions")}/>;
  }
}
