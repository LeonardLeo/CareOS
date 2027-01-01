import { randomUUID } from "node:crypto";
import Link from "next/link";
import { Card, ErrorNote, SeverityBadge } from "@/components/ui";
import { RecoveryForm } from "@/components/RecoveryForm";
import { CorrectionImpactSummary } from "@/components/CorrectionImpactSummary";
import { api } from "@/lib/api";
import { translatorFor } from "@/lib/i18n";
import { getLocale } from "@/lib/locale";
import { getSession } from "@/lib/session";

export const dynamic = "force-dynamic";

export default async function ImpactPage({params}: {params: Promise<{visitId:string}>}) {
  const session = await getSession();
  if (!session) return null;
  const locale = await getLocale();
  const t = translatorFor(locale);
  const {visitId} = await params;
  const root = `/exceptions/impact/${visitId}`;
  try {
    const item = await api.correctionImpact(session.token, visitId);
    const senior = ["owner_admin","clinical_supervisor"].includes(session.role);
    return <>
      <header className="page-header">
        <div><h1 className="page-title">{t("impactTitle")}</h1><p className="page-subtitle">{t("impactNotice")}</p></div>
        <div className="suggestion__actions">
          <Link className="button button--secondary" href={`/exceptions/reconciliation/${visitId}`}>{t("reconciliationBack")}</Link>
          <Link className="button button--secondary" href={root + "/history"}>{t("impactHistory")}</Link>
        </div>
      </header>
      <CorrectionImpactSummary item={item} t={t} locale={locale} />
      <Card title={t("impactRecordHandoff")}>
        {item.latest_handoff ? <>
          <SeverityBadge severity={item.latest_handoff_current ? "neutral" : "warning"}>{t(item.latest_handoff_current ? "impactHandoffCurrent" : "impactHandoffHistorical")}</SeverityBadge>
          <p style={{overflowWrap:"anywhere",whiteSpace:"pre-wrap"}}>{item.latest_handoff.handoff.rationale}</p>
          <Link className="button button--secondary" href={root + "/history/" + item.latest_handoff.assessment_id}>{t("impactInspectHandoff")}</Link>
        </> : <p>{t("impactNoHandoff")}</p>}
        {!item.latest_handoff_current && item.handoff_blockers.length === 0 && (senior ? <RecoveryForm action="/api/exceptions/impact" destination="impact" errorMessage={t("impactHandoffError")} busyMessage={t("recoverySubmitting")}>
          <p className="small muted">{t("impactHandoffReady")}</p>
          <input type="hidden" name="visit_id" value={visitId} />
          <input type="hidden" name="snapshot_token" value={item.snapshot_token} />
          <input type="hidden" name="request_reference" value={randomUUID()} />
          <label htmlFor="impact-rationale" className="field__label">{t("impactHandoffRationale")}</label>
          <textarea id="impact-rationale" name="rationale" required maxLength={2000} rows={4} className="field__input" />
          <label><input type="checkbox" name="review_only_acknowledged" value="yes" required /> {t("impactHandoffConfirm")}</label>
          <button type="submit" className="button">{t("impactRecordHandoff")}</button>
        </RecoveryForm> : <p>{t("impactReadOnly")}</p>)}
      </Card>
    </>;
  } catch {
    return <ErrorNote title={t("couldNotLoadExceptions")} />;
  }
}
