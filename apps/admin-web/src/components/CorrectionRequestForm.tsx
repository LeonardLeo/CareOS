import { randomUUID } from "node:crypto";
import { RecoveryForm } from "./RecoveryForm";
import type { Translator } from "@/lib/i18n";

export function CorrectionRequestForm({ sourceId, t }: { sourceId: string; t: Translator }) {
  return <details className="stack">
    <summary>{t("correctionRequest")}</summary>
    <p className="small muted">{t("correctionNotice")}</p>
    <RecoveryForm action="/api/exceptions/correction/request" destination="correction" errorMessage={t("correctionError")} busyMessage={t("recoverySubmitting")}>
      <input type="hidden" name="source_id" value={sourceId} />
      <input type="hidden" name="request_reference" value={randomUUID()} />
      <p className="small muted" id="correction-time-help">{t("correctionTimeHelp")}</p>
      <label htmlFor="proposal-in" className="field__label">{t("correctionIn")}</label>
      <input id="proposal-in" name="proposed_clock_in" required maxLength={40} className="field__input" aria-describedby="correction-time-help" autoComplete="off" />
      <label htmlFor="proposal-out" className="field__label">{t("correctionOut")}</label>
      <input id="proposal-out" name="proposed_clock_out" required maxLength={40} className="field__input" aria-describedby="correction-time-help" autoComplete="off" />
      <label htmlFor="proposal-reason" className="field__label">{t("correctionReason")}</label>
      <textarea id="proposal-reason" name="reason" required maxLength={1000} rows={4} className="field__input" />
      <p className="small muted">{t("recoveryNoteHelp")}</p>
      <label><input type="checkbox" name="review_only_acknowledged" value="yes" required /> {t("correctionConfirm")}</label>
      <button className="button button--secondary" type="submit">{t("correctionRequest")}</button>
    </RecoveryForm>
  </details>;
}
