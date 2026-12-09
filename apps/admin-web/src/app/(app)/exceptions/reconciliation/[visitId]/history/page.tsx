import Link from "next/link";
import { Card, ErrorNote, InfoNote } from "@/components/ui";
import { api } from "@/lib/api";
import { translatorFor } from "@/lib/i18n";
import { getLocale } from "@/lib/locale";
import { getSession } from "@/lib/session";

export const dynamic = "force-dynamic";

export default async function ReconciliationHistory({params, searchParams}: {
  params: Promise<{visitId: string}>;
  searchParams: Promise<{before?: string}>;
}) {
  const session = await getSession();
  if (!session) return null;
  const locale = await getLocale();
  const t = translatorFor(locale);
  const {visitId} = await params;
  const query = await searchParams;
  const before = query.before && /^[1-9][0-9]*$/.test(query.before) ? Number(query.before) : undefined;
  if (before !== undefined && !Number.isSafeInteger(before)) return <ErrorNote title={t("couldNotLoadExceptions")} />;
  const root = `/exceptions/reconciliation/${visitId}`;
  const time = new Intl.DateTimeFormat(locale === "es" ? "es-ES" : "en-GB", {
    dateStyle: "medium", timeStyle: "medium", timeZone: "UTC",
  });
  try {
    const history = await api.reconciliationHistory(session.token, visitId, before);
    return <>
      <header className="page-header">
        <div><h1 className="page-title">{t("reconciliationHistory")}</h1><p className="page-subtitle">{t("reconciliationHistoryNotice")}</p></div>
        <Link className="button button--secondary" href={root}>{t("reconciliationBack")}</Link>
      </header>
      <Card title={t("reconciliationHistory")}>
        {history.items.length === 0 ? <InfoNote title={t("reconciliationNoDecision")} /> : history.items.map(item => <div className="suggestion" key={item.decision_id}>
          <div className="suggestion__head"><strong>{t("reconciliationDecisionSequence")} {item.sequence}</strong><span className="muted small">{time.format(new Date(item.recorded_at))} UTC</span></div>
          <p>{t(item.outcome === "selected_for_external_review" ? "reconciliationSelected" : "reconciliationNoCandidate")}</p>
          <p className="small muted" style={{overflowWrap:"anywhere"}}>{t("reconciliationReviewRole")}: {item.recorded_by_user_id}</p>
          {item.selected_case_id && <p className="small" style={{overflowWrap:"anywhere"}}>{t("reconciliationHistoricalCandidate")}: {item.selected_case_id}</p>}
          <Link className="button button--secondary" href={`${root}/history/${item.decision_id}`}>{t("reconciliationInspectDecision")}</Link>
        </div>)}
        <div className="suggestion__actions">
          {before && <Link className="button button--secondary" href={root + "/history"}>{t("reconciliationNewestDecisions")}</Link>}
          {history.next_before_sequence && <Link className="button button--secondary" href={root + "/history?before=" + history.next_before_sequence}>{t("reconciliationEarlierDecisions")}</Link>}
        </div>
      </Card>
    </>;
  } catch {
    return <ErrorNote title={t("couldNotLoadExceptions")} />;
  }
}
