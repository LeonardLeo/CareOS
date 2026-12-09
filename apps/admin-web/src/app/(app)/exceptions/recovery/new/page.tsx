import Link from "next/link";
import { RecoveryForm } from "@/components/RecoveryForm";
import { Card, ErrorNote } from "@/components/ui";
import { translatorFor } from "@/lib/i18n";
import { getLocale } from "@/lib/locale";
import { getSession } from "@/lib/session";

export const dynamic = "force-dynamic";

export default async function NewRecoveryPage({ searchParams }: {
  searchParams: Promise<{ error?: string }>;
}) {
  const session = await getSession();
  if (!session) return null;
  const t = translatorFor(await getLocale());
  if (!["owner_admin", "scheduler", "clinical_supervisor"].includes(session.role)) {
    return <ErrorNote title={t("offlineReviewReadOnly")} />;
  }
  const { error } = await searchParams;
  return (
    <>
      <header className="page-header">
        <div><h1 className="page-title">{t("recoveryNew")}</h1><p className="page-subtitle">{t("recoveryNotice")}</p></div>
        <Link href="/exceptions" className="button button--secondary">{t("offlineReviewBack")}</Link>
      </header>
      {error && <ErrorNote title={t("recoveryError")} />}
      <Card title={t("recoveryTitle")}>
        <RecoveryForm action="/api/exceptions/recovery" errorMessage={t("recoveryError")} busyMessage={t("recoverySubmitting")}>
          <div className="field">
            <label className="field__label" htmlFor="office-reference">{t("recoveryReference")}</label>
            <input className="field__input" id="office-reference" name="office_reference" required minLength={8} maxLength={80} autoComplete="off" aria-describedby="office-reference-help" />
            <p id="office-reference-help" className="muted small">{t("recoveryReferenceHelp")}</p>
          </div>
          <div className="field">
            <label className="field__label" htmlFor="visit-id">{t("recoveryVisit")}</label>
            <input className="field__input" id="visit-id" name="visit_id" maxLength={36} autoComplete="off" />
          </div>
          <div className="field">
            <label className="field__label" htmlFor="device-reference">{t("recoveryDeviceReference")}</label>
            <input className="field__input" id="device-reference" name="device_action_reference" maxLength={128} autoComplete="off" />
          </div>
          <div className="field">
            <label className="field__label" htmlFor="reason">{t("recoveryReason")}</label>
            <select className="field__input" id="reason" name="reason" required>
              <option value="account_unavailable">{t("recoveryAccount")}</option>
              <option value="unlinked_evidence">{t("recoveryUnlinked")}</option>
              <option value="delivery_refused">{t("recoveryRefused")}</option>
              <option value="other">{t("recoveryOther")}</option>
            </select>
          </div>
          <div className="field">
            <label className="field__label" htmlFor="recovery-note">{t("recoveryNote")}</label>
            <textarea className="field__input" id="recovery-note" name="note" required maxLength={1000} rows={4} aria-describedby="recovery-note-help" />
            <p className="muted small" id="recovery-note-help">{t("recoveryNoteHelp")}</p>
          </div>
          <label><input type="checkbox" name="unverified_acknowledged" value="yes" required /> {t("recoveryConfirm")}</label>
          <button className="button" type="submit">{t("recoveryNew")}</button>
        </RecoveryForm>
      </Card>
    </>
  );
}
