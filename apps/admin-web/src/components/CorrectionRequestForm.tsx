import { randomUUID } from "node:crypto";
import { RecoveryForm } from "./RecoveryForm";
import type { Translator } from "@/lib/i18n";
import type { CorrectionCase } from "@/lib/api";

export function CorrectionRequestForm({ sourceId, t, replace }: { sourceId: string; t: Translator; replace?: CorrectionCase }) {
  const title = t(replace ? "correctionSupersede" : "correctionRequest");
  return <details className="stack">
    <summary>{title}</summary>
    {replace && <p className="notice">{t("correctionSupersessionNotice")}</p>}
    <p className="small muted">{t("correctionNotice")}</p>
    <RecoveryForm action={replace ? "/api/exceptions/correction/supersede" : "/api/exceptions/correction/request"} destination="correction" errorMessage={t("correctionError")} busyMessage={t("recoverySubmitting")}>
      <input type="hidden" name="source_id" value={sourceId} />
      {replace && <input type="hidden" name="case_id" value={replace.case_id} />}
      <input type="hidden" name="request_reference" value={randomUUID()} />
      <p className="small muted" id="correction-time-help">{t("correctionTimeHelp")}</p>
      <label htmlFor="proposal-in" className="field__label">{t("correctionIn")}</label>
      <input id="proposal-in" name="proposed_clock_in" defaultValue={replace?.proposal.proposed_clock_in} required maxLength={40} className="field__input" aria-describedby="correction-time-help" autoComplete="off" />
      <label htmlFor="proposal-out" className="field__label">{t("correctionOut")}</label>
      <input id="proposal-out" name="proposed_clock_out" defaultValue={replace?.proposal.proposed_clock_out} required maxLength={40} className="field__input" aria-describedby="correction-time-help" autoComplete="off" />
      <label htmlFor="proposal-reason" className="field__label">{t("correctionReason")}</label>
      <textarea id="proposal-reason" name="reason" defaultValue={replace?.proposal.reason} required maxLength={1000} rows={4} className="field__input" />
      {replace && <>
        <label htmlFor="supersession-reason" className="field__label">{t("correctionSupersessionReason")}</label>
        <textarea id="supersession-reason" name="supersession_reason" required maxLength={1000} rows={3} className="field__input" />
      </>}
      <p className="small muted">{t("recoveryNoteHelp")}</p>
      <label><input type="checkbox" name="review_only_acknowledged" value="yes" required /> {t(replace ? "correctionReplacementConfirm" : "correctionConfirm")}</label>
      <button className="button button--secondary" type="submit">{title}</button>
    </RecoveryForm>
  </details>;
}
