import Link from "next/link";
import { Card, ErrorNote, SeverityBadge } from "@/components/ui";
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

export default async function RecoveryCasePage({ params }: { params: Promise<{ caseId: string }> }) {
  const session = await getSession();
  if (!session) return null;
  const t = translatorFor(await getLocale());
  const { caseId } = await params;
  try {
    const item = await api.offlineRecovery(session.token, caseId);
    const report = item.report;
    const fields = [
      [t("recoveryReference"), report.office_reference],
      [t("recoveryReason"), t(reasons[report.reason])],
      [t("recoveryVisit"), report.visit_id ?? t("recoveryUnknown")],
      [t("recoveryDeviceReference"), report.device_action_reference ?? t("recoveryUnknown")],
      [t("recoveryRecordedBy"), item.recorded_by_user_id],
      [t("recoveryRecordedAt"), new Date(item.recorded_at).toISOString()],
    ];
    return (
      <>
        <header className="page-header">
          <div><h1 className="page-title">{t("recoveryTitle")}</h1><p className="page-subtitle">{t("recoveryNotice")}</p></div>
          <Link href="/exceptions" className="button button--secondary">{t("offlineReviewBack")}</Link>
        </header>
        <Card title={t("recoveryOpen")}>
          <dl className="assignment-summary">
            {fields.map(([label, value]) => <div key={label} style={{ minWidth: 0, overflowWrap: "anywhere" }}><dt className="muted small">{label}</dt><dd>{value}</dd></div>)}
          </dl>
          <p className="muted small">{t("recoveryNote")}</p>
          <p style={{ overflowWrap: "anywhere", whiteSpace: "pre-wrap" }}>{report.note}</p>
        </Card>
        <Card title={t("resolutionNote")}>
          {item.resolved_at ? <>
            <SeverityBadge severity="neutral">{t("resolved")}</SeverityBadge>
            <p>{t("recoveryClosed")}</p>
            <p style={{ overflowWrap: "anywhere" }}>{item.resolution_note}</p>
          </> : ["owner_admin", "scheduler", "clinical_supervisor"].includes(session.role) ? (
            <form method="post" action="/api/exceptions/resolve" className="stack">
              <input type="hidden" name="exception_id" value={caseId} />
              <label className="field__label" htmlFor="recovery-outcome">{t("recoveryOutcome")}</label>
              <textarea className="field__input" id="recovery-outcome" name="note" required rows={4} maxLength={2000} />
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
