import Link from "next/link";
import { Card, ErrorNote, InfoNote } from "@/components/ui";
import { CorrectionImpactSummary } from "@/components/CorrectionImpactSummary";
import { api } from "@/lib/api";
import { translatorFor } from "@/lib/i18n";
import { getLocale } from "@/lib/locale";
import { getSession } from "@/lib/session";

export const dynamic = "force-dynamic";

export default async function HistoricalImpact({params}: {params: Promise<{visitId:string;assessmentId:string}>}) {
  const session = await getSession();
  if (!session) return null;
  const locale = await getLocale();
  const t = translatorFor(locale);
  const {visitId,assessmentId} = await params;
  const root = `/exceptions/impact/${visitId}`;
  try {
    const item = await api.correctionImpactHistorical(session.token, visitId, assessmentId);
    return <>
      <header className="page-header"><div><h1 className="page-title">{t("impactHistoricalTitle")}</h1><p className="page-subtitle">#{item.sequence}</p></div><Link className="button button--secondary" href={root + "/history"}>{t("impactHistory")}</Link></header>
      <InfoNote title={t("impactHistoricalNotice")} />
      <Card title={t("impactRecordHandoff")}><p style={{overflowWrap:"anywhere",whiteSpace:"pre-wrap"}}>{item.handoff.rationale}</p><p className="small muted" style={{overflowWrap:"anywhere"}}>{item.recorded_by_user_id} · {item.recorded_at}</p></Card>
      <CorrectionImpactSummary item={item.snapshot} t={t} locale={locale} historical />
    </>;
  } catch {
    return <ErrorNote title={t("couldNotLoadExceptions")} />;
  }
}
