import Link from "next/link";
import { Card, ErrorNote, InfoNote } from "@/components/ui";
import { api } from "@/lib/api";
import { translatorFor } from "@/lib/i18n";
import { getLocale } from "@/lib/locale";
import { getSession } from "@/lib/session";

export const dynamic = "force-dynamic";

export default async function ImpactHistory({params,searchParams}: {
  params: Promise<{visitId:string}>; searchParams: Promise<{before?:string}>;
}) {
  const session = await getSession();
  if (!session) return null;
  const locale = await getLocale();
  const t = translatorFor(locale);
  const {visitId} = await params;
  const query = await searchParams;
  const before = query.before && /^[1-9][0-9]*$/.test(query.before) ? Number(query.before) : undefined;
  if (before !== undefined && !Number.isSafeInteger(before)) return <ErrorNote title={t("couldNotLoadExceptions")} />;
  const root = `/exceptions/impact/${visitId}`;
  const date = new Intl.DateTimeFormat(locale === "es" ? "es-ES" : "en-GB", {dateStyle:"medium",timeStyle:"medium",timeZone:"UTC"});
  try {
    const result = await api.correctionImpactHistory(session.token, visitId, before);
    return <>
      <header className="page-header"><div><h1 className="page-title">{t("impactHistory")}</h1><p className="page-subtitle">{t("impactHistoricalNotice")}</p></div><Link className="button button--secondary" href={root}>{t("impactBack")}</Link></header>
      <Card>
        {result.items.length === 0 ? <InfoNote title={t("impactNoHandoff")} /> : result.items.map(item=><div className="suggestion" key={item.assessment_id}>
          <div className="suggestion__head"><strong>#{item.sequence}</strong><span className="small muted">{date.format(new Date(item.recorded_at))} UTC</span></div>
          <p style={{overflowWrap:"anywhere"}}>{t("reconciliationHistoricalCandidate")}: {item.selected_case_id}</p>
          <p className="small muted" style={{overflowWrap:"anywhere"}}>{item.recorded_by_user_id}</p>
          <Link className="button button--secondary" href={root + "/history/" + item.assessment_id}>{t("impactInspectHandoff")}</Link>
        </div>)}
        <div className="suggestion__actions">
          {before && <Link className="button button--secondary" href={root + "/history"}>{t("reconciliationNewestDecisions")}</Link>}
          {result.next_before_sequence && <Link className="button button--secondary" href={root + "/history?before=" + result.next_before_sequence}>{t("reconciliationEarlierDecisions")}</Link>}
        </div>
      </Card>
    </>;
  } catch {
    return <ErrorNote title={t("couldNotLoadExceptions")} />;
  }
}
