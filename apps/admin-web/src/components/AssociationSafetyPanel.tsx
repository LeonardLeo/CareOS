import { randomUUID } from "node:crypto";
import Link from "next/link";
import { Card, InfoNote, SeverityBadge } from "@/components/ui";
import { RecoveryForm } from "@/components/RecoveryForm";
import type { OfflineRecoveryCase } from "@/lib/api";
import type { Translator } from "@/lib/i18n";

export function AssociationSafetyPanel({item,t,role,userId}: {
  item: OfflineRecoveryCase; t: Translator; role: string; userId: string;
}) {
  const hold = item.association_hold;
  const writer = ["owner_admin","scheduler","clinical_supervisor"].includes(role);
  const reviewer = ["owner_admin","clinical_supervisor"].includes(role) && hold?.requested_by_user_id !== userId;
  const pending = hold?.status === "pending";
  const withdrawn = hold?.status === "withdrawn";
  return <Card title={t("holdTitle")}>
    <p className="small muted">{t("holdNotice")}</p>
    {hold && <>
      <SeverityBadge severity={hold.status==="upheld"?"neutral":"warning"}>{t(pending?"holdPending":withdrawn?"holdWithdrawn":"holdUpheld")}</SeverityBadge>
      <p style={{whiteSpace:"pre-wrap",overflowWrap:"anywhere"}}>{hold.request.rationale}</p>
      <p className="small muted" style={{overflowWrap:"anywhere"}}>{hold.requested_by_user_id} · {new Date(hold.requested_at).toISOString()}</p>
      {hold.decision && <><p style={{whiteSpace:"pre-wrap",overflowWrap:"anywhere"}}>{hold.decision.rationale}</p><p className="small muted" style={{overflowWrap:"anywhere"}}>{hold.decided_by_user_id} · {hold.decided_at}</p></>}
      <div className="suggestion__actions"><Link className="button button--secondary" href={`/exceptions/recovery/${item.case_id}/history?kind=hold`}>{t("holdHistory")}</Link><Link className="button button--secondary" href={`/exceptions/reconciliation/${hold.visit_id}`}>{t("reconciliationTitle")}</Link></div>
    </>}
    {withdrawn && <InfoNote title={t("holdWithdrawn")} detail={t("holdNoReuse")}/>}
    {pending && (reviewer ? <RecoveryForm action="/api/exceptions/recovery/association-hold" errorMessage={t("holdError")} busyMessage={t("recoverySubmitting")}>
      <input type="hidden" name="case_id" value={item.case_id}/>
      <input type="hidden" name="hold_id" value={hold.hold_id}/>
      <label className="field__label" htmlFor="hold-outcome">{t("holdOutcome")}</label>
      <select className="field__input" name="outcome" id="hold-outcome" required><option value="">—</option><option value="upheld">{t("holdKeep")}</option><option value="withdrawn">{t("holdWithdraw")}</option></select>
      <label className="field__label" htmlFor="hold-decision-reason">{t("holdReason")}</label>
      <textarea className="field__input" name="rationale" id="hold-decision-reason" required rows={3} maxLength={1000}/>
      <label><input type="checkbox" name="ack" value="yes" required/> {t("holdAck")}</label>
      <button className="button" type="submit">{t("holdDecision")}</button>
    </RecoveryForm> : <p>{t("holdIndependent")}</p>)}
    {writer && item.effective_visit_id && !pending && !withdrawn && <details className="stack">
      <summary>{t("holdRequest")}</summary>
      <RecoveryForm action="/api/exceptions/recovery/association-hold" errorMessage={t("holdError")} busyMessage={t("recoverySubmitting")}>
        <input type="hidden" name="case_id" value={item.case_id}/>
        <input type="hidden" name="request_reference" value={randomUUID()}/>
        <label className="field__label" htmlFor="hold-request-reason">{t("holdReason")}</label>
        <textarea className="field__input" name="rationale" id="hold-request-reason" required rows={3} maxLength={1000}/>
        <label><input type="checkbox" name="ack" value="yes" required/> {t("holdAck")}</label>
        <button className="button" type="submit">{t("holdRequest")}</button>
      </RecoveryForm>
    </details>}
  </Card>;
}
