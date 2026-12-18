import Link from "next/link";
import { CorrectionRequestForm } from "@/components/CorrectionRequestForm";
import { Card, ErrorNote, SeverityBadge } from "@/components/ui";
import { api } from "@/lib/api";
import { translatorFor } from "@/lib/i18n";
import { getLocale } from "@/lib/locale";
import { getSession } from "@/lib/session";

export const dynamic = "force-dynamic";

export default async function OfflineEvidencePage({ params }: {
  params: Promise<{ exceptionId: string }>;
}) {
  const session = await getSession();
  if (!session) return null;
  const t = translatorFor(await getLocale());
  const { exceptionId } = await params;
  try {
    const review = await api.offlineEvidence(session.token, exceptionId);
    const canClose = !review.resolved_at && ["owner_admin", "scheduler", "clinical_supervisor"].includes(session.role);
    const evidence = review.evidence;
    const utc = (value: string) => new Date(value).toISOString().replace("T", " ").replace("Z", "");
    const fields = [
      [t("offlineReviewCaptured"), utc(evidence.timestamp)],
      [t("offlineReviewReceived"), utc(review.submitted_at)],
      [t("offlineReviewMethod"), evidence.capture_method],
      [t("offlineReviewLocation"), evidence.geo ? `${evidence.geo.lat}, ${evidence.geo.lng}` : "—"],
      [t("offlineReviewReason"), evidence.exception_reason ?? "—"],
      [t("offlineReviewReference"), review.receipt_id],
      [t("offlineReviewVisit"), review.visit_id],
      [t("offlineReviewCaregiver"), review.caregiver_id],
      [t("offlineReviewEpoch"), evidence.assignment_epoch == null
        ? t("offlineReviewEpochUnknown") : String(evidence.assignment_epoch)],
      [t("offlineReviewReceivedEpoch"), review.received_assignment_epoch == null
        ? t("offlineReviewEpochUnknown") : String(review.received_assignment_epoch)],
    ];
    return (
      <>
        <header className="page-header">
          <div><h1 className="page-title">{t("offlineReviewTitle")}</h1>
            <p className="page-subtitle">{t("offlineReviewNotice")}</p></div>
          <Link className="button button--secondary" href="/exceptions">{t("offlineReviewBack")}</Link>
        </header>
        <Card title={t(evidence.kind === "clock_in" ? "offlineReviewClockIn" : "offlineReviewClockOut")}>
          <dl className="assignment-summary">
            {fields.map(([label, value]) => (
              <div key={label} style={{ minWidth: 0, overflowWrap: "anywhere" }}>
                <dt className="muted small">{label}</dt><dd>{value}</dd>
              </div>
            ))}
          </dl>
          <p className="muted small">{t("offlineReviewEpochExplanation")}</p>
          <Link className="button button--secondary" href={`/exceptions/reconciliation/${review.visit_id}`}>{t("reconciliationTitle")}</Link>
        </Card>
        <Card title={t("resolutionNote")}>
          {review.resolved_at ? <>
            <SeverityBadge severity="neutral">{t("resolved")}</SeverityBadge>
            <p>{t("offlineReviewClosed")}</p>
            <p style={{ overflowWrap: "anywhere" }}>{review.resolution_note ?? "—"}</p>
            {review.correction_case_id ? <Link className="button button--secondary" href={`/exceptions/correction/${review.correction_case_id}`}>{t("correctionOpen")}</Link> : ["owner_admin", "scheduler", "clinical_supervisor"].includes(session.role) ? <CorrectionRequestForm sourceId={exceptionId} t={t} /> : null}
          </> : canClose ? (
            <form method="post" action="/api/exceptions/resolve" className="stack">
              <input type="hidden" name="exception_id" value={exceptionId} />
              <div className="field">
                <label htmlFor="offline-note" className="field__label">{t("recoveryOutcome")}</label>
                <textarea id="offline-note" name="note" className="field__input" required rows={4} maxLength={2000} />
              </div>
              <p className="muted small">{t("offlineReviewNotice")}</p>
              <button type="submit" className="button">{t("offlineReviewClose")}</button>
            </form>
          ) : <p>{t("offlineReviewReadOnly")}</p>}
        </Card>
      </>
    );
  } catch {
    return <ErrorNote title={t("couldNotLoadExceptions")} />;
  }
}
